#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# First migration from stock PaperPlane; run on the handheld, never on a PC.
# Default action is read-only. Does not install, write partitions or reboot.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
unset PPUPDATE_ROOT
RELEASE=/etc/paperplane-release
KEYS=/etc/paperplane-update-keys
BACKUP=/etc/paperplane-update-keys.fork-original
GAMES=/mnt/games
PPUPDATE=/usr/sbin/ppupdate
PPBOOTCTL=/usr/sbin/ppbootctl

fail() { printf 'REFUSED: %s\n' "$*" >&2; exit 1; }
value() { awk -F= -v key="$1" '$1==key { n++; v=substr($0,length(key)+2) } END { if(n!=1 || v=="") exit 1; print v }' "$2"; }
regular() { [ -f "$1" ] && [ ! -L "$1" ]; }
root_ro() { awk '$2=="/" && $3=="ext4" && $4 ~ /(^|,)ro(,|$)/ { n++ } END { exit n!=1 }' /proc/mounts; }
valid_key() { [ "${#1}" -eq 64 ] && case "$1" in *[!0-9a-f]*) false;; *) true;; esac; }
version_sequence() {
    awk -v v="$1" 'BEGIN { n=split(v,a,"."); if(n!=3) exit 1; for(i=1;i<=3;i++) if(a[i]!~/^(0|[1-9][0-9]?[0-9]?)$/) exit 1; print a[1]*1000000+a[2]*1000+a[3] }'
}
record_field() { printf '%s\n' "$record" | tr ' ' '\n' | awk -F= -v k="$1" '$1==k {n++;v=$2} END {if(n!=1)exit 1; print v}'; }

