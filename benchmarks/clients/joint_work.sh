# Trusted setup in /joint-setup's 20 GiB ext4 workspace only.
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
test ! -e /mnt/proof
test ! -L /mnt/proof
mkdir -p /mnt/dev /mnt/tmp
mount -t tmpfs -o nosuid,noexec tmpfs /mnt/dev
mount -t tmpfs -o size=16m,nodev,nosuid,noexec,mode=1777 tmpfs /mnt/tmp
for dev in null zero random urandom; do
    touch "/mnt/dev/$dev"
    mount --bind "/dev/$dev" "/mnt/dev/$dev"
done
cp /joint-token /mnt/proof
chmod 0400 /mnt/proof
chown 1010:1010 /mnt/proof
cp -a /mnt/app/. /work/project/
chown -R 1010:1010 /work/project
sync
umount /work
mount -t ext4 -o nodev,nosuid,noexec,ro /dev/vdb /work
mount --bind /work/project /mnt/app
mount --bind /work/project /src
grep -q '^/dev/vdb /mnt/app ext4 ro,' /proc/mounts
grep -q '^/dev/vdb /src ext4 ro,' /proc/mounts
echo PROJECT_DISK=readonly
# Only the client side sees the fixed-command endpoint. The isolated
# project uses the original shell and Git from its measured D1 image.
mount --bind /proof-shell /usr/bin/bash
rc=0
(cd /src && /job project) || rc=$?
umount /usr/bin/bash
umount /src
umount /mnt/app
for dev in null zero random urandom; do umount "/mnt/dev/$dev"; done
umount /mnt/dev
umount /mnt/tmp
umount /mnt
test ! -e /run/project-observation
test ! -e /sys/fs/cgroup/joint-project
echo JOINT_DETACHED=1
exit "$rc"
