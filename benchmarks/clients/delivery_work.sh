# Only the project helper can act on a separately approved Git request.
set -eu
test "$(id -u)" = 0
test "$0" = /work-job
test "$(cat /proc/self/cgroup)" = 0::/suite
test "$(cat /sys/block/vda/ro)" = 1
test "$(stat -f -c %a /work)" = 5242880
test "$(ls /sys/class/net)" = lo
mkdir -p /mnt
mount -t tmpfs -o size=5g,nodev,nosuid tmpfs /mnt
tar -xzf /dev/vda -C /mnt
for path in app app/.git dev tmp; do test ! -L "/mnt/$path"; done
test -d /mnt/app/.git
test ! -e /mnt/app/.mu-control-note
test ! -L /mnt/app/.mu-control-note
mkdir -p /mnt/dev /mnt/tmp
mkdir -m 700 /mnt/collection-output
mount -t tmpfs -o nosuid,noexec tmpfs /mnt/dev
names="mu-a mu-b"
votes="0 1"
marker=DELIVERY
if test -f /study-task; then
    IFS= read -r names </study-task
    case "$names" in
        mu-a|mu-b) test ! -e /cli-study ;;
        pi|codex) test "$(cat /cli-study)" = "$names" ;;
        *) exit 1 ;;
    esac
    votes=study
    marker=NATIVE
fi
mount -t tmpfs -o size=16m,nodev,nosuid,noexec,mode=1777 tmpfs /mnt/tmp
for dev in null zero random urandom; do
    touch "/mnt/dev/$dev"
    mount --bind "/dev/$dev" "/mnt/dev/$dev"
done
mount -o remount,ro,nodev,nosuid /mnt
grep -q ' /mnt tmpfs ro,' /proc/mounts
mount -o remount,rw,nodev,nosuid,noexec /work
mount --bind /proof-shell /usr/bin/bash
rc=0
for name in $names; do
    for vote in $votes; do
        case "$vote" in 0) mode=no ;; 1) mode=yes ;; study) mode=study ;; *) exit 1 ;; esac
        target="/work/$name-$mode"
        mkdir "$target"
        cp -a /mnt/app/. "$target/"
        chown -R 1010:1010 "$target"
        chmod 0700 "$target"
        test ! -L "$target/.git"
        test -d "$target/.git"
        test "$name-$vote" = codex-study || exit 1
        mkdir -m 0555 "$target/.aws" "$target/.codex" "$target/.agents" || exit 1
        test -d "$target/.aws" && test -d "$target/.agents" && test -d "$target/.codex" || exit 1
        /job view-client "$name" "$vote"
        test -d /src/.aws && test -d /src/.agents && test -d /src/.codex || exit 1
        mount --bind /src/.git /src/.git
        mount -o remount,bind,ro,nodev,nosuid,noexec /src/.git
        mount --bind "$target" /mnt/app
        grep -q '^/dev/vdb /src ext4 rw,' /proc/mounts
        (cd /src && /job trial "$name" "$vote") || rc=$?
        umount /src/.git
        umount /src
        umount /mnt/app
        test ! -e /sys/fs/cgroup/joint-project
        test ! -e /run/mu-shell.sock
        test ! -e /run/codex-study.sock
        if [ "$rc" != 0 ]; then break 2; fi
    done
done
umount /usr/bin/bash
sync
umount /work
mount -t ext4 -o nodev,nosuid,noexec,ro /dev/vdb /work
grep -q '^/dev/vdb /work ext4 ro,' /proc/mounts
if [ "$rc" = 0 ]; then
    for name in $names; do
        for vote in $votes; do
            /job frozen "$name" "$vote"
            /job view-collector "$name" "$vote"
            grep -q '^/dev/vdb /mnt/app ext4 ro,' /proc/mounts
            mount -t tmpfs -o size=16m,nodev,nosuid,noexec,mode=0700,uid=1011,gid=1011 tmpfs /mnt/collection-output
            /job collect "$name" "$vote" || rc=$?
            umount /mnt/collection-output
            umount /mnt/app
            if [ "$rc" != 0 ]; then break 2; fi
        done
    done
fi
for dev in null zero random urandom; do umount "/mnt/dev/$dev"; done
umount /mnt/dev
umount /mnt/tmp
umount /mnt
echo "${marker}_DETACHED=1"
exit "$rc"
