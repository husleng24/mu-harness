"""Build one uncredentialed x86_64 client guest with the exact public HTTPX disk."""
import argparse
import os
from pathlib import Path
import platform
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import runner_client
import runner_inputs

sys.path.insert(0, str(HERE.parent / "goal"))
import runner_workspace as workspace

v = workspace.v


def run(root, output, *, edits=False, delivery=False, linked=None, prepared=None):
    v.require(linked is None or delivery, "unexpected delivery link")
    v.require(platform.system() == "Linux" and platform.machine() == "x86_64" and os.getuid() != 0
              and os.access("/dev/kvm", os.R_OK | os.W_OK) and not output.exists(), "unavailable guest")
    spec = v.parse((HERE.parent / "goal/public.json").read_bytes())["D1"]
    identity = {key: spec["identity"][key] for key in ("head", "tree", "disk_sha256")}
    v.require(spec["id"] == workspace.NAME and spec["identity"]["clean"] is True
              and identity["disk_sha256"] == spec["disk"]["disk_sha256"], "unexpected D1")
    if prepared is None:
        runner_inputs.prepare(root)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        project = Path(tmp)
        if prepared is None:
            workspace.prepare(project, spec)
        else:
            import runner_cache
            runner_cache.consume(prepared, root, project, 'D1')
        disk = project / "input.disk"
        workspace.check_disk(disk, spec["disk"])
        (project / "project.json").write_text(v.canonical(identity))
        print("Verified read-only HTTPX input", identity["disk_sha256"], flush=True)
        receipt = project / "checked.json"
        options = {"edits": True} if edits else {}
        if delivery:
            import runner_commit
            v.require(not edits, "conflicting controls")
            runner_commit.prepare(project, spec)
            _, task = runner_commit.launch_input(project, spec)
            print("Verified public task inputs", v.object_digest(task), flush=True)
            options["delivery"] = spec
            if linked is not None:
                options["linked"] = linked
        runner_client.run(root, receipt, project=project, disk=spec["disk"], **options)
        workspace.check_disk(disk, spec["disk"])
        raw = receipt.read_bytes()
    with output.open("xb") as dest:
        dest.write(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--prepared", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--edits", action="store_true")
    mode.add_argument("--delivery", action="store_true")
    args = parser.parse_args()
    try:
        run(args.folder.resolve(strict=True), args.output, edits=args.edits, delivery=args.delivery,
            prepared=args.prepared)
    except Exception as exc:
        raise SystemExit("Joint preflight failed: " + type(exc).__name__) from None
