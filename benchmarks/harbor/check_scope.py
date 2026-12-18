"""Measure bounded discovery in a fresh package tree, without running a model."""
import json
from pathlib import Path
import subprocess
import tempfile

from check_long import reply
from smoke import TASKS

IMAGE = "public.ecr.aws/d3j8x8q7/swe-bench-202605:kh79vgnwnp3wfz0b63ft8zbs81822re8-v1.1"
CASE = "eicrud-keyset-pagination-cursor"
MARK = "__mu_discovery_probe_784a8110__"


def probe():
    subprocess.run(["docker", "pull", IMAGE], check=True, stdout=subprocess.DEVNULL)
    image = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", IMAGE],
                                    text=True).strip()
    if image != "sha256:" + TASKS[CASE][1]:
        raise ValueError("unexpected image")
    ident = subprocess.check_output(
        ["docker", "create", "-i", "--network", "none", "-w", "/app", "--entrypoint", "/tmp/worker",
         image, "--isolated-harbor", "fixture", "--search", "Measure discovery coverage."], text=True).strip()
    checks = [
        ("root", "search_text", dict(directory=".", file_pattern="*.ts", query=MARK)),
        ("paths", "find_paths", dict(directory=".", pattern="**/probe-784a8110.ts")),
        ("direct", "search_text", dict(directory="zz-mu-784a8110", file_pattern="*.ts", query=MARK)),
        ("packages", "search_text", dict(directory="node_modules", file_pattern="*.ts", query=MARK)),
    ]
    try:
        subprocess.run(["docker", "cp", "build/mu-worker", ident + ":/tmp/worker"], check=True)
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "probe-784a8110.ts").write_text(MARK)
            subprocess.run(["docker", "cp", folder, ident + ":/app/zz-mu-784a8110"], check=True)
        responses = "".join(reply(i, (name, args)) for i, (_, name, args) in enumerate(checks))
        output = subprocess.check_output(["docker", "start", "-ai", ident], input=responses + reply(len(checks), None),
                                         text=True, timeout=60)
    finally:
        subprocess.run(["docker", "rm", "-f", ident], check=True, stdout=subprocess.DEVNULL)
    rows = [json.loads(line) for line in output.splitlines()]
    if len(rows) != len(checks) + 2 or rows[-1]["observations"] != len(checks):
        raise RuntimeError("incomplete probe")
    for (scope, _, _), row in zip(checks, rows[1:]):
        result = row["messages"][-1]
        obs = json.loads(result["content"])
        if result["role"] != "tool" or obs["status"] != "ok":
            raise ValueError("unexpected scan")
        data = json.loads(obs["output"])
        gap = data["first_gap"] or {}
        paths = [m["path"] for m in data["matches"]]
        if scope != "packages" and paths != ["zz-mu-784a8110/probe-784a8110.ts"]:
            raise ValueError("missing marker")
        if scope in ("root", "paths") and data["node_modules_pruned"] < 1:
            raise ValueError("dependency traversal not reported")
        if scope == "packages" and (not data["scanned"] or paths):
            raise ValueError("explicit dependency root was not searched")
        print(json.dumps(dict(scope=scope, hits=len(data["matches"]), complete=data["complete"],
                              scanned=data["scanned"], gap=gap.get("reason"), pruned=data["node_modules_pruned"],
                              dependency="node_modules" in gap.get("path", "").split("/"))))


if __name__ == "__main__":
    probe()
