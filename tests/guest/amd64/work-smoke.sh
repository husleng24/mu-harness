# Run only through boot.py --work-inputs, with a synthetic read-only input.
set -eu
test "$(cat /sys/devices/system/cpu/online)" = 0-1
test "$(cat /sys/block/vda/size)" = 1
sha256sum /dev/vda
unprivileged() {
    env -i PATH="$PATH" HOME=/work/project /usr/sbin/chroot --userspec=1000:1000 --groups= / /bin/sh -eu -c "$1"
}
unprivileged '
    test "$(id -u):$(id -g)" = "1000:1000"
    test ! -w /work
    cd /work/project
    test "$(stat -f -c %a .)" = 5242880
    test -z "$(ls -A)"
    printf "first" >name
    printf "second" >Name
    chmod 750 name
    ln name hard
    ln -s Name soft
    mv Name other
    mv other Name
    echo POSIX_WRITE
'
sync
umount /work
mount -t ext4 -o ro,nodev,nosuid,noexec /dev/vdb /work
grep -q "^/dev/vdb /work ext4 ro," /proc/mounts
unprivileged '
    cd /work/project
    test "$(cat hard)" = first
    test "$(cat soft)" = second
    test "$(stat -c %i name)" = "$(stat -c %i hard)"
    test "$(stat -c %a name)" = 750
    test "$(readlink soft)" = Name
    # The shell file mode predicate can stay true on a read-only mount.
    if (printf unexpected >>name) 2>/dev/null; then exit 1; fi
    test "$(cat name)" = first
    echo READ_ONLY_REPLAY
'
