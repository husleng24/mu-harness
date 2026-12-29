"""Check pinned client inputs or boot one disconnected guest. No host project execution."""
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
import secrets
import subprocess
import time
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
GUEST = HERE.parents[1] / "tests" / "guest"
PROFILES = ("aarch64", "x86_64-tcg", "x86_64-kvm")

sys.path.insert(0, str(GUEST))
import launch as guest


def verify(stream, lock):
    if stream.seek(0, 2) != lock["size"]:
        raise ValueError("package length mismatch")
    for algorithm in ("sha256", "sha512"):
        stream.seek(0)
        digest = hashlib.file_digest(stream, algorithm)
        if algorithm == "sha256" and digest.hexdigest() != lock["sha256"]:
            raise ValueError("package SHA-256 mismatch")
        if algorithm == "sha512" and "sha512-" + base64.b64encode(digest.digest()).decode() != lock["integrity"]:
            raise ValueError("package SRI mismatch")
    stream.seek(0)


def mapped(name, path, *, arch="aarch64"):
    if not path.startswith("package/"):
        raise ValueError("unexpected package layout")
    relative = path[8:]
    if name in ("node-linux-arm64", "node-linux-x64"):
        return "clients/bin/node" if relative == "bin/node" else None
    if name == "@openai/codex":
        prefix = f"vendor/{arch}-unknown-linux-musl/"
        if relative.startswith(prefix):
            return "clients/codex/" + relative[len(prefix):]
        return None
    if name == "@earendil-works/pi-coding-agent":
        if relative == "package.json" or relative.startswith("dist/bundle/"):
            return "clients/pi/" + relative
        return None
    return "clients/pi/node_modules/" + name + "/" + relative


