#!/usr/bin/env bash
# 为 PVE 的 Windows configdrive2 元数据补充短主机名。
set -euo pipefail

usage() {
    echo '用法: bash apply.sh [--check | --help | -h]'
    echo '  --check  仅在临时副本中检查替换和 Perl 语法，不备份、不安装。'
    echo '  无参数   以 root 身份备份并应用补丁。'
}

case "$#:${1-}" in
    0:) mode=apply ;;
    1:--check) mode=check ;;
    1:--help|1:-h) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac

FILE=/usr/share/perl5/PVE/QemuServer/Cloudinit.pm
if [[ ! -f "$FILE" || -L "$FILE" ]]; then
    echo "ERROR: $FILE 不存在、不是普通文件或是符号链接。" >&2
    exit 1
fi

if [[ $mode == apply ]]; then
    [[ $(id -u) == 0 ]] || { echo 'ERROR: 实际应用需要 root 权限。' >&2; exit 1; }
    dir=$(dirname "$FILE")
    original=$(sha256sum < "$FILE")
else
    dir=${TMPDIR:-/tmp}
fi

tmp=''
backup_tmp=''
cleanup() {
    if [[ -n $tmp ]]; then rm -f -- "$tmp"; fi
    if [[ -n $backup_tmp ]]; then rm -f -- "$backup_tmp"; fi
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

tmp=$(mktemp "$dir/.Cloudinit.patched.XXXXXX.pm")
perl - "$FILE" > "$tmp" <<'PERL'
use strict;
use warnings;
open my $in, '<:raw', $ARGV[0] or die "open: $!\n";
local $/;
my $source = <$in> // die "ERROR: 无法读取源文件。\n";
close $in or die "close: $!\n";

my $old1 = '            $meta_data = cloudbase_configdrive2_metadata($instance_id, $conf);';
my $new1 = '            $meta_data = cloudbase_configdrive2_metadata($instance_id, $conf, $vmid);';
my $old2 = '    my ($uuid, $conf) = @_;';
my $new2 = '    my ($uuid, $conf, $vmid) = @_;';
my $old3 = q{    $meta_data->{'admin_pass'} = $conf->{cipassword} if $conf->{cipassword};};
my $new3 = <<'HOSTNAME';
    my ($hostname, $fqdn) = get_hostname_fqdn($conf, $vmid);
    $meta_data->{'hostname'} = $hostname;
HOSTNAME
die "ERROR: 已存在主机名补丁，拒绝重复写入。\n" if index($source, $new3) >= 0;
my $n1 = $source =~ s/^\Q$old1\E$/$new1/gm;
my $n2 = $source =~ s/^\Q$old2\E$/$new2/gm;
my $n3 = $source =~ s/^\Q$old3\E$/$new3$old3/gm;
printf STDERR "替换次数: n1=%d n2=%d n3=%d\n", $n1, $n2, $n3;
die "ERROR: 每处必须恰好匹配一次，可能已打补丁或版本不符。未修改原文件。\n"
    unless $n1 == 1 && $n2 == 1 && $n3 == 1;
print $source or die "write: $!\n";
close STDOUT or die "close: $!\n";
PERL
perl -c "$tmp"

if [[ $mode == check ]]; then
    echo 'CHECK PASSED: 未修改原文件。去掉 --check 即实际应用。'
    exit 0
fi

chmod 0644 "$tmp"
chown root:root "$tmp"
backup="/root/Cloudinit.pm.bak-$(date +%Y%m%d-%H%M%S)"
# 只发布完整的备份；同秒已有同名备份时，硬链接创建失败，不覆盖旧备份。
backup_tmp=$(mktemp "${backup}.XXXXXX")
cp -p -- "$FILE" "$backup_tmp"
if [[ $(sha256sum < "$backup_tmp") != "$original" ]] || ! cmp -s "$FILE" "$backup_tmp"; then
    echo 'ERROR: 检查期间原文件已变化或备份不一致，已中止。' >&2
    exit 1
fi
ln -T -- "$backup_tmp" "$backup"
mv -fT -- "$tmp" "$FILE"
tmp=''
echo "已应用补丁。原文件备份: $backup"
echo '下一步:'
echo '  1) systemctl restart pvedaemon'
echo '  2) qm cloudinit update <VMID>'
echo '  3) 只读挂载配置盘，确认 openstack/latest/meta_data.json 顶层的 hostname。'
