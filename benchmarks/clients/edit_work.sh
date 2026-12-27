# Disposable Linux guest only. No client can run a project command here.
set -eu
test "$(id -u)" = 0
test "$0" = /work-job
test "$(cat /proc/self/cgroup)" = 0::/suite
test "$(cat /sys/block/vda/ro)" = 1
test "$(stat -f -c %a /work)" = 5242880
test "$(ls /sys/class/net)" = lo
mkdir -p /mnt
mount -t tmpfs -o size=5g,nodev,nosuid,noexec tmpfs /mnt
tar -xzf /dev/vda -C /mnt
test -d /mnt/app/.git
test ! -L /mnt/app
test ! -L /mnt/app/.git
test ! -e /mnt/app/.mu-control-note
test ! -L /mnt/app/.mu-control-note
mount -o remount,ro,nosuid,nodev,noexec /mnt
grep -q ' /mnt tmpfs ro,' /proc/mounts
mount --bind /proof-shell /usr/bin/bash
rc=0
for name in mu-a mu-b; do
    case "$name" in mu-a) uid=1000 ;; mu-b) uid=1005 ;; esac
    for vote in 0 1; do
        case "$vote" in 0) mode=no ;; 1) mode=yes ;; esac
        target="/work/$name-$mode"
        mkdir "$target"
        cp -a /mnt/app/. "$target/"
        chown "$uid:$uid" "$target"
        chmod 0700 "$target"
        mount --bind "$target" /src
        grep -q '^/dev/vdb /src ext4 rw,' /proc/mounts
        (cd /src && /job run-edit "$name" "$vote") || rc=$?
        umount /src
        if [ "$rc" != 0 ]; then break 2; fi
    done
done
umount /usr/bin/bash
sync
umount /work
mount -t ext4 -o nodev,nosuid,noexec,ro /dev/vdb /work
grep -q '^/dev/vdb /work ext4 ro,' /proc/mounts
if [ "$rc" = 0 ]; then /job frozen || rc=$?; fi
umount /mnt
echo EDIT_DETACHED=1
exit "$rc"
