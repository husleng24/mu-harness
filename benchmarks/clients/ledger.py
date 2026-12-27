"""Host side of the offline Submission control. No network transport or real trial inputs."""
import base64
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from guest import CLIENTS, ENTRY, Control, MODEL, check, compact

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import cli_request, journal, meter, streaming
from goal.mu_chat import MuChat
from goal.test_goal import experiment
import verify_goal as v

# One synthetic feedback control in an otherwise empty temporary database.
CONTROL_SECONDS = 300
POSITION = "R34/A/linux/feedback"
SEQUENCE = [(name, limit, n) for name in CLIENTS for limit in (2, 1) for n in range(1, limit + 1)]


class Simulation:
    def __init__(self, folder, proof):
        self.proof = proof
        self.receipts = []
        self.plan = experiment()
        raw = meter.APPROVAL.read_bytes()
        self.terms = v.parse(raw)
        policy = self.plan["policy"]
        for key in ("model", "effort", "rates", "reserve_rates", "trial_units", "total_units"):
            policy[key] = self.terms[key]
        now = time.time_ns() // 1_000_000
        self.deadline = now + CONTROL_SECONDS*1000
        policy.update(service="DeepSeek", authorization_sha256=v.sha(raw), max_requests=len(SEQUENCE),
                      window=dict(start_ms=now, end_ms=self.deadline), max_ms=self.deadline-now)
        self.plan["plan_sha256"] = v.plan_digest(self.plan)
        self.folder = folder
        self.book = journal.create(folder, self.plan)

    def _fixture(self, position, protocol, rid, stamp):
        # These markers exercise the meter with a local function as its only possible destination.
        return dict(position=position, protocol=protocol, id=rid, body_sha256=stamp, plan_sha256=self.book.plan,
                    service="DeepSeek", model=self.terms["model"], effort="high", deadline_ms=self.deadline,
                    input_bound=self.terms["max_input"], authorized=True, isolated=True,
                    grader_ready=True, price_current=True)

    def _reply(self, protocol, body, deadline):
        state = self.book.status()
        check(state["pending"] == self.key and state["reserved"] == self.terms["hold_units"]
              and protocol == self.protocol and deadline == self.deadline and self.digest == v.sha(body),
              "missing precommit or different request")
        return 200, self.control.reply(v.parse(body), upstream=True)

    def exchange(self, key, body):
        index = len(self.receipts)
        check(index < len(SEQUENCE), "extra request")
        name, limit, n = SEQUENCE[index]
        self.key = f"{name}-{limit}-{n}"
        check(self.key.encode() == key, "out-of-order request")
        if n == 1:
            self.control = Control(name, limit, self.proof)
            self.protocol = "responses" if name == "codex" else "chat"
            gate = meter.Meter(self.book, POSITION, self.protocol, self._fixture, self._reply)
            self.client = gate if name in ENTRY else MuChat(gate, model=MODEL, max_tokens=4096)
        upstream = cli_request.upstream(name, body, max_tokens=4096) if name in ENTRY else body
        self.digest = v.sha(upstream)
        reply = self.client.exchange(self.key, upstream)
        events = self.book.events(POSITION)
        check(len(events) == index+1 and events[-1]["id"] == self.key and events[-1]["settled"]
              and self.book.status()["pending"] is None, "unsettled control")
        wire = streaming.frames(self.protocol, reply) if name in ENTRY else reply
        self.receipts.append(dict(id=self.key, protocol=self.protocol, client_sha256=v.sha(body),
                                  request_sha256=self.digest, reply_sha256=v.sha(reply), wire_sha256=v.sha(wire)))
        return wire

    def finish(self):
        reopened = journal.Journal(self.folder, self.plan)
        events = reopened.events(POSITION)
        status = reopened.status()
        check(len(events) == len(self.receipts) == len(SEQUENCE) and status["pending"] is None
              and status["reserved"] == 0 and [e["id"] for e in events] == [r["id"] for r in self.receipts]
              and v.account(events, reopened.policy, dict(units=0, requests=set())) == status["charged"],
              "incomplete synthetic ledger")
        return dict(synthetic=True, external_inference=False, settled=len(events), pending=0,
                    simulated_units=status["charged"], events=events, receipts=self.receipts,
                    meter_sha256=v.meter_digest(events))


def run(command, folder, proof, *, arch):
    """Run the trusted offline image. Never print or persist raw client frames."""
    import check_receipts

    accelerator = command[command.index("-accel")+1].split(",")[0]
    header = f"HOST_GUEST {arch} {accelerator}"
    print(header, flush=True)

    def timeout(*args):
        raise TimeoutError("client control deadline")

    started = time.monotonic()
    sim = Simulation(folder, proof)
    env = {"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C"}
    with subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          env=env, stderr=subprocess.DEVNULL) as guest:
        previous = signal.signal(signal.SIGALRM, timeout)
        try:
            remaining = CONTROL_SECONDS - (time.monotonic() - started)
            check(remaining > 0, "client boot deadline")
            signal.setitimer(signal.ITIMER_REAL, remaining)
            transcript = [header]
            total = 0
            while line := guest.stdout.readline(1048640):
                total += len(line)
                check(total <= 8*1048576 and line.endswith(b"\n"), "invalid console frame")
                line = line.removesuffix(b"\n").removesuffix(b"\r")
                if line.startswith(b"EXCHANGE "):
                    _, key, body = line.split(b" ", 2)
                    reply = sim.exchange(key, body)
                    digest = sim.receipts[-1]["reply_sha256"].encode()
                    guest.stdin.write(b"REPLY " + key + b" " + digest + b" " + base64.b64encode(reply) + b"\n")
                    guest.stdin.flush()
                else:
                    transcript.append(line.decode("utf-8"))
                    print(transcript[-1], flush=True)
            check(guest.wait() == 0, "guest did not complete")
            result = sim.finish()
            elapsed = time.monotonic() - started
            check(elapsed < CONTROL_SECONDS and time.time_ns() // 1_000_000 < sim.deadline,
                  "late guest completion")
            transcript.extend([f"HOST_ELAPSED_MS {int(elapsed*1000)}", "LEDGER "+compact(result)])
            check_receipts.check(transcript, arch)
            print(*transcript[-2:], sep="\n", flush=True)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)
            if guest.poll() is None:
                guest.kill()
