"""Linux decision_peer transport with the CLI's real per-action approval terminal."""
import errno
import fcntl
import json
import os
import pty
import re
import select
import subprocess
import termios

from agent import reply, unique

PROMPT = b"\nType yes to authorize this action only; anything else denies: "
REVIEW = re.compile(rb"\nProposed (write_file|apply_edits|bash|read_job) [^\n]*\n"
                    rb"request=(\d+) model=(\d+) action=(\d+)\n(\{.*\})$", re.S)


def foreground():
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def approval(message):
    """Match only an entire review ending at a real, unescaped prompt boundary."""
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


def interact(command, respond, authorize, capture=False, commentary=False, chat=False, raw_chat=False):
    """Share the terminal between model transport and real per-action approvals.

    raw_chat accepts complete Chat response bytes in step['wire']; it never
    stores those bytes in trace. A separate response pipe avoids the terminal's
    4096-byte line ceiling while preserving canonical per-action approval.
    """
    if raw_chat and (not chat or capture or commentary):
        raise ValueError("Raw Chat requires uncaptured native transport")
    master, slave = pty.openpty()
    flags = termios.tcgetattr(slave)
    flags[3] &= ~termios.ECHO
    flags[1] &= ~termios.OPOST
    termios.tcsetattr(slave, termios.TCSANOW, flags)
    response_read, response_write = os.pipe() if raw_chat else (None, None)
    environment = dict(os.environ, MU_PEER_RESPONSE_FD=str(response_read)) if raw_chat else None
    try:
        child = subprocess.Popen(command, stdin=slave, stderr=slave, stdout=subprocess.PIPE,
                                 preexec_fn=foreground, env=environment,
                                 pass_fds=(response_read,) if raw_chat else ())
    except BaseException:
        os.close(master)
        if response_write is not None:
            os.close(response_write)
        raise
    finally:
        os.close(slave)
        if response_read is not None:
            os.close(response_read)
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
                    wire = step.pop("wire", None) if raw_chat else None
                    trace.append(step)
                    if raw_chat and not error:
                        packet = json.loads(wire, object_pairs_hook=unique)
                        final = packet["choices"][0]["finish_reason"] != "tool_calls"
                        payload = json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode()+b"\n"
                        if len(payload) >= 1048576:
                            error = "response_capacity"
                    elif not error:
                        try:
                            event = reply(step["text"], len(trace), commentary=commentary)
                            final = event["response"]["output"][-1]["type"] == "message"
                            line = chat_packet(event["response"]) if chat else "data: "+json.dumps(event, separators=(",", ":"))
                            payload = (line+"\n").encode()
                            if len(payload) > 4096:
                                error = "terminal_limit"
                        except ValueError:
                            error = "invalid_response"
                    # Canonical input has a 4096-byte line limit. End the stream
                    # explicitly on generation errors instead of truncating a call.
                    if error and raw_chat:
                        os.close(response_write)
                        response_write = None
                        continue
                    packet = b"\x04" if error else payload
                    sent = 0
                    while sent < len(packet):
                        n = os.write(response_write if raw_chat else master, packet[sent:])
                        if n <= 0:
                            raise OSError("Short terminal write")
                        sent += n
        code = child.wait(timeout=5)
        return dict(trace=trace, reviews=reviews, exit=code, error=error,
                    answer="\n".join(answer+[buffer.decode()]).strip(), diagnostic=diagnostics.decode())
    finally:
        os.close(master)
        if response_write is not None:
            os.close(response_write)
        child.stdout.close()
        if child.poll() is None:
            child.kill()
            child.wait()
