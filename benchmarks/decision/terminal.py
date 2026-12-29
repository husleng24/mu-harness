"""Local decision_peer transport with the CLI's real per-action approval terminal."""
import errno
import fcntl
import json
import os
import pty
import re
import select
import subprocess
import sys
import termios

from agent import reply, unique

PROMPT = b"\nType yes to authorize this action only; anything else denies: "
REVIEW = re.compile(rb"\nProposed (write_file|apply_edits|bash|read_job) [^\n]*\n"
                    rb"request=(\d+) model=(\d+) action=(\d+)\n(\{.*\})$", re.S)
DELIVERY = re.compile(rb'\nReview local delivery \(new file only\)\n'
                      rb'(candidate_check=PASS   Create [^\n]+\nLocal reference [^\n]+\n"[^\n]*"\n)\Z')
# Only the test driver can select these controls. Model text is always JSON encoded.
FAULTS = {key: "!fault " + key for key in
          ("unsent", "timeout", "incomplete", "incomplete_500", "cancelled", "401", "403", "500", "malformed")}


def foreground():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def approval(message):
    """Match only an entire review ending at a real, unescaped prompt boundary."""
    match = DELIVERY.search(message)
    if match:
        return dict(name="delivery", preview=match.group(1).decode("ascii"))
    match = REVIEW.search(message)
    if not match:
        raise ValueError("Unrecognized approval")
    name, request, model, action, payload = match.groups()
    args = json.loads(payload, object_pairs_hook=unique)
    return dict(name=name.decode(), request=int(request), model=int(model), action=int(action), args=args)


def chat_packet(response):
    """Encode the same validated batch for the local Chat peer, without private reasoning."""
    content, calls = [], []
    for item in response["output"]:
        if item["type"] == "function_call":
            calls.append(dict(id=item["call_id"], type="function",
                              function=dict(name=item["name"], arguments=item["arguments"])))
        else:
            content.append(item["content"][0]["text"])
    message = dict(role="assistant", content="".join(content) if content else None)
    if calls:
        message["tool_calls"] = calls
    choice = dict(index=0, message=message, finish_reason="tool_calls" if calls else "stop")
    return json.dumps(dict(id=response["id"], choices=[choice]), ensure_ascii=False, separators=(",", ":"))


def interact(command, respond, authorize, capture=False, commentary=False, chat=False, pass_fds=()):
    """Share the terminal between local model input and real per-action approvals."""
    master, slave = pty.openpty()
    flags = termios.tcgetattr(slave)
    flags[3] &= ~termios.ECHO
    flags[1] &= ~termios.OPOST
    termios.tcsetattr(slave, termios.TCSANOW, flags)
    # Darwin's canonical queue accepts 1024 bytes including a delimiter.
    # VEOF after a nonempty chunk releases it to fgets without inserting
    # a newline. The peer still receives one complete model response line.
    darwin = sys.platform == 'darwin'
    chunk = os.fpathconf(slave, 'PC_MAX_CANON') - 1
    eof = flags[6][termios.VEOF]
    try:
        child = subprocess.Popen(command, stdin=slave, stderr=slave, stdout=subprocess.PIPE,
                                 preexec_fn=foreground, pass_fds=pass_fds)
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)
    trace, reviews, answer = [], [], []
    diagnostics, buffer = bytearray(), bytearray()
    start, error, final = 0, None, False
    watched = [master, child.stdout.fileno()]
    try:
        while watched:
            ready = select.select(watched, [], [], 15)[0]
            if not ready:
                raise TimeoutError("No peer output")
            for fd in ready:
                try:
                    data = os.read(fd, 65536)
                except OSError as exc:
                    if exc.errno != errno.EIO or fd != master:
                        raise
                    data = b""
                if not data:
                    watched.remove(fd)
                    continue
                if fd == master:
                    diagnostics.extend(data)
                    if diagnostics.endswith(PROMPT):
                        review = approval(diagnostics[start:-len(PROMPT)])
                        review["turn"] = len(trace)
                        review["allowed"] = authorize(review)
                        reviews.append(review)
                        os.write(master, b"yes\n" if review["allowed"] else b"no\n")
                        start = len(diagnostics)
                    continue
                buffer.extend(data)
                while b"\n" in buffer:
                    line, _, buffer = buffer.partition(b"\n")
                    if final or not line.startswith(b"request "):
                        answer.append(line.decode())
                        continue
                    body = json.loads(line[8:])
                    step, error = respond(body, len(trace))
                    if capture:
                        step["request"] = body
                    native = chat and "completion" in step
                    trace.append(step)
                    if not error:
                        try:
                            if chat and not native and "text" not in step and "transport" in step:
                                line = FAULTS[step["transport"]]
                            elif native:
                                # Keep native IDs and private fields in the adapter, never in the trace.
                                completion = step.pop("completion")
                                choice, = completion["choices"]
                                final = choice["finish_reason"] != "tool_calls"
                                line = json.dumps(completion, separators=(",", ":"), allow_nan=False)
                            else:
                                event = reply(step["text"], len(trace), commentary=commentary)
                                final = event["response"]["output"][-1]["type"] == "message"
                                line = chat_packet(event["response"]) if chat else "data: "+json.dumps(event, separators=(",", ":"))
                            payload = (line+"\n").encode()
                            if len(payload) > (1048576 - 2 if native else 4096):
                                error = "terminal_limit"
                        except ValueError:
                            error = "invalid_response"
                    # Leave room for the peer's fgets terminator and spare byte.
                    # End the stream on errors instead of truncating a call.
                    packet = b"\x04" if error else payload
                    if (darwin or native) and not error and len(packet) > chunk + 1:
                        packet = eof.join(packet[i:i+chunk] for i in range(0, len(packet), chunk))
                    if os.write(master, packet) != len(packet):
                        raise OSError("Short terminal write")
        code = child.wait(timeout=5)
        return dict(trace=trace, reviews=reviews, exit=code, error=error,
                    answer="\n".join(answer+[buffer.decode()]).strip(), diagnostic=diagnostics.decode())
    finally:
        os.close(master)
        child.stdout.close()
        if child.poll() is None:
            child.kill()
            child.wait()