probe() {
    [ "$(id -u)" = 0 ] || fail 'run as root on the handheld'
    regular "$RELEASE" && regular "$KEYS" || fail 'stock release/key files missing (older firmware?)'
    [ -x "$PPUPDATE" ] && [ -x "$PPBOOTCTL" ] || fail 'native A/B updater absent; do not migrate'
    root_ro || fail 'root is not mounted ext4 read-only'
    rootdev=$(awk '{for(i=1;i<=NF;i++) if($i~/^root=\/dev\/mmcblk[0-9]+p[24]$/) {n++;v=substr($i,6)}} END {if(n!=1)exit 1; print v}' /proc/cmdline) || fail 'unknown active slot'
    disk=${rootdev%p?}; active=${rootdev##*p}; diskname=${disk##*/}
    [ -b "$disk" ] && [ -b "${disk}p2" ] && [ -b "${disk}p4" ] || fail 'missing A/B block devices'
    for slot in 2 4; do
        sectors=$(cat "/sys/class/block/${diskname}p${slot}/size") || fail 'cannot read slot size'
        case "$sectors" in ''|*[!0-9]*) fail 'invalid slot size';; esac
        [ "$sectors" -ge 2097152 ] || fail "slot $slot is smaller than 1 GiB"
    done
    record=$("$PPBOOTCTL" show "$disk") || fail 'cannot read boot control record'
    [ "$(record_field good)" = "$active" ] && [ "$(record_field trial)" = 0 ] || fail 'not on the confirmed slot or a trial is pending'
    device=$(value DEVICE "$RELEASE") || fail 'missing device'
    case "$device" in rg28xx|rg34xx-sp|rg-sp) ;; *) fail "device $device not qualified for this migration";; esac
    [ "$(value CHIP "$RELEASE")" = h700 ] || fail 'unexpected chip'
    version=$(value VERSION "$RELEASE") || fail 'missing version'
    seq=$(version_sequence "$version") || fail 'unknown version format'
    [ "$seq" -ge 1000 ] && [ "$(value SEQUENCE "$RELEASE")" = "$seq" ] || fail 'invalid release sequence'
    [ "$(value LAYOUT "$RELEASE")" = 1 ] && [ "$(value LOADER "$RELEASE")" = ppslot ] || fail 'unsupported layout/loader'
    [ "$(value UPDATE_STABLE "$RELEASE")" = https://github.com/PaperPlaneOS/paperplane/releases/latest/download/paperplane.index ] &&
      [ "$(value UPDATE_FILES "$RELEASE")" = https://github.com/PaperPlaneOS/paperplane/releases/download/ ] || fail 'not the expected official channel'
    printf 'OK device=%s version=%s active=%s disk=%s bootctl=%s\n' "$device" "$version" "$active" "$disk" "$record"
}

# Only the active root's key file is changed. The previous trust file is never overwritten.
# Atomic replacement within /etc; a power loss can leave the backup plus either intact key file.
replace_file() {
    src=$1; dst=$2
    temp=$(mktemp /etc/.fork-migrate.XXXXXX) || return 1
    if ! cat "$src" > "$temp" || ! chmod 0644 "$temp" || ! mv -f "$temp" "$dst"; then
        rm -f "$temp"; return 1
    fi
    sync
}
remount_rw() { mount -o remount,rw / || fail 'could not remount root writable'; }
remount_ro() { sync; mount -o remount,ro / && root_ro; }
restore_open() { regular "$BACKUP" && replace_file "$BACKUP" "$KEYS"; }
restore() {
    probe
    regular "$BACKUP" || fail 'no original key backup on this slot'
    remount_rw
    if ! restore_open; then remount_ro || :; fail 'restore failed; do not update'; fi
    remount_ro || fail 'could not restore read-only mount; reboot before any update'
    printf 'Original trust restored; no system partition or update was installed.\n'
}
cleanup_stage() {
    rc=$?
    trap - EXIT HUP INT TERM
    if [ "$rc" -ne 0 ] && [ "$changed" = 1 ]; then
        # A failed check must leave the official trust configuration usable.
        if ! root_ro || mount -o remount,rw /; then
            restore_open || printf 'ERROR: original key restore failed; run --restore on this slot.\n' >&2
        else
            printf 'ERROR: could not reopen root; run --restore on this slot.\n' >&2
        fi
    fi
    if ! root_ro; then remount_ro || printf 'ERROR: root not read-only; reboot before continuing.\n' >&2; fi
    rm -f "$newkey"
    exit "$rc"
}
stage() {
    probe
    pubfile=$1; update=$2
    case "$pubfile" in *.pub) ;; *) fail 'provide the public .pub file, NEVER the private key';; esac
    regular "$pubfile" || fail 'public key file missing'
    pub=$(cat "$pubfile")
    valid_key "$pub" || fail 'public key must be 64 lowercase hex characters'
    case "$update" in "$GAMES/Update/paperplane-$device-"*.update) ;; *) fail 'wrong update path or device';; esac
    regular "$update" || fail 'signed fork update not present in the native Update folder'
    filename=${update##*/}; next=${filename#paperplane-$device-}; next=${next%.update}
    nextseq=$(version_sequence "$next") || fail 'invalid filename version'
    [ "$nextseq" -gt "$seq" ] || fail 'fork update must be strictly newer than the running release'
    if [ -e "$BACKUP" ] || [ -L "$BACKUP" ]; then
        regular "$BACKUP" && cmp -s "$BACKUP" "$KEYS" || fail 'migration already staged or unexpected backup; run --restore first'
    fi
    if grep -Fq "$pub" "$KEYS"; then fail 'key is already trusted; expected a new fork key'; fi
    # The operator must independently verify the public key fingerprint before staging.
    newkey=$(mktemp /tmp/pp-fork-key.XXXXXX) || fail 'cannot stage public key'
    changed=0
    trap cleanup_stage EXIT
    trap 'exit 1' HUP INT TERM
    printf '%s haaomas-fork\n' "$pub" > "$newkey"
    remount_rw
    if ! regular "$BACKUP"; then replace_file "$KEYS" "$BACKUP" || fail 'backup failed'; fi
    cmp -s "$BACKUP" "$KEYS" || fail 'backup does not match the original key file'
    changed=1
    replace_file "$newkey" "$KEYS" || fail 'public key staging failed'
    remount_ro || fail 'could not remount root read-only'
    result=$("$PPUPDATE" check "$GAMES") || fail 'native check rejected the update'
    [ "$result" = "found $next $update" ] || fail "native check did not select the exact update ($result)"
    printf 'STAGED: %s\nUse Settings > General > Update to install this LOCAL file (do not check online).\n' "$result"
    printf 'If you cancel or the trial falls back, run this script with --restore on the original slot.\n'
}
main() {
    case "${1:---probe}" in
      --probe) [ "$#" -le 1 ] || fail 'usage: --probe'; probe ;;
      --stage) [ "$#" -eq 3 ] || fail 'usage: --stage PUBLIC.pub /mnt/games/Update/FILE.update'; stage "$2" "$3" ;;
      --restore) [ "$#" -eq 1 ] || fail 'usage: --restore'; restore ;;
      *) fail 'usage: --probe | --stage PUBLIC.pub UPDATE | --restore' ;;
    esac
}
main "$@"
