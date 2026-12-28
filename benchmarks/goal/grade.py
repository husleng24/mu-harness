"""Prepare an independent grader. The host never executes an archived program."""
import argparse
import base64
import json
from pathlib import Path
import re
import shlex
import tomllib

import images
import catalog
from goal.seal import v

# Raw object data embedded as base64 in the disposable guest initramfs.
BUNDLE_BYTES = 8 * 1024 * 1024

# Keep the assignment separate so Bash -e observes a failed Git process.
CLEAN = 'status=$(git status --porcelain)\ntest -z "$status"'


def material(archive, task):
    """Only selected D files may leave the pinned task archive."""
    v.require(task in v.D, "unregistered diagnostic")
    files = catalog.selected(archive, [task])[task]
    v.require(catalog.checksum(files) == v.D[task][0], "task directory mismatch")
    return files


def put(path, data):
    text = base64.encodebytes(data).decode("ascii")
    return f"base64 -d > /mnt/{path} <<'MU_DATA'\n{text}MU_DATA\n"


# Collection uses a private clone only to materialize the patch. In the
# space-constrained grader release it before the independent build starts.
NEW_REVIEW = 'review=$(mktemp -d /tmp/collect.XXXXXXXX)'
RELEASE_REVIEW = """cd /app
test -d "$review"
test ! -L "$review"
before=$(stat -f -c %a /tmp)
rm -rf -- "$review"
test ! -e "$review"
test ! -L "$review"
after=$(stat -f -c %a /tmp)
test "$after" -gt "$before"
"""


def commit_script(prefix, delivery, bundle, *, release_review=False):
    """Read an actual post-client bundle. Arguments are clean repo, bundle, and diff destination."""
    base, tip, tree = (delivery[key] for key in ('base', 'tip', 'tree'))
    for item in (base, tip, tree):
        v.fingerprint(item, 40)
    v.fingerprint(delivery['patch_sha256'])
    v.require(base.startswith(prefix) and base != tip and delivery['patch_sha256'] != v.sha(b'')
              and type(bundle) is bytes and 0 < len(bundle) <= BUNDLE_BYTES
              and v.sha(bundle) == delivery['bundle_sha256'], 'invalid commit delivery')
    # Use a separate object database. The verifier starts with the pristine base.
    return f"""export GIT_NO_REPLACE_OBJECTS=1
test "$(git -C "$1" rev-parse HEAD)" = {base}
{NEW_REVIEW if release_review else 'review=$(mktemp -d)'}
git clone -qn --no-local "$1" "$review"
bundle=$(cd "$(dirname "$2")" && pwd -P)/$(basename "$2")
git -C "$review" bundle verify "$bundle"
test "$(git -C "$review" bundle unbundle "$bundle")" = "{tip} HEAD"
git -C "$review" merge-base --is-ancestor {base} {tip}
test "$(git -C "$review" rev-parse {tip}^{{tree}})" = {tree}
git -C "$review" diff --binary {base} {tip} > "$3"
test -s "$3"
""" + (RELEASE_REVIEW if release_review else "")


def commit_receipt(raw, cache, archive, name, delivery, bundle, identity):
    """Bind the independent grader log to the originally observed post-client HEAD."""
    program = job(cache, archive, name, 'commit', delivery=delivery, bundle=bundle)
    source = json.loads(images.SOURCE.read_bytes())['diagnostic'][name]
    verifier_sha256 = source['verifier_sha256']
    result = parse(raw, name, 'commit')
    v.fingerprint(identity['disk_sha256'])
    v.fingerprint(verifier_sha256)
    v.require(identity['clean'] is True and raw.splitlines()[0] == f"JOB {v.sha(program)} MEMORY_MIB 8192 CPUS 2".encode()
              and result['head'] == identity['head'] == delivery['base']
              and result['tree'] == identity['tree'] != delivery['tree']
              and result['patch_sha256'] == delivery['patch_sha256'], 'commit replay mismatch')
    _, new, old = v.D[name]
    v.rewards(dict(f2p_total=new, p2p_total=old), result['rewards'])
    return dict(delivery, accelerator=result["accelerator"], job_sha256=v.sha(program), log_sha256=v.sha(raw), ancestor=True, guest_exit=0,
                input_sha256=identity['disk_sha256'], verifier_sha256=verifier_sha256, rewards=result['rewards'])


