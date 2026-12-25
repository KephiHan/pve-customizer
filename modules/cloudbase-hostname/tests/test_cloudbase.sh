#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob
module=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/cloudbase-test.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
export TMPDIR=$PWD
case_name=setup
trap 'echo "FAIL: $case_name (line $LINENO)" >&2' ERR

sed -e 's|^FILE=.*|FILE=./Cloudinit.pm|' \
    -e 's|/root/Cloudinit.pm.bak-|./Cloudinit.pm.bak-|g' "$module/apply.sh" > apply.sh
if grep -Eq '/root/|/usr/share/' apply.sh; then
    echo 'FAIL: installer paths escaped sandbox' >&2
    exit 1
fi
mkdir bin
cat > bin/id <<'SH'
#!/usr/bin/env bash
[[ $* == -u ]] || exit 1
echo "${TEST_UID:-0}"
SH
cat > bin/chown <<'SH'
#!/usr/bin/env bash
[[ $# == 2 && $1 == root:root && $2 == ./.Cloudinit.patched.*.pm && -f $2 ]] || exit 1
exit "${TEST_CHOWN_STATUS:-0}"
SH
chmod +x bin/id bin/chown
export PATH="$PWD/bin:$PATH"

cat > original <<'PERL'
use strict;
use warnings;
sub get_hostname_fqdn { return ($_[0]->{name} // $_[1], undef); }
sub cloudbase_gen_instance_id { return 'fixture'; }
sub generate_configdrive2 {
    my ($conf, $vmid) = @_;
    my ($user_data, $network_data, $meta_data);
    if ($conf->{windows}) {

        if (!defined($meta_data)) {
            my $instance_id = cloudbase_gen_instance_id($user_data, $network_data);
            $meta_data = cloudbase_configdrive2_metadata($instance_id, $conf);
        }
    } else {
        $user_data = cloudinit_userdata($conf, $vmid) if !defined($user_data);
    }
    return $meta_data;
}

sub cloudbase_configdrive2_metadata {
    my ($uuid, $conf) = @_;
    my $meta_data = {
        uuid => $uuid,
        'network_config' => {
            'content_path' => '/content/0000',
        },
    };
    $meta_data->{'admin_pass'} = $conf->{cipassword} if $conf->{cipassword};
    if (defined(my $keys = $conf->{sshkeys})) {
        $keys = URI::Escape::uri_unescape($keys);
    }
    return $meta_data;
}
1;
PERL
cp original Cloudinit.pm
perl -c Cloudinit.pm 2>log

run() {
    status=0
    bash apply.sh "$@" >log 2>&1 || status=$?
    backups=(Cloudinit.pm.bak-*)
    leftovers=(.Cloudinit.patched.*)
    [[ ${#leftovers[@]} == 0 ]]
}

pass() { echo "PASS: $case_name"; }

case_name='help (--help, -h)'
for arg in --help -h; do
    run "$arg"
    [[ $status == 0 && -s log && ${#backups[@]} == 0 ]]
    cmp original Cloudinit.pm
done
pass

case_name='unknown and extra arguments exit 2 without writes'
for arg in --unknown '' --help --check -h; do
    args=("$arg")
    case $arg in --help|--check|-h) args+=(extra) ;; esac
    run "${args[@]}"
    [[ $status == 2 && ${#backups[@]} == 0 ]]
    cmp original Cloudinit.pm
done
pass

case_name='non-root --check leaves no changes or backup'
export TEST_UID=1
run --check
[[ $status == 0 && ${#backups[@]} == 0 ]]
cmp original Cloudinit.pm
pass

case_name='non-root apply refused'
run
[[ $status != 0 && ${#backups[@]} == 0 ]]
cmp original Cloudinit.pm
unset TEST_UID
pass

case_name='chown failure prevents installation'
TEST_CHOWN_STATUS=1 run
[[ $status != 0 && ${#backups[@]} == 0 ]]
cmp original Cloudinit.pm
pass

for fault in missing duplicate syntax; do
    case_name="$fault target or invalid Perl refused before backup"
    case $fault in
        missing) sed '/admin_pass/d' original > rejected ;;
        duplicate) sed '/admin_pass/p' original > rejected ;;
        syntax) { cat original; echo 'my $broken = ;'; } > rejected ;;
    esac
    cp rejected Cloudinit.pm
    run --check
    [[ $status != 0 && ${#backups[@]} == 0 ]]
    cmp rejected Cloudinit.pm
    run
    [[ $status != 0 && ${#backups[@]} == 0 ]]
    cmp rejected Cloudinit.pm
    pass
done

case_name='apply, exact backup, syntax and top-level hostname'
cp original Cloudinit.pm
run
[[ $status == 0 && ${#backups[@]} == 1 ]]
backup=${backups[0]}
cmp original "$backup"
perl -c Cloudinit.pm 2>log
[[ $(grep -Fxc '    my ($hostname, $fqdn) = get_hostname_fqdn($conf, $vmid);' Cloudinit.pm) == 1 ]]
hostname_line="    \$meta_data->{'hostname'} = \$hostname;"
[[ $(grep -Fxc "$hostname_line" Cloudinit.pm) == 1 ]]
perl -e 'require "./Cloudinit.pm"; my $meta = generate_configdrive2({windows => 1}, "<VMID>");
    die unless $meta->{hostname} eq "<VMID>" && $meta->{network_config}->{content_path} eq "/content/0000";'
cp Cloudinit.pm installed
pass

case_name='second apply refused without changing file or backup'
run
[[ $status != 0 && ${#backups[@]} == 1 ]]
cmp installed Cloudinit.pm
cmp original "$backup"
pass

case_name='restore original from backup'
cp "$backup" Cloudinit.pm
cmp original Cloudinit.pm
pass

case_name='GNU patch dry-run and apply match installer byte for byte'
patch_args=(-p0 --batch --forward --fuzz=0 -i "$module/cloudbase-hostname.patch")
patch --dry-run "${patch_args[@]}" >log
cmp original Cloudinit.pm
patch "${patch_args[@]}" >log
grep -Fxq "$hostname_line" Cloudinit.pm
cmp installed Cloudinit.pm
pass
