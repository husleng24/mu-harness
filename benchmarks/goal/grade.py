"""Prepare and check one D control. The host never executes an archived program."""
import argparse
import base64
import io
import json
from pathlib import Path
import re
import shlex
import tarfile
import tempfile
import tomllib

import images
import inventory
from goal.seal import v


def material(archive, task):
    """Only selected D files may leave the pinned task archive."""
    from dirhash import dirhash

    raw = archive.read_bytes()
    v.require(v.sha(raw) == inventory.ARCHIVE and task in v.D, "unregistered input")
    prefix = f"deep-swe-{inventory.smoke.DEEP[1]}/tasks/{task}/"
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as source, tempfile.TemporaryDirectory() as tmp:
        for info in source:
            if not info.name.startswith(prefix) or info.isdir():
                continue
            path = info.name[len(prefix):]
            v.require(info.isfile() and re.fullmatch(r"[\w./-]+", path) and path not in files
                      and not path.startswith("/") and ".." not in path, "invalid task member")
            data = source.extractfile(info).read()
            files[path] = data
            target = Path(tmp)/path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        v.require(dirhash(tmp, "sha256") == v.D[task][0], "task directory mismatch")
    return files


def put(path, data):
    text = base64.encodebytes(data).decode("ascii")
    return f"base64 -d > /mnt/{path} <<'MU_DATA'\n{text}MU_DATA\n"


def job(cache, archive, name, control):
    source = json.loads(images.SOURCE.read_bytes())["diagnostic"][name]
    images.catalog(cache, {name: source})
    cfg = json.loads((cache/(name+"-config.json")).read_bytes())["config"]
    files = material(archive, name)
    spec = tomllib.loads(files["task.toml"].decode())
    collect, = spec["verifier"]["collect"]
    match = re.fullmatch(r"cd /app && mkdir -p /logs/artifacts && git config --global --add safe.directory /app "
                         r"&& git diff --binary ([0-9a-f]{7,40}) HEAD > /logs/artifacts/model.patch",
                         collect["command"])
    v.require(match and spec["environment"]["docker_image"] == source["image"]
              and control in ("nop", "oracle"), "unsupported collection")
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
    for leaf in ("config.json", "grader.py", "test.patch", "test.sh"):
        program += put("tests/"+leaf, files["tests/"+leaf])
    program += "chmod 755 /mnt/tests/test.sh\n"
    # Only the separate grader guest gets the hidden criteria and optional reference.
    if control == "oracle":
        program += put("tests/reference.patch", files["solution/solution.patch"])
    program += f"""inside() {{
    env -i HOME=/root {env} /usr/sbin/chroot --userspec=1000:1000 --groups= /mnt "$@"
}}
"""
    program += r'''inside /bin/bash -eu -c '
test "$(id -u)" = 1000
cd /app
test -z "$(git status --porcelain)"
head=$(git rev-parse HEAD)
test "$head" = "$(git rev-parse @BASE@)"
printf "HEAD %s\n" "$head"
git rev-parse HEAD^{tree}
' > /run/identity 2>/run/error
cat /run/identity
'''.replace("@BASE@", base)
    if control == "oracle":
        program += r'''inside /bin/bash -eu -c '
cd /app
git clone --no-local -q /app /tmp/oracle
cd /tmp/oracle
git apply --whitespace=nowarn /tests/reference.patch
git add -A
git -c user.name=oracle -c user.email=oracle@local commit --no-verify -qm "Apply reference"
git diff --binary @BASE@ HEAD > /logs/artifacts/model.patch
test -s /logs/artifacts/model.patch
' >/run/collection 2>&1
'''.replace("@BASE@", base)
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
test "$rc" = 0
test -f /mnt/logs/verifier/reward.json
test ! -L /mnt/logs/verifier/reward.json
test "$(wc -c </mnt/logs/verifier/reward.json)" -le 4096
echo REWARD
base64 /mnt/logs/verifier/reward.json
echo END_REWARD
'''
    return program.encode()


def parse(raw, task, control):
    text = raw.decode().replace("\r", "")
    v.require(text.rstrip().endswith("GUEST_EXIT=0") and "\nVERIFIER_EXIT=0\n" in text
              and "NET=lo" in text and "RO=1" in text, "incomplete guest or verifier")
    head, = re.findall(r"^HEAD ([a-f0-9]{40})\n([a-f0-9]{40})$", text, re.M)
    patch, = re.findall(r"^([a-f0-9]{64})  /mnt/logs/artifacts/model.patch$", text, re.M)
    encoded, = re.findall(r"^REWARD\n([a-zA-Z0-9+/=\n]+)\nEND_REWARD$", text, re.M)
    data = v.parse(base64.b64decode(encoded.replace("\n", ""), validate=True))
    scores = {k: data[k] for k in ("reward", "p2p_passed", "p2p_total", "f2p_passed", "f2p_total")}
    v.require((patch == v.sha(b"")) == (control == "nop"), "unexpected control patch")
    return dict(task="datacurve/"+task, agent=control, checksum=v.D[task][0], valid=True, rewards=scores,
                head=head[0], tree=head[1], patch_sha256=patch, log_sha256=v.sha(raw))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("name", choices=list(v.D))
    cli.add_argument("mode", choices=["nop", "oracle", "check"])
    cli.add_argument("a", type=Path, help="Cache or nop log")
    cli.add_argument("b", type=Path, help="Archive or oracle log")
    cli.add_argument("--job", type=Path, help="New private output path")
    args = cli.parse_args()
    if args.mode == "check":
        rows = [parse(p.read_bytes(), args.name, c) for p, c in ((args.a, "nop"), (args.b, "oracle"))]
        v.require(all(rows[0][k] == rows[1][k] for k in ("head", "tree")), "different baselines")
        v.deep_swe.verify_controls(args.name, rows)
        print(json.dumps(dict(rows=rows), indent=2))
    else:
        v.require(args.job and args.job.parent.stat().st_mode & 0o077 == 0, "private working directory required")
        with args.job.open("xb") as output:
            output.write(job(args.a, args.b, args.name, args.mode))