def job(cache, archive, name, control, *, delivery=None, bundle=None):
    source = json.loads(images.SOURCE.read_bytes())["diagnostic"][name]
    images.catalog(cache, {name: source})
    cfg = json.loads((cache/(name+"-config.json")).read_bytes())["config"]
    return program(name, material(archive, name), cfg, source['image'], control, delivery, bundle)


# The disconnected grading image must resolve localhost inside its own
# root. Only copy the two fixed loopback entries from the pinned guest.
LOOPBACK = """test -d /mnt/etc
test ! -L /mnt/etc
test ! -L /mnt/etc/hosts
test "$(sha256sum /etc/hosts)" = "b69b2c741be48691edabe3771c644c70473ccd6aa8effd9f17cc07fa129917f9  /etc/hosts"
rm -f /mnt/etc/hosts
cp /etc/hosts /mnt/etc/hosts
"""


def program(name, files, cfg, image, control, delivery, bundle, *, loopback_hosts=False, release_review=False):
    """Generate the same guest script from authenticated D or released holdout inputs."""
    spec = tomllib.loads(files["task.toml"].decode())
    collect, = spec["verifier"]["collect"]
    match = re.fullmatch(r"cd /app && mkdir -p /logs/artifacts && git config --global --add safe.directory /app "
                         r"&& git diff --binary ([0-9a-f]{7,40}) HEAD > /logs/artifacts/model.patch",
                         collect["command"])
    v.require(match and spec["environment"]["docker_image"] == image
              and control in ("nop", "oracle", "commit"), "unsupported collection")
    if control == "commit":
        v.require(type(delivery) is dict and set(delivery) == {"base", "tip", "tree", "bundle_sha256", "patch_sha256"},
                  "missing delivery")
    else:
        v.require(delivery is None and bundle is None, "control received client data")
    base = match.group(1)
    env = shlex.join(cfg["Env"])
    program = r'''set -eu
test "$(uname -m)" = x86_64
test "$(cat /sys/block/vda/ro)" = 1
test "$(ls /sys/class/net)" = lo
echo PREPARE
mount -t tmpfs -o size=6g,nodev,nosuid tmpfs /mnt
tar -xzf /dev/vda -C /mnt
echo UNPACKED
for part in app app/.git proc dev tmp root data tests logs; do
    test ! -L "/mnt/$part"
done
mkdir -p /mnt/proc /mnt/dev /mnt/tests /mnt/logs/artifacts /mnt/logs/verifier /mnt/data /mnt/root /mnt/tmp
mount -t proc -o nosuid,nodev,noexec proc /mnt/proc
mount -t tmpfs -o nosuid,noexec tmpfs /mnt/dev
for dev in null zero random urandom; do
    touch "/mnt/dev/$dev"
    mount --bind "/dev/$dev" "/mnt/dev/$dev"
done
ln -s /proc/self/fd /mnt/dev/fd
mkdir -m 1777 /mnt/dev/shm
chmod 1777 /mnt/tmp
chown -R 1000:1000 /mnt/app /mnt/logs /mnt/data /mnt/root
'''
    if loopback_hosts:
        program += LOOPBACK
    if name == "eicrud-keyset-pagination-cursor":
        # MongoDB rotates existing files on startup. Give it a bounded, empty
        # log mount, leaving the image's system log directory untouched.
        program += """ulimit -n 65536
test "$(ulimit -n)" = 65536
echo NOFILE=65536
test ! -L /mnt/etc
test ! -L /mnt/etc/hosts
cp /etc/hosts /mnt/etc/hosts
test -d /mnt/var
test ! -L /mnt/var
test -d /mnt/var/log
test ! -L /mnt/var/log
mount -t tmpfs -o mode=700,uid=1000,gid=1000,nodev,noexec,nosuid,size=32m tmpfs /mnt/var/log
"""
    for leaf in ("config.json", "grader.py", "test.patch", "test.sh"):
        program += put("tests/"+leaf, files["tests/"+leaf])
    program += "chmod 755 /mnt/tests/test.sh\n"
    # Only the separate grader guest gets the hidden criteria and optional reference.
    if control == "commit":
        script = commit_script(base, delivery, bundle, release_review=release_review)
        program += put("tests/candidate.bundle", bundle)
    if control == "oracle":
        program += put("tests/reference.patch", files["solution/solution.patch"])
    program += f"""inside() {{
    env -i HOME=/root {env} /usr/sbin/chroot --userspec=1000:1000 --groups= /mnt "$@"
}}
"""
    if name == "eicrud-keyset-pagination-cursor":
        program += r'''inside /bin/bash -eu -c '
test -w /var/log
test ! -e /var/log/mongod.log
test -w /data/db
test "$(ulimit -n)" = 65536
command -v mongod >/dev/null
command -v nc >/dev/null
'
echo MONGO_LOG=ready
'''
    program += r'''inside /bin/bash -eu -c '
test "$(id -u)" = 1000
cd /app
@CLEAN@
head=$(git rev-parse HEAD)
test "$head" = "$(git rev-parse @BASE@)"
printf "HEAD %s\n" "$head"
git rev-parse HEAD^{tree}
' > /run/identity 2>/run/error
cat /run/identity
'''.replace("@BASE@", base).replace("@CLEAN@", CLEAN)
    if control == "oracle":
        start = (NEW_REVIEW+'\ngit clone --no-local -q /app "$review"\ncd "$review"' if release_review
                 else 'git clone --no-local -q /app /tmp/oracle\ncd /tmp/oracle')
        program += r'''inside /bin/bash -eu -c '
cd /app
@CLONE@
git apply --whitespace=nowarn /tests/reference.patch
git add -A
git -c user.name=oracle -c user.email=oracle@local commit --no-verify -qm "Apply reference"
git diff --binary @BASE@ HEAD > /logs/artifacts/model.patch
test -s /logs/artifacts/model.patch
@RELEASE@' >/run/collection 2>&1
'''.replace("@BASE@", base).replace("@CLONE@", start).replace("@RELEASE@", RELEASE_REVIEW if release_review else "")
    elif control == "commit":
        program += ("inside /bin/bash -eu -c " + shlex.quote(script)
                    + " verify /app /tests/candidate.bundle /logs/artifacts/model.patch >/run/collection 2>&1\n")
    else:
        program += r'''inside /bin/bash -eu -c 'cd /app
git diff --binary @BASE@ HEAD > /logs/artifacts/model.patch
test ! -s /logs/artifacts/model.patch'
'''.replace("@BASE@", base)
    program += r'''echo COLLECTED
sha256sum /mnt/logs/artifacts/model.patch
rc=0
inside /bin/bash /tests/test.sh >/run/grade 2>&1 || rc=$?
echo VERIFIER_EXIT=$rc
sha256sum /run/grade
'''
    if name == "eicrud-keyset-pagination-cursor":
        program += r'''if test -s /mnt/var/log/mongod.log; then
    echo MONGO_LOG=written
fi
if grep -q 'Waiting for connections' /mnt/var/log/mongod.log; then
    echo MONGO_LISTENING=yes
fi
'''
    program += r'''test "$rc" = 0
test -f /mnt/logs/verifier/reward.json
test ! -L /mnt/logs/verifier/reward.json
test "$(wc -c </mnt/logs/verifier/reward.json)" -le 4096
echo REWARD
base64 /mnt/logs/verifier/reward.json
echo END_REWARD
'''
    return program.encode()


