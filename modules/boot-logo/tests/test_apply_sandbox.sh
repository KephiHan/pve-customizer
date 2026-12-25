#!/usr/bin/env bash
set -Eeuo pipefail
shopt -s nullglob

usage() {
    echo 'Usage: test_apply_sandbox.sh --package DIR --pve N --stock-dir DIR [--stock-splash FILE]' >&2
    exit 2
}

package='' major='' stock='' splash=''
while (( $# )); do
    (( $# >= 2 )) || usage
    case "$1" in
        --package) package=$2 ;;
        --pve) major=$2 ;;
        --stock-dir) stock=$2 ;;
        --stock-splash|--splash) splash=$2 ;;
        *) usage ;;
    esac
    shift 2
done
[[ $major =~ ^[789]$ && -f $package/apply.sh && -d $stock ]] || usage

SB=$(mktemp -d)
trap 'rm -rf -- "$SB"' EXIT
fail() {
    echo "FAIL: $*" >&2
    if [[ -f $SB/log ]]; then cat "$SB/log" >&2; fi
    exit 1
}
trap 'fail "unexpected error on line $LINENO"' ERR
pass() { echo "PASS: $*"; }
pkg="$SB/package with spaces"
apply="$pkg/apply.sh"
edk="$SB/usr/share/pve-edk2-firmware"
qsrv="$SB/usr/share/qemu-server"
lock="$SB/run/lock/pve-customizer.lock"
mkdir -p "$pkg" "$edk" "$qsrv" "$SB/root" "$SB/run/lock" "$SB/bin"
cp -R -- "$package/." "$pkg/"
[[ ! -L $apply ]] || fail 'installer must be a regular file'