def packages(cache, image=None, *, arch="aarch64"):
    """Verify the offline client archives and add their files to the matching Linux guest."""
    if arch not in ("aarch64", "x86_64"):
        raise ValueError("unsupported client architecture")
    lock = json.loads((HERE / "packages.json").read_bytes())
    if arch == "x86_64":
        extra = json.loads((HERE / "packages-x86_64.json").read_bytes())
        codex = lock["@openai/codex"]["version"].removesuffix("-linux-arm64")
        if (set(extra) != {"node-linux-x64", "@openai/codex"}
                or extra["node-linux-x64"]["version"] != lock["node-linux-arm64"]["version"]
                or extra["@openai/codex"]["version"] != codex + "-linux-x64"):
            raise ValueError("client package versions differ across architectures")
        del lock["node-linux-arm64"]
        lock.update(extra)
    identities = {}
    for name, entry in lock.items():
        url = urlsplit(entry["url"])
        if url.scheme != "https" or url.netloc != "registry.npmjs.org":
            raise ValueError("unexpected package origin")
        path = cache / Path(url.path).name
        with path.open("rb") as stream:
            verify(stream, entry)
            with tarfile.open(fileobj=stream, mode="r|gz") as archive:
                for member in archive:
                    if not member.isfile():
                        continue
                    dest = mapped(name, member.name, arch=arch)
                    if not dest:
                        continue
                    if dest in identities or any(p in ("", ".", "..") for p in dest.split("/")):
                        raise ValueError("unexpected member name")
                    content = archive.extractfile(member).read()
                    executable = bool(member.mode & 0o111)
                    identities[dest] = hashlib.sha256(content).hexdigest()
                    if image is not None:
                        image.add(dest, 0o100755 if executable else 0o100644, content)
    for path in ("clients/bin/node", "clients/codex/bin/codex", "clients/pi/dist/bundle/cli.js"):
        if path not in identities:
            raise ValueError("missing client entry for " + arch)
        print("ENTRY", path, identities[path], flush=True)
    digest = hashlib.sha256(json.dumps(identities, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    print("FILES", len(identities), digest, flush=True)
    return digest


def revisions():
    manifest = HERE.parents[1] / "docs/acceptance/r34-r41/manifest.json"
    versions = json.loads(manifest.read_bytes())["versions"]
    return {"mu-"+tag.lower(): versions[tag]["commit"] for tag in ("A", "B")}


def source_inventory(image, pinned):
    """Write the build inputs and return the exact inventory measured while writing."""
    lock = {}
    # Product snapshots include historical revisions from before the env rename.
    sources = {"CMakeLists.txt", "adapters", "app", "cmake", "env", "environment", "host", "include",
               "mukernel", "third_party"}
    for name, revision in pinned.items():
        manifest = {}
        for path, (mode, raw) in guest.snapshot(revision, "clean").items():
            if path.split("/", 1)[0] in sources:
                image.add(f"source/{name}/{path}", mode, raw)
                manifest[path] = [mode, len(raw), guest.digest(raw)]
        encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        lock[name] = dict(commit=revision, count=len(manifest), digest=guest.digest(encoded))
    return lock


def probes(image):
    pinned = revisions()
    for name, row in source_inventory(image, pinned).items():
        print("SOURCE", name, row["commit"], row["count"], row["digest"], flush=True)
    image.add("revisions.json", 0o100444, json.dumps(pinned).encode())
    for path in ("CMakeLists.txt", "submission.c", "attempt.c"):
        image.add("control/" + path, 0o100444, (HERE / path).read_bytes())


def machine(inputs, profile):
    """Select one kernel and accelerator before packaging any client or source."""
    if profile == "aarch64":
        return guest.checked(inputs / "kernel", guest.KERNEL), guest.command()
    if profile not in ("x86_64-tcg", "x86_64-kvm"):
        raise ValueError("Unknown client guest profile")
    from amd64 import boot

    args = boot.command(8192, 2, None, kvm=profile == "x86_64-kvm")
    lock = (GUEST / "amd64/alpine.lock").read_text().splitlines()
    pins = {name: sha for sha, name in (line.split() for line in lock)}
    return guest.checked(inputs / "vmlinuz-virt", pins["vmlinuz-virt"]), args


CLI_MODULES = ("cli_frames.py", "cli_http.py", "cli_paths.py", "cli_process.py", "cli_stream.py", "pi_bridge.py", "pi_files.py",
               "pi_job.py", "pi_session.py", "pi_callback.mjs", "pi_extension.mjs", "pi_operations.mjs",
               "codex_job.py", "codex_session.py", "codex_bridge.py", "codex_observation.py", "codex_feedback.py", "codex_patch.py")


def assignment(task, cli):
    name, separator, prompt = task.partition(b"\n")
    if (name not in ((b"pi", b"codex") if cli else (b"mu-a", b"mu-b")) or not separator
            or not 0 < len(prompt) <= 16384 or b"\0" in prompt):
        raise ValueError("Unexpected diagnostic assignment")
    prompt.decode()
    return name


def run(cache, inputs, runtime, profile, *, project=None, edits=False, delivery=False, linked=False, study=False,
        cli=False):
    if cli and not study:
        raise ValueError("CLI guest requires the study link")
    if study and (not delivery or linked):
        raise ValueError("Diagnostic requires a dedicated client launch")
    if linked and not delivery:
        raise ValueError("Linked mode requires delivery")
    if edits and delivery:
        raise ValueError("Choose a single control")
    if (edits or delivery) and (project is None or profile != "x86_64-kvm"):
        raise ValueError("Edit control requires the measured project and KVM")
    sys.path.insert(0, str(HERE))
    import ledger

    kernel, args = machine(inputs, profile)
    arch = profile.partition("-")[0]
    proof = secrets.token_hex(16)
    with tempfile.TemporaryDirectory(prefix="mu-clients-") as directory:
        folder = Path(directory)
        (folder / "kernel").write_bytes(kernel)
        # The kernel reserves the incoming image while unpacking the root
        # filesystem. Compress it so both fit even in the smaller ARM guest.
        with gzip.open(folder / "initrd.cpio", "xb", compresslevel=1) as stream:
            image = guest.Initramfs(stream)
            users = {0: "root", 1000: "mu", 1001: "fixture", 1002: "build",
                     1003: "pi", 1004: "codex", 1005: "candidate"}
            image.add("etc/passwd", 0o100644, "".join(
                f"{name}:x:{uid}:{uid}:{name}:/{name}:/bin/bash\n" for uid, name in users.items()).encode())
            image.add("etc/group", 0o100644, "".join(
                f"{name}:x:{uid}:\n" for uid, name in users.items()).encode())
            image.system(inputs, runtime, arch=arch)
            probes(image)
            image.add("privileged", 0o100600)
            packages(cache, image, arch=arch)
            if project is None:
                image.add("src/proof", 0o100444, proof.encode() + b"\n")
                image.add("job", 0o100755, (HERE / "guest.py").read_bytes())
            else:
                import joint_image
                import joint_project
                import guest as client
                client.COMMAND = joint_project.READ
                joint_image.attach(image, folder, args, project, inputs)
                image.add("src", 0o040755)
                image.add("joint-token", 0o100400, proof.encode() + b"\n")
                if delivery:
                    import delivery_fixture
                    sys.path.insert(0, str(HERE.parent / "goal"))
                    import collect
                    base = json.loads((project / "project.json").read_bytes())["head"]
                    image.add("collect.sh", 0o100400, collect.script(base).encode())
                    if study:
                        task = (project / "study-task").read_bytes()
                        name = assignment(task, cli)
                        if cli:
                            image.add("cli-study", 0o100444, name+b"\n")
                        image.add("study-task", 0o100444, task)
                    else:
                        image.add("joint-command", 0o100444, delivery_fixture.COMMAND.encode())
                else:
                    image.add("joint-command", 0o100444, client.COMMAND.encode())
                image.add("project.json", 0o100400, (project / "project.json").read_bytes())
                files = [("guest.py", "guest.py", 0o100644), ("attempt_wire.py", "attempt_wire.py", 0o100644)]
                if delivery:
                    common = ("workspace_view.py", "native_shell.py", "native_project.py", "joint_project.py")
                    modules = ("native_channel.py", "native_frames.py") if study else (
                        "joint_shell.py", "edit_fixture.py", "edit_job.py", "delivery_fixture.py")
                    shell = "native_shell.py"
                    if cli:
                        modules += CLI_MODULES
                        if name == b"codex":
                            shell = "codex_bridge.py"
                            files.extend([(shell, "codex-hook", 0o100755),
                                          ("codex_hooks.json", "etc/codex/hooks.json", 0o100444)])
                    files.extend((name, name, 0o100644) for name in common+modules)
                    job = "native_job.py" if study else "delivery_job.py"
                    files.extend([(job, "job", 0o100755), ("delivery_work.sh", "work-job", 0o100600),
                                  (shell, "proof-shell", 0o100755)])
                elif edits:
                    # There is no command interpreter available to the edit fixture.
                    image.add("proof-shell", 0o100755, b"#!/bin/sh\nexit 1\n")
                    files.extend([("edit_job.py", "job", 0o100755), ("edit_fixture.py", "edit_fixture.py", 0o100644),
                                  ("edit_work.sh", "work-job", 0o100600)])
                else:
                    files.extend([("joint.py", "job", 0o100755), ("joint_shell.py", "proof-shell", 0o100755),
                                  ("joint_project.py", "joint_project.py", 0o100644),
                                  ("joint_work.sh", "work-job", 0o100600)])
                if linked:
                    image.add("linked-delivery", 0o100444, b"1\n")
                    files.append(("linked_delivery.py", "linked_delivery.py", 0o100644))
                for source, target, mode in files:
                    content = (HERE / source).read_bytes()
                    if linked and target == "job":
                        marker = b"LINKED = False\n"
                        if content.count(marker) != 1:
                            raise ValueError("Unrecognized delivery entry")
                        content = content.replace(marker, b"LINKED = True\n")
                    image.add(target, mode, content)
            image.add("suite", 0o100444, b"r41\n")
            image.add("init", 0o100755, (GUEST / "init").read_bytes())
            image.add("worker.py", 0o100644, (GUEST / "worker.py").read_bytes())
            image.finish()
        with (folder / "initrd.cpio").open("rb") as stream:
            print("INITRD", hashlib.file_digest(stream, "sha256").hexdigest(), flush=True)
        if edits or delivery:
            # A linked fixture requires a live decision on the trusted console for each frame.
            if study:
                flags = ("-smp", "-m", "-nic")
                if any(args.count(key) != 1 for key in flags):
                    raise ValueError("Missing or ambiguous study resource limit")
                print("STUDY_PLATFORM", *(args[args.index(key)+1] for key in flags),
                      time.time_ns()//1_000_000, flush=True)
            print("HOST_GUEST", arch, args[args.index("-accel")+1].split(",")[0], flush=True)
            start = time.monotonic()
            subprocess.run(args, cwd=folder, stdin=None if linked or study else subprocess.DEVNULL,
                           check=True, timeout=11400 if study else ledger.CONTROL_SECONDS)
            print("HOST_ELAPSED_MS", int((time.monotonic()-start)*1000), flush=True)
        else:
            ledger.run(args, folder, proof, arch=arch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--guest", choices=PROFILES, default="aarch64")
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--runtime-inputs", type=Path)
    parser.add_argument("--project", type=Path, help="Attach the offline D1 control to the KVM guest")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--edits", action="store_true")
    mode.add_argument("--delivery", action="store_true")
    mode.add_argument("--linked-delivery", action="store_true")
    mode.add_argument("--native-study", action="store_true")
    mode.add_argument("--cli-study", action="store_true")
    options = parser.parse_args()
    if options.project and (options.guest != "x86_64-kvm" or not options.inputs):
        parser.error("Joint control requires an explicit KVM profile and inputs")
    if bool(options.inputs) != bool(options.runtime_inputs):
        parser.error("Both offline guest directories are required for boot")
    if options.inputs:
        study = options.native_study or options.cli_study
        run(options.cache, options.inputs, options.runtime_inputs, options.guest,
            project=options.project, edits=options.edits, study=study, cli=options.cli_study,
            delivery=options.delivery or options.linked_delivery or study, linked=options.linked_delivery)
    else:
        packages(options.cache, arch=options.guest.partition("-")[0])


if __name__ == "__main__":
    main()
