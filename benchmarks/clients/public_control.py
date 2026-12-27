"""Create the public offline client overlay. No Git writes, network or model transport."""
import inspect
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "benchmarks"))
from clients import preflight
import verify_goal as v


class Sources:
    def __init__(self, directory):
        self.root = directory
        self.manifests = {name: {} for name in preflight.revisions()}

    def add(self, path, mode, raw):
        if not path.startswith("source/"):
            return
        _, name, relative = path.split("/", 2)
        target = self.root / "sources" / name / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            output.write(raw)
        target.chmod(mode & 0o755)
        self.manifests[name][relative] = [mode, len(raw), v.sha(raw)]

    def write(self):
        preflight.probes(self)
        lock = {}
        for name, revision in preflight.revisions().items():
            files = self.manifests[name]
            lock[name] = dict(commit=revision, count=len(files), digest=v.object_digest(files))
        (self.root / "sources.json").write_text(json.dumps(lock, indent=2) + "\n")


def adapt(directory, name, *replacements):
    # Only the source reader and simulated inputs differ in the isolated export.
    text = (HERE / name).read_text()
    for old, new in replacements:
        v.require(text.count(old) == 1, "unexpected export input")
        text = text.replace(old, new)
    (directory / name).write_text(text)


def export(folder):
    client = folder / "benchmarks/clients"
    client.mkdir(parents=True)
    Sources(client).write()
    for name in ("channel_fixture.py", "channel_test.py", "study_tls.py", "linked_host.py", "linked_delivery.py",
                 "native_channel.py", "native_frames.py", "native_job.py", "native_link.py", "native_runner.py", "native_receipt.py",
                 "workspace_view.py", "delivery_fixture.py", "delivery_job.py", "native_project.py", "native_shell.py", "delivery_work.sh", "runner_delivery.py",
                 "edit_job.py", "edit_fixture.py", "edit_work.sh",
                 "joint.py", "joint_image.py", "joint_project.py", "joint_shell.py", "joint_work.sh", "runner_joint.py",
                 "runner_fixture.py", "runner_inputs.py", "public_sources.py", "runner_client.py",
                 "guest.py", "exchange.py", "attempt.c", "attempt_wire.py", "submission.c", "CMakeLists.txt", "packages.json", "packages-x86_64.json"):
        shutil.copyfile(HERE / name, client / name)
    adapt(client, "preflight.py", (inspect.getsource(preflight.revisions),
                                   "sys.path.insert(0, str(HERE))\nfrom public_sources import revisions, snapshot\n"),
          ('guest.snapshot(revision, "clean")', 'snapshot(revision, "clean")'))
    adapt(client, "ledger.py", ("from goal.test_goal import experiment", "from clients.runner_fixture import setup"),
          ("self.plan = experiment()", "self.plan, meter.APPROVAL = setup(folder)"))
    adapt(client, "check_receipts.py", ("from clients import preflight", "from clients import preflight, runner_fixture"),
          ("terms = v.parse(meter.APPROVAL.read_bytes())", "terms = runner_fixture.terms()"))
    for name in ("journal", "meter", "streaming", "cli_request", "mu_chat", "collect", "runner_commit"):
        path = Path(f"benchmarks/goal/{name}.py")
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, folder / path)
    for name in ("launch.py", "worker.py", "init", "amd64/debian.lock", "amd64/alpine.lock", "amd64/boot.py"):
        path = Path("tests/guest") / name
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, folder / path)
    source = Path(v.__file__).read_text()
    checks = (source[:source.index("\ndef check_control(")]
              + source[source.index("\ndef reserve_rates("):source.index("\ndef score(")])
    (folder / "benchmarks/verify_goal.py").write_text(checks.rstrip() + "\n")


if __name__ == "__main__":
    export(Path(sys.argv[1]))
