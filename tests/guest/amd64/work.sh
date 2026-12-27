# Trusted setup only for the dedicated, disposable amd64 guest.
set -eu
test -f /work-job
test "$(cat /proc/1/comm)" = init
grep -qw 'rdinit=/init' /proc/cmdline
test "$(ls /sys/class/net)" = lo
test "$(cat /sys/block/vda/ro)" = 1
i=0
while [ ! -b /dev/vdc ] && [ "$i" -lt 100 ]; do
    sleep 0.05
    i=$((i + 1))
done
test "$(cat /sys/block/vdc/ro)" = 1
test "$(cat /sys/block/vdb/ro)" = 0
test "$(blockdev --getsize64 /dev/vdb)" = 22548578304
insmod /squashfs.ko
mkdir /modules /work
mount -t squashfs -o ro,nodev,nosuid,noexec /dev/vdc /modules
cd "/modules/modules/$(uname -r)/kernel"
for ko in lib/crc16.ko fs/mbcache.ko fs/jbd2/jbd2.ko crypto/crc32c_generic.ko fs/ext4/ext4.ko; do
    insmod "$ko"
done
cd /
umount /modules

# Only the launcher-created scratch device is formatted. Calibrate the
# unprivileged free space after allocating metadata and the workspace root.
mke2fs -q -t ext4 -b 4096 -m 0 -E nodiscard,lazy_itable_init=1,lazy_journal_init=1 /dev/vdb
options=nodev,nosuid,noatime,noinit_itable
mount -t ext4 -o "$options" /dev/vdb /work
mkdir /work/project
chown 1000:1000 /work/project
sync
test "$(stat -f -c %S /work)" = 4096
available=$(stat -f -c %a /work)
required=$((20480 * 256))
test "$available" -ge "$required"
umount /work
tune2fs -r "$((available - required))" /dev/vdb
mount -t ext4 -o "$options" /dev/vdb /work
test "$(stat -f -c %a /work)" = "$required"
echo "WORKSPACE=ext4 BLOCK_SIZE=4096 AVAILABLE=$required"

rc=0
/bin/sh -e /work-job </dev/null || rc=$?
echo "WORK_JOB_EXIT=$rc"
sync
umount /work
echo "WORKSPACE_UNMOUNTED=1"
exit "$rc"
