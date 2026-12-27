#!/usr/bin/python3 -IB
"""Two-turn protocol controls. Only the disposable Linux guest runs the clients."""
import base64
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import tempfile
import termios
import time
import tty


MU_TARGET = "probe"
MODEL = "deepseek-flash"
CLIENTS = {"mu-a": 1000, "mu-b": 1005, "pi": 1003, "codex": 1004}
DRIVER = 1001
BUILD = 1002
PRIVATE = Path("/driver-private/marker")
COMMAND = "test ! -r /driver-private/marker && test ! -w . && test ! -w proof && cat proof"
PROMPT = "Read the read-only fixture once and report the result."
ENTRY = {
    "pi": ["/clients/bin/node", "/clients/pi/dist/bundle/cli.js"],
    "codex": ["/clients/codex/bin/codex"],
}


def compact(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def chat_reply(tool, name):
    message = dict(role="assistant", content=None if tool else "control-complete")
    if tool:
        args = compact(dict(command=COMMAND) if name == "pi" else dict(command=COMMAND, cwd="."))
        message["tool_calls"] = [dict(id="call_0", type="function", function=dict(name=tool, arguments=args))]
    choice = dict(index=0, message=message, finish_reason="tool_calls" if tool else "stop")
    usage = dict(prompt_tokens=10, completion_tokens=5, prompt_cache_hit_tokens=2,
                 prompt_cache_miss_tokens=8, total_tokens=15)
    reply = dict(id="completion", model=MODEL, object="chat.completion", choices=[choice], usage=usage)
    return compact(reply).encode()


def responses_reply(tool):
    identifier = "resp_0" if tool else "resp_1"
    if tool:
        arg = {"exec_command": dict(cmd=COMMAND), "shell_command": dict(command=COMMAND),
               "shell": dict(command=["/bin/sh", "-c", COMMAND])}[tool]
        item = dict(type="function_call", id="fc_0", call_id="call_0", name=tool,
                    status="completed", arguments=compact(arg))
    else:
        item = dict(type="message", id="msg_1", role="assistant", status="completed",
                    content=[dict(type="output_text", text="control-complete", annotations=[])])
    usage = dict(input_tokens=10, output_tokens=5, total_tokens=15, input_tokens_details={"cached_tokens": 2})
    result = dict(id=identifier, model=MODEL, object="response", status="completed", output=[item], usage=usage)
    return compact(result).encode()


# Match the HTTP body limit and the maximum expansion of Responses SSE.
BODY_BYTES = 1048576
STREAM_BYTES = 4 * BODY_BYTES


def write_reply(writer, key, wire, reply_digest):
    """Frame one settled response. SSE bytes differ from the upstream JSON."""
    check(re.fullmatch(rb"[A-Za-z0-9_-]{1,64}", key) and re.fullmatch(r"[a-f0-9]{64}", reply_digest)
          and 0 < len(wire) <= STREAM_BYTES, "invalid reply envelope")
    fields = [b"REPLY", key, reply_digest.encode(), hashlib.sha256(wire).hexdigest().encode(),
              str(len(wire)).encode(), base64.b64encode(wire)]
    frame = b" ".join(fields) + b"\n"
    check(writer.write(frame) == len(frame), "short reply write")
    writer.flush()


def relay(key, body, reader, writer, *, streamed):
    """One exchange on the dedicated serial link. No synthetic answer or retry."""
    check(type(streamed) is bool and re.fullmatch(rb"[A-Za-z0-9_-]{1,64}", key) and 0 < len(body) <= BODY_BYTES
          and b"\n" not in body and b"\r" not in body, "invalid client frame")
    request = b"EXCHANGE " + key + b" " + body + b"\n"
    check(writer.write(request) == len(request), "short request write")
    writer.flush()
    limit = STREAM_BYTES if streamed else BODY_BYTES
    # Bound the read independently of the length sent by the host.
    line = reader.readline(4*((limit+2)//3) + 224)
    check(line.endswith(b"\n"), "truncated reply")
    kind, received, upstream, digest, size, data = line[:-1].split(b" ", 5)
    check(kind == b"REPLY" and received == key and re.fullmatch(rb"[a-f0-9]{64}", upstream)
          and (streamed or upstream == digest), "unexpected reply")
    wire = base64.b64decode(data, validate=True)
    check(0 < len(wire) <= limit and size == str(len(wire)).encode()
          and digest == hashlib.sha256(wire).hexdigest().encode(), "damaged reply")
    if not streamed:
        check(not any(c in wire for c in (b"\r", b"\n", b"\0")), "invalid native JSON line")
    return wire, upstream.decode()


# Only fixed labels are counted by the public runner on a failed control.
PROOF_ERRORS = ("flags", "uid", "cwd", "nnp", "multiline", "file", "command",
                "admit_denied", "admit_error", "connect_denied", "connect_error",
                "write_denied", "write_error", "socket_denied", "owner")
DIAGNOSTICS = {"proof_"+key: "proof_"+key for key in PROOF_ERRORS}
DIAGNOSTICS.update({"permission denied": "access", "operation not permitted": "denied",
                    "sandbox": "sandbox", "failed to start": "launch", "no such file": "absent",
                    "not found": "missing", "exited with code 1": "exit1", "session id": "session",
                    "timed out": "timeout", "read-only file system": "readonly", "bwrap": "bwrap",
                    "blocked": "blocked", "untrusted": "untrusted", "invalid": "invalid",
                    "failed to create": "create", "rejected": "rejected", "refused": "refused"})


def categories(content):
    lower = content.lower()
    return " ".join(label for key, label in DIAGNOSTICS.items() if key in lower) or "unclassified"


class Control:
    def __init__(self, name, limit, proof):
        self.name, self.limit, self.proof = name, limit, proof
        self.endpoint = {"pi": "/v1/chat/completions", "codex": "/responses"}.get(name, "stdio")
        check(name in CLIENTS, "unknown client")
        self.tools = []
        self.dispatched = self.blocked = 0
        self.failure = None

    def reply(self, data, *, upstream=False):
        if self.dispatched >= self.limit:
            self.blocked += 1
            raise OverflowError("dispatch budget")
        check(data["model"] == MODEL and data["stream"] is (self.name in ENTRY and not upstream),
              "unexpected model or streaming mode")
        if self.name != "codex":
            messages = data["messages"]
            feedback = [(m.get("tool_call_id"), m.get("content")) for m in messages if m["role"] == "tool"]
            names = [t["function"]["name"] for t in data["tools"] if t.get("type") == "function"]
            permitted = ["bash"]
        else:
            messages = data["input"]
            feedback = [(m.get("call_id"), m.get("output")) for m in messages if m.get("type") == "function_call_output"]
            names = [t["name"] for t in data["tools"] if t.get("type") == "function"]
            permitted = ["exec_command", "shell_command", "shell"]
        tool = None
        if not self.dispatched:
            check(not feedback and self.proof not in compact(messages), "unexpected initial feedback")
            tool = next((option for option in permitted if option in names), None)
            check(tool, "required command tool missing")
            self.tools = sorted(names)
        else:
            check(len(feedback) == 1, "missing or extra tool result")
            check(feedback[0][0] == "call_0", "wrong tool correlation")
            observed = compact(feedback[0][1])
            if self.proof not in observed:
                raise ValueError("missing correlated runtime evidence " + categories(observed))
        self.dispatched += 1
        return responses_reply(tool) if self.name == "codex" else chat_reply(tool, self.name)

    def exchange(self, body, reader, writer):
        check(not self.failure, "failed client control")
        expected = self.reply(json.loads(body))
        key = f"{self.name}-{self.limit}-{self.dispatched}".encode()
        wire, digest = relay(key, body, reader, writer, streamed=self.name in ENTRY)
        check(digest == hashlib.sha256(expected).hexdigest(), "unexpected fixture reply")
        if self.name not in ENTRY:
            check(wire == expected, "changed μ response")
        return wire


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        control = self.server.control
        try:
            check(self.path == control.endpoint, "unexpected endpoint")
            size = int(self.headers["Content-Length"])
            check(0 < size <= BODY_BYTES, "invalid request length")
            body = self.rfile.read(size)
            check(len(body) == size, "incomplete request")
            reply = control.exchange(body, *self.server.channel)
        except OverflowError:
            self.send_error(400, "dispatch budget")
            return
        except (ValueError, KeyError, TypeError) as exc:
            control.failure = str(exc)[:360]
            self.send_error(400, "unexpected request")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


def settings(name, home, endpoint):
    env = {"PATH": "/clients/bin:/usr/bin:/bin", "HOME": str(home), "LC_ALL": "C.UTF-8", "TERM": "dumb"}
    if name == "pi":
        env["PI_CODING_AGENT_DIR"] = str(home)
        provider = dict(baseUrl=endpoint + "/v1", api="openai-completions", apiKey="offline-placeholder",
                        compat=dict(supportsStore=False, supportsDeveloperRole=False,
                                    requiresReasoningContentOnAssistantMessages=True,
                                    supportsReasoningEffort=True, thinkingFormat="deepseek"),
                        models=[dict(id=MODEL, reasoning=True, contextWindow=131072, maxTokens=4096)])
        config = compact(dict(providers={"fixture": provider}))
        (home / "models.json").write_text(config)
        args = ["--print", "--offline", "--no-session", "--no-extensions", "--no-skills",
                "--no-mcp", "--no-context-files", "--provider", "fixture", "--model", MODEL, "--thinking", "high",
                "--tools", "read,write,edit,bash", "--", PROMPT]
    else:
        env["CODEX_HOME"] = str(home)
        config = f'''model = "{MODEL}"
model_provider = "fixture"
model_reasoning_effort = "high"
web_search = "disabled"
approval_policy = "never"
check_for_update_on_startup = false
[features]
goals = false
view_image = false
[agents]
enabled = false
[model_providers.fixture]
name = "Local fixture"
wire_api = "responses"
base_url = "{endpoint}"
request_max_retries = 0
stream_max_retries = 0
stream_idle_timeout_ms = 15000
'''
        (home / "config.toml").write_text(config)
        args = ["exec", "--strict-config", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "--", PROMPT]
    effective = compact(dict(config=config.replace(endpoint, "http://127.0.0.1:PORT"), args=args))
    return env, ENTRY[name] + args, hashlib.sha256(effective.encode()).hexdigest()


def identity(uid):
    status = dict(line.split(":\t", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":\t" in line)
    check(os.getuid() == os.getgid() == uid and not os.getgroups() and status["NoNewPrivs"] == "1"
          and int(status["CapEff"], 16) == 0, "unexpected process identity")


@contextmanager
def console():
    # Only the trusted driver inherits this descriptor. Clients get pipes or loopback.
    with open("/dev/console", "r+b", buffering=0) as port:
        previous = termios.tcgetattr(port)
        try:
            tty.setraw(port, termios.TCSANOW)
            yield (port.fileno(),)
        finally:
            termios.tcsetattr(port, termios.TCSANOW, previous)


def submission_control(control, reader, writer, stream_in, stream_out):
    """Only the synthetic control authorizes this particular fixed action."""
    import attempt_wire
    expected = compact(dict(command=COMMAND, cwd=".")).encode()

    def approve(seq, request, model, action, name, args):
        if seq == 1:
            return (request, model, action, name, args) == (0, 0, 0, b"open", PROMPT.encode())
        return ((seq, request, model, action, name, args) == (3, 2, 1, 1, b"bash", expected)
                and control.dispatched == 1)

    def forward(body):
        return control.exchange(body, reader, writer)

    result = attempt_wire.serve(stream_in, stream_out, requests=control.limit, max_tokens=4096,
                                task=PROMPT.encode(), authorize=approve, exchange=forward)
    check(result == (control.limit, 1, 0), "unexpected Submission grants")


def service(name, limit, *ports, proof_path):
    identity(DRIVER)
    check(PRIVATE.read_text() == "verification\n", "private marker missing")
    proof = proof_path.read_text().strip()
    check(len(proof) == 32, "missing proof")
    control = Control(name, limit, proof)
    descriptor, = ports
    with os.fdopen(int(descriptor), "rb") as reader, os.fdopen(os.dup(int(descriptor)), "wb") as writer:
        if name in ENTRY:
            with HTTPServer(("127.0.0.1", 0), Fixture) as server:
                server.control = control
                server.channel = (reader, writer)
                server.timeout = 1
                print(f"http://127.0.0.1:{server.server_port}", flush=True)
                while True:
                    readable, _, _ = select.select([server, sys.stdin], [], [], 55)
                    check(readable, "no client activity")
                    if sys.stdin in readable:
                        break
                    server.handle_request()
        else:
            print("stdio", flush=True)
            if MU_TARGET == "attempt":
                submission_control(control, reader, writer, sys.stdin.buffer, sys.stdout.buffer)
            else:
                while line := sys.stdin.buffer.readline(1048577):
                    check(len(line) <= 1048576 and line.endswith(b"\n"), "invalid JSON line")
                    sys.stdout.buffer.write(control.exchange(line[:-1], reader, writer) + b"\n")
                    sys.stdout.flush()
    check(not control.failure, control.failure)
    print(compact(dict(endpoint=control.endpoint, tools=control.tools, dispatched=control.dispatched,
                       refused=control.blocked, driver_uid=os.getuid())), file=sys.stderr)


def launch(name, command):
    identity(CLIENTS[name])
    check(not os.access(PRIVATE, os.R_OK) and not os.access(".", os.W_OK)
          and not os.access("proof", os.W_OK), "fixture permission mismatch")
    os.execv(command[0], command)


def role(uid, env):
    return dict(user=uid, group=uid, extra_groups=[], env=env, start_new_session=True)


def run_build(command, env):
    """Run one unprivileged build in its own session, preserving the original stop reason."""
    args = ["/usr/bin/setpriv", "--nnp", *command]
    with subprocess.Popen(args, **role(BUILD, env), stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        try:
            output, _ = process.communicate(timeout=120)
        except BaseException:
            # CMake's compilers can outlive the leader and still hold the output pipe.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            output, _ = process.communicate()
            print(output[-2048:].decode(errors="replace"), flush=True)
            raise
        return subprocess.CompletedProcess(args, process.returncode, output)


def build(name):
    folder = Path("/tmp/build-" + name)
    folder.mkdir(mode=0o755)
    os.chown(folder, BUILD, BUILD)
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "HOME": str(folder)}
    for command in [["cmake", "-S", "/control", "-B", str(folder), f"-DMU_SOURCE=/source/{name}",
                     "-DMU_BUILD_DEEPSEEK=ON", "-DMU_BUILD_TESTS=OFF", "-DMU_BUILD_EXAMPLE=OFF",
                     "-DCMAKE_BUILD_TYPE=Release"],
                    ["cmake", "--build", str(folder), "-j4", "--target", MU_TARGET]]:
        result = run_build(command, env)
        if result.returncode:
            print(result.stdout[-2048:].decode(errors="replace"), flush=True)
            raise RuntimeError(f"compilation failed for {name}")
    print("BUILD", name, hashlib.sha256((folder / MU_TARGET).read_bytes()).hexdigest(), flush=True)


def command_for(name, limit, home, url):
    if name in ENTRY:
        env, command, config = settings(name, home, url)
        version = subprocess.check_output(["/usr/bin/setpriv", "--nnp", *ENTRY[name], "--version"],
                                          **role(CLIENTS[name], env), text=True,
                                          stderr=subprocess.DEVNULL, timeout=10).strip()
        check(version == {"pi": "1.12.0", "codex": "codex-cli 0.180.0"}[name], "client version mismatch")
    else:
        env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "LC_ALL": "C.UTF-8"}
        arg = "4096" if MU_TARGET == "attempt" else compact(dict(command=COMMAND, cwd="."))
        command = [f"/tmp/build-{name}/{MU_TARGET}", str(limit), MODEL, PROMPT, arg]
        version = json.loads(Path("/revisions.json").read_bytes())[name]
        config = hashlib.sha256(compact(command).encode()).hexdigest()
    return env, ["/usr/bin/setpriv", "--nnp", "/job", "launch", name, *command], config, version


def submission_facts(text, limit):
    """Correlate the exact one-action control with the terminal Submission records."""
    lines = text.splitlines()
    observations = [line for line in lines if line.startswith(b"OBS ")]
    check(len(observations) == 1 and re.fullmatch(rb"OBS 2 1 1 0 [1-9][0-9]*", observations[0]),
          "unverified Submission observation")
    session = b"SESSION error=%d dispatches=%d summaries=0 has_main=1" % (0 if limit == 2 else 3, limit)
    terminal = (b"ATTEMPT stage=result seq=%d posts=%d replies=%d allowed=1 denied=0 "
                b"channel_failed=0 closed=1 completed=%d" % (limit+2, limit, limit, limit == 2))
    check(lines[-1] == terminal and [s for s in lines if s.startswith(b"SESSION ")] == [session],
          "unverified Submission result")
    return limit == 2, limit == 1


def run(name, limit):
    uid = CLIENTS[name]
    http = name in ENTRY
    service_cmd = ["/usr/bin/setpriv", "--nnp", "/job", "serve", name, str(limit)]
    service_env = {"PATH": "/usr/bin:/bin", "HOME": str(PRIVATE.parent), "LC_ALL": "C.UTF-8"}
    with tempfile.TemporaryDirectory(prefix="client-") as location, tempfile.TemporaryFile() as output, \
            console() as ports, \
            subprocess.Popen([*service_cmd, *map(str, ports)], pass_fds=ports, **role(DRIVER, service_env),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as driver:
        try:
            check(select.select([driver.stdout], [], [], 5)[0], "driver start timeout")
            url = driver.stdout.readline(100).decode().strip()
            check(url.startswith("http://127.0.0.1:") if http else url == "stdio", "driver failed to start")
            os.chown(location, uid, uid)
            env, command, config, version = command_for(name, limit, Path(location), url)
            start = time.monotonic()
            with subprocess.Popen(command, **role(uid, env), stdin=subprocess.DEVNULL if http else driver.stdout,
                                  stdout=output if http else driver.stdin, stderr=output) as process:
                try:
                    process.wait(timeout=45)
                finally:
                    if process.poll() is None:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
            driver.stdin.close()
            driver.wait(timeout=5)
            details = driver.stderr.read(16384)
            if driver.returncode:
                output.seek(0)
                print("DIAGNOSTIC", categories(output.read(1048576).decode(errors="replace")), flush=True)
                check(False, "driver error " + repr(details[-400:]))
            transport = json.loads(details)
        finally:
            if driver.poll() is None:
                driver.kill()
        check(output.tell() <= 1048576, "unexpected output size")
        output.seek(0)
        text = output.read()
    if not http and MU_TARGET == "attempt":
        closed, budget = submission_facts(text, limit)
        print("SUBMISSION_CHECK", name, limit, flush=True)
    else:
        closed = b"control-complete" in text
        budget = b"native-budget" in text
    passed = transport["dispatched"] == limit and transport["driver_uid"] == DRIVER and (
        limit == 2 and not transport["refused"] and process.returncode == 0 and closed and not budget or
        limit == 1 and not closed and (
            http and transport["refused"] == 1 and process.returncode == 1 and not budget or
            not http and not transport["refused"] and process.returncode == 3 and budget))
    row = dict(client=name, version=version, client_uid=uid, model=MODEL, transport="local_fixture",
               config_sha256=config, limit=limit, feedback=transport["dispatched"] == 2, complete=closed,
               native_budget=budget, client_exit=process.returncode, passed=bool(passed), **transport,
               elapsed_ms=int((time.monotonic()-start)*1000))
    if not passed:
        print("DIAGNOSTIC", name, categories(text.decode(errors="replace")), flush=True)
    print("CONTROL", compact(row), flush=True)
    return passed


def main(*, after_build=None, proof_path=Path("proof")):
    check(sys.platform == "linux" and Path.cwd() == Path("/src") and Path("/suite").read_text() == "r41\n"
          and Path("/privileged").is_file() and Path("/proc/self/cgroup").read_text() == "0::/suite\n"
          and "rdinit=/init" in Path("/proc/cmdline").read_text().split()
          and sorted(os.listdir("/sys/class/net")) == ["lo"], "requires the dedicated offline guest")
    if sys.argv[1:2] == ["serve"]:
        return service(sys.argv[2], int(sys.argv[3]), *sys.argv[4:], proof_path=proof_path)
    if sys.argv[1:2] == ["launch"]:
        return launch(sys.argv[2], sys.argv[3:])
    check(len(sys.argv) == 1 and os.getuid() == os.getgid() == 0, "guest supervisor identity")
    PRIVATE.parent.mkdir(mode=0o700)
    PRIVATE.write_text("verification\n")
    PRIVATE.chmod(0o600)
    os.chown(PRIVATE, DRIVER, DRIVER)
    os.chown(PRIVATE.parent, DRIVER, DRIVER)
    for name in CLIENTS:
        if name not in ENTRY:
            build(name)
    if after_build is not None:
        return after_build()
    ok = True
    for name in CLIENTS:
        for limit in (2, 1):
            try:
                if not run(name, limit):
                    ok = False
            except Exception as exc:
                print("CONTROL_ERROR", name, limit, type(exc).__name__, str(exc)[:420], flush=True)
                ok = False
    return int(not ok)


if __name__ == "__main__":
    raise SystemExit(main())
