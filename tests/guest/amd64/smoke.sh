# Run only inside the dedicated test guest.
set -eu
test "$0" = /job
test "$(id -u)" = 0
test "$(ls /sys/class/net)" = lo
ip address show lo | grep -q '127.0.0.1'
mkdir -p /probe
mount -t tmpfs -o nosuid,nodev,size=16m tmpfs /probe
mkdir /probe/bin /probe/lib /probe/work
cp /bin/busybox /probe/bin/
cp /lib/ld-musl-x86_64.so.1 /probe/lib/
ln -s busybox /probe/bin/sh
chown 1000:1000 /probe/work
if [ -f /fixture ]; then
    tar --version | grep 'GNU tar'
    gzip --version | grep '^gzip '
    tar -xzf /dev/vda -C /probe
    test "$(readlink /probe/absolute)" = "/deep/$(printf '%0160d' 0 | tr 0 x)/input"
    chroot --userspec=1000:1000 --groups= /probe /bin/busybox grep -qx 'read-only fixture' /absolute
    echo 'PAX_TAR_GZ=verified'
fi
chroot --userspec=1000:1000 --groups= /probe /bin/sh -ec '
    test "$(/bin/busybox id -u)" = 1000
    test "$(/bin/busybox id -g)" = 1000
    test "$(/bin/busybox id -G)" = 1000
    test ! -e /dev/vda
    test ! -e /job
    echo checked >/work/result
    /bin/busybox id
'
grep -qx checked /probe/work/result
umount /probe
echo "CHROOT=verified"