# Reject residual production paths before running even a help or dry-run command.
roots=(/usr/share/pve-edk2-firmware /usr/share/qemu-server /root/pve-customizer-backup- /run/lock)
[[ $SB == /* && $SB != / ]] || fail 'expected an absolute sandbox path'
export SB
for root in "${roots[@]}"; do
    sed -i "s|$root|\${SB}$root|g" "$apply"
done
while IFS= read -r line || [[ -n $line ]]; do
    for root in "${roots[@]}"; do
        stripped=${line//'${SB}'"$root"/}
        [[ $stripped != *"$root"* ]] || fail "unmodified host path: $root"
    done
done < "$apply"

cat > "$SB/bin/pveversion" <<'SHIM'
#!/usr/bin/env bash
[[ -z ${STUB_FALLBACK:-} ]] || exit 1
echo "pve-manager/$STUB_PVE_MAJOR.1.0/test"
SHIM
cat > "$SB/bin/dpkg-query" <<'SHIM'
#!/usr/bin/env bash
[[ $1 == -W && $2 == '-f=${Version}' && $3 == pve-manager ]] || exit 1
echo "$STUB_PVE_MAJOR.1.0-1"
SHIM
cat > "$SB/bin/chown" <<'SHIM'
#!/usr/bin/env bash
[[ -z ${STUB_STAGE_FAILURE:-} ]]
SHIM
chmod +x "$SB/bin/"*
export PATH="$SB/bin:$PATH" STUB_PVE_MAJOR="$major"

targets=()
sources=()
for fd in "$stock"/*.fd; do
    rel=${fd##*/}
    if [[ $major != 7 && ( $rel == OVMF_CODE.fd || $rel == OVMF_CODE.secboot.fd ) ]]; then
        rel="legacy/$rel"
    fi
    target="$edk/$rel"
    mkdir -p -- "${target%/*}"
    cp -- "$fd" "$target"
    targets+=("$target")
    sources+=("$pkg/pve$major-firmware/$rel")
done
counts=([7]=4 [8]=6 [9]=7)
[[ ${#targets[@]} == "${counts[major]}" ]] || fail 'unexpected stock FD count'
if grep -q '"kind": "splash"' "$pkg/manifest.json"; then
    [[ -f $splash ]] || usage
    cp -- "$splash" "$qsrv/bootsplash.jpg"
    targets+=("$qsrv/bootsplash.jpg")
    sources+=("$pkg/images/bootsplash.jpg")
fi
sha256sum -- "${targets[@]}" > "$SB/original"
for i in "${!targets[@]}"; do
    sum=$(sha256sum < "${sources[i]}")
    printf '%s  %s\n' "${sum%% *}" "${targets[i]}" >> "$SB/new"
done

links=1
alias_link() {
    if ! (cd "$edk" && MSYS=winsymlinks:nativestrict ln -s -- "$2" "$1") 2>/dev/null || [[ ! -L $edk/$1 ]]; then
        rm -f -- "$edk/$1"
        links=0
    fi
}
if [[ $major != 7 ]]; then
    alias_link OVMF_CODE.fd legacy/OVMF_CODE.fd
    alias_link OVMF_CODE.secboot.fd legacy/OVMF_CODE.secboot.fd
fi
if [[ $major == 9 ]]; then
    alias_link OVMF_CVM_CODE_4M.fd OVMF_SEV_CODE_4M.fd
    alias_link OVMF_CVM_4M.fd OVMF_SEV_4M.fd
    alias_link OVMF_CVM_VARS_4M.fd OVMF_SEV_VARS_4M.fd
fi

run() {
    local expected=$1 status=0
    shift
    "$@" > "$SB/log" 2>&1 || status=$?
    [[ $status == "$expected" ]] || fail "expected exit $expected, got $status: $*"
}
state() {
    local backups=("$SB/root/"pve-customizer-backup-*)
    local temps=("$edk/"*.pve-customizer.* "$edk/legacy/"*.pve-customizer.* "$qsrv/"*.pve-customizer.*)
    [[ ${#backups[@]} == "$2" && ${#temps[@]} == 0 && ! -e $lock ]] || fail "$3: unexpected backup, lock or temp"
    sha256sum -c --quiet "$SB/$1" || fail "$3: unexpected target contents"
    pass "$3"
}
hash_of() {
    local sum
    sum=$(sha256sum < "$1")
    printf '%s' "${sum%% *}"
}

run 0 bash "$apply" --help
grep -q 'Usage:' "$SB/log" || fail 'missing help'
state original 0 'help'
run 2 bash "$apply" --unknown
state original 0 'unknown option'
run 1 env STUB_PVE_MAJOR=10 bash "$apply"
state original 0 'wrong major'
run 1 env STUB_PVE_MAJOR=unknown STUB_FALLBACK=1 bash "$apply"
state original 0 'unknown version'
run 0 env STUB_FALLBACK=1 bash "$apply" -n
state original 0 'dpkg-query fallback'
run 0 bash "$apply" --dry-run
state original 0 'dry-run'

if [[ $major != 7 ]]; then
    if (( links )); then
        rm -- "$edk/OVMF_CODE.fd"
        alias_link OVMF_CODE.fd legacy/OVMF_CODE.secboot.fd
        run 2 bash "$apply"
        state original 0 'wrong alias'
        rm -- "$edk/OVMF_CODE.fd"
        alias_link OVMF_CODE.fd legacy/OVMF_CODE.fd
    else
        echo 'SKIP: wrong alias (native symlinks unavailable)'
    fi
fi
mkdir "$lock"
run 2 bash "$apply"
rmdir "$lock" || fail 'existing lock was removed'
state original 0 'lock contention'

cp -- "${targets[1]}" "$SB/saved"
printf 'bad target' > "${targets[1]}"
sha256sum -- "${targets[@]}" > "$SB/tampered"
run 2 bash "$apply"
state tampered 0 'tampered target'
cp -- "$SB/saved" "${targets[1]}"
cp -- "${sources[1]}" "$SB/saved"
printf 'bad source' > "${sources[1]}"
run 2 bash "$apply"
state original 0 'tampered package source'
cp -- "$SB/saved" "${sources[1]}"

run 0 bash "$apply"
state new 1 'apply'
run 0 bash "$apply"
state new 1 'idempotent re-run'
backups=("$SB/root/"pve-customizer-backup-*)
bk=${backups[0]}
(cd "$bk" && sha256sum -c --quiet MANIFEST-before.sha256)
printf 'post-install upgrade' > "$SB/mutated_target"
cp -- "$SB/mutated_target" "${targets[1]}"
run 2 bash "$bk/RESTORE.sh"
grep -q 'changed since deployment' "$SB/log" || fail 'missing restore target-state refusal'
for i in "${!targets[@]}"; do
    if [[ $i == 1 ]]; then
        [[ $(hash_of "${targets[1]}") == $(hash_of "$SB/mutated_target") ]] || fail 'changed target was altered'
    else
        expected=$(awk -v t="${targets[i]}" '$2==t {print $1}' "$SB/new")
        [[ $(hash_of "${targets[i]}") == "$expected" ]] || fail 'refused restore modified another target'
    fi
done
cp -- "${sources[1]}" "${targets[1]}"
pass 'restore refused changed target'
backup="$bk/edk2/OVMF_CODE_4M.secboot.fd"
cp -- "$backup" "$SB/saved"
printf 'bad backup' > "$backup"
run 2 bash "$bk/RESTORE.sh"
state new 1 'tampered backup refused before restore'
cp -- "$SB/saved" "$backup"
run 0 bash "$bk/RESTORE.sh"
state original 1 'restore'

run 2 env STUB_STAGE_FAILURE=1 bash "$apply"
state original 2 'staging failure'
export REAL_MV="$(command -v mv)"
cat > "$SB/bin/mv" <<'SHIM'
#!/usr/bin/env bash
set -eu
if [[ ${!#} == "${FAIL_AT:-}" && ! -e $SB/fail_injected ]]; then
    touch "$SB/fail_injected"
    exit 1
fi
"$REAL_MV" "$@"
if [[ ${!#} == "${CORRUPT_AT:-}" && ! -e $SB/injected ]]; then
    touch "$SB/injected"
    printf 'bad replacement' > "${!#}"
fi
if [[ ${!#} == "${SIGNAL_AT:-}" && ! -e $SB/signaled ]]; then
    touch "$SB/signaled"
    kill -TERM "$PPID" 2>/dev/null || true
fi
SHIM
chmod +x "$SB/bin/mv"
second_target="$edk/OVMF_CODE_4M.secboot.fd"
run 3 env FAIL_AT="$second_target" bash "$apply"
grep -q 'Rollback complete' "$SB/log" || fail 'rollback after failed mv was not reported complete'
state original 3 'rollback after second replacement fails'
run 3 env CORRUPT_AT="$second_target" bash "$apply"
state original 4 'rollback after failed post-install verification'
run 3 env SIGNAL_AT="$edk/OVMF_CODE_4M.fd" bash "$apply"
grep -q 'Rollback complete' "$SB/log" || fail 'rollback after signal was not reported complete'
state original 5 'rollback after signal following first replacement'

cp -- "$bk/RESTORE.sh" "$bk/RESTORE-sentinel.sh"
sed -i 's/\$\$/731/g' "$bk/RESTORE-sentinel.sh"
chmod +x "$bk/RESTORE-sentinel.sh"
printf 'do not delete' > "$SB/sentinel"
sentinel="${targets[0]}.pve-customizer.731"
cp -- "$SB/sentinel" "$sentinel"
run 1 bash "$bk/RESTORE-sentinel.sh"
cmp -s -- "$SB/sentinel" "$sentinel" || fail 'restore deleted or changed an occupied temp path'
rm -f -- "$sentinel" "$bk/RESTORE-sentinel.sh"
state original 5 'restore preserves occupied temp path'