def parse(raw, task, control):
    return result(raw, task, v.D[task][0], control)


def result(raw, task, checksum, control):
    v.require(control in ("nop", "oracle", "commit"), "unknown grader mode")
    text = raw.decode().replace("\r", "")
    v.require(text.rstrip().endswith("GUEST_EXIT=0") and "\nVERIFIER_EXIT=0\n" in text
              and "NET=lo" in text and "RO=1" in text, "incomplete guest or verifier")
    requests = re.findall(r"^ACCEL_REQUEST=(.*)$", text, re.M)
    v.require(requests in ([], ["kvm"]), "unexpected guest accelerator")
    head, = re.findall(r"^HEAD ([a-f0-9]{40})\n([a-f0-9]{40})$", text, re.M)
    patch, = re.findall(r"^([a-f0-9]{64})  /mnt/logs/artifacts/model.patch$", text, re.M)
    encoded, = re.findall(r"^REWARD\n([a-zA-Z0-9+/=\n]+)\nEND_REWARD$", text, re.M)
    data = v.parse(base64.b64decode(encoded.replace("\n", ""), validate=True))
    scores = {k: data[k] for k in ("reward", "p2p_passed", "p2p_total", "f2p_passed", "f2p_total")}
    v.require((patch == v.sha(b"")) == (control == "nop"), "unexpected control patch")
    return dict(task="datacurve/"+task, agent=control, checksum=checksum, valid=True, rewards=scores,
                head=head[0], tree=head[1], patch_sha256=patch, log_sha256=v.sha(raw),
                accelerator="kvm" if requests else "tcg")


def calibration_row(raw, name, mode, job):
    """Only a fresh control using the pinned grader can contribute to recalibration."""
    return measured(raw, parse(raw, name, mode), job)


def measured(raw, row, job):
    expected = [f"JOB {job['job_sha256']} MEMORY_MIB 8192 CPUS 2".encode()]
    if row["accelerator"] == "kvm":
        expected.append(b"ACCEL_REQUEST=kvm")
    expected.append(f"INITRD {job['initrd_sha256']}".encode())
    lines = raw.splitlines()
    headers = [line for line in lines if line.startswith((b"JOB ", b"INITRD ", b"ACCEL_REQUEST="))]
    v.require(headers == lines[:len(expected)] == expected, "unregistered calibration job or boot image")
    return dict(row, job_sha256=job["job_sha256"], initrd_sha256=job["initrd_sha256"],
                memory_mib=8192, cpu=2, guest_exit=0)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("name", choices=list(v.D))
    cli.add_argument("mode", choices=["nop", "oracle", "check"])
    cli.add_argument("a", type=Path, help="Cache or nop log")
    cli.add_argument("b", type=Path, help="Archive or oracle log")
    cli.add_argument("--job", type=Path, help="New private output path")
    cli.add_argument("--diagnose", action="store_true", help="Collect redacted symptoms after scoring an offline control")
    args = cli.parse_args()
    if args.diagnose and args.mode != "nop":
        cli.error("Diagnostics are restricted to an offline nop")
    if args.mode == "check":
        manifest = Path(__file__).resolve().parents[2] / "docs/acceptance/r34-r41/manifest.json"
        pins = v.parse(manifest.read_bytes())["diagnostic_calibration"]["tasks"]
        jobs = pins["grade_D"+str(list(v.D).index(args.name)+1)]["jobs"]
        rows = [calibration_row(p.read_bytes(), args.name, c, jobs[c])
                for p, c in ((args.a, "nop"), (args.b, "oracle"))]
        v.require(all(rows[0][k] == rows[1][k] for k in ("head", "tree", "accelerator")), "different baselines")
        v.deep_swe.verify_controls(args.name, rows)
        print(json.dumps(dict(rows=rows), indent=2))
    else:
        v.require(args.job and args.job.parent.stat().st_mode & 0o077 == 0, "private working directory required")
        program = job(args.a, args.b, args.name, args.mode)
        if args.diagnose:
            # Deliberately outside the measured program. This post-mortem job
            # cannot be substituted for either of the pinned grader controls.
            program += put("tests/summary.py", Path(__file__).with_name("grader_diagnostics.py").read_bytes()).encode()
            program += b"inside /bin/bash -eu -c 'exec python3 -IB /tests/summary.py' 2>/run/summary-errors\n"
        with args.job.open("xb") as output:
            output.write(program)
