"""Optional offline agent probe. Only the local model proposes calls and final text."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re
import statistics
import subprocess
import tempfile

from paired import compact
from reader import WEIGHTS, local_model

MODES = ("keep", "window", "adaptive", "decision")
TASK = ("Start at start.txt. Read the three files in the chain, following NEXT until END. "
        "Read each file exactly once with read_file, offset 0, length 4096. You may look up "
        "past outputs without reopening the files. Reply with the first and last CODE, "
        "joined by / with no spaces or additional text. If unavailable, reply UNKNOWN.")
CALL = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.S)


def cases():
    for i, (target, noise) in enumerate(itertools.product((96, 512), repeat=2)):
        second, last = ("lake.txt", "red.txt", "grove.txt", "ice.txt")[i], f"finish{i+4}.txt"
        for j, first in enumerate(("AMBER", "IVORY")):
            end = ("FERN", "COAST", "BIRCH", "PEARL")[i]
            yield i*2+j, target, noise, {
                "start.txt": f"NEXT={second}\nCODE={first}\n".ljust(target, "."),
                second: f"NEXT={last}\nCODE=CLOUD\n".ljust(noise, "."),
                last: f"NEXT=END\nCODE={end}\n".ljust(96, "."),
            }, first+"/"+end


def render(template, body):
    messages = []
    for item in body["input"]:
        if item.get("type") == "function_call_output":
            messages.append(dict(role="tool", content=item["output"]))
        elif item.get("type") == "function_call":
            if messages[-1]["role"] != "assistant":
                messages.append(dict(role="assistant", content="", tool_calls=[]))
            call = dict(name=item["name"], arguments=json.loads(item["arguments"]))
            messages[-1]["tool_calls"].append(dict(type="function", function=call))
        elif item.get("type") == "message" and item.get("phase") == "commentary":
            messages.append(dict(role="assistant", content="".join(p["text"] for p in item["content"]),
                                 tool_calls=[]))
        else:
            role = item["role"]
            messages.append(dict(role="system" if role == "developer" else role, content=item["content"]))
    tools = [dict(type="function", function={k: t[k] for k in ("name", "description", "parameters")})
             for t in body.get("tools", [])]
    return template.render(messages=messages, tools=tools, add_generation_prompt=True, enable_thinking=False)


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate key in proposed call")
    return obj


def tool_calls(text):
    """Accept a complete batch or plain text. Never repair a malformed call."""
    if "<tool_call>" not in text and "</tool_call>" not in text:
        return []
    if CALL.sub("", text).strip():
        raise ValueError("Mixed or malformed calls")
    calls = [json.loads(payload, object_pairs_hook=unique) for payload in CALL.findall(text)]
    for c in calls:
        if (not isinstance(c, dict) or set(c) != {"name", "arguments"} or
                not isinstance(c["name"], str) or not isinstance(c["arguments"], dict)):
            raise ValueError("Invalid call schema")
    return calls


def reply(text, turn, commentary=False):
    """Translate a complete batch or final text. Optionally preserve Qwen's assistant prefix."""
    output = []
    start = text.find("<tool_call>")
    if commentary and start > 0 and text[start-1] == "\n" and text[:start].strip():
        # The Qwen template puts one newline between content and tool calls.
        # A trailing explanation, malformed batch or stray tag still fails.
        prefix = text[:start-1]
        if "</tool_call>" in prefix:
            raise ValueError("Unpaired tool tag")
        output.append(dict(type="message", id=f"m{turn}", role="assistant", phase="commentary",
                           status="completed", content=[dict(type="output_text", text=prefix)]))
        text = text[start:]
    calls = tool_calls(text)
    if calls:
        for i, c in enumerate(calls):
            output.append(dict(type="function_call", id=f"i{turn}_{i}", call_id=f"c{turn}_{i}",
                               name=c["name"], arguments=compact(c["arguments"]), status="completed"))
    else:
        output.append(dict(type="message", id=f"m{turn}", role="assistant", status="completed",
                           content=[dict(type="output_text", text=text)]))
    return dict(type="response.completed", response=dict(id=f"r{turn}", status="completed", output=output))


def responses_line(text, turn):
    return "data: "+compact(reply(text, turn))


def interact(command, respond, capture, encode=responses_line):
    """Run the same CLI transport for scripted and model-generated responses."""
    trace, final = [], []
    error = None
    # A long CLI trace can fill a stderr pipe before stdout reaches EOF.
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as log, subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=log, text=True, encoding="utf-8") as proc:
        try:
            for line in proc.stdout:
                if not line.startswith("request "):
                    final.append(line)
                    continue
                raw = line.removeprefix("request ").rstrip("\n")
                row, error = respond(json.loads(raw), len(trace))
                row["bytes"] = len(raw.encode())
                if capture:
                    row["request"] = raw
                trace.append(row)
                if error:
                    break
                try:
                    packet = encode(row["text"], len(trace))
                except ValueError:
                    error = "invalid_response"
                    break
                print(packet, file=proc.stdin, flush=True)
        finally:
            proc.stdin.close()
        rc = proc.wait(timeout=10)
        log.seek(0)
        diagnostics = log.read()
    return dict(trace=trace, error=error, answer="".join(final).strip(), exit=rc, diagnostic=diagnostics)


def replay(command, saved):
    """Re-submit saved model outputs and recapture the actual CLI input and exit state."""
    def respond(body, turn):
        step = saved["trace"][turn].copy()
        # A malformed reply must fail the same parser again. A local generation
        # limit, in contrast, stopped the original trial before that parser.
        error = saved["error"] if turn+1 == len(saved["trace"]) else None
        return step, None if error == "invalid_response" else error

    return interact(command, respond, True)


def local_response(model, template, body, fixed_read=None):
    """Generate one response or measure the prompt for a prescribed read."""
    prompt = render(template, body)
    ids = model.tokenize(prompt.encode(), add_bos=False, special=True)
    row = dict(prompt=hashlib.sha256(prompt.encode()).hexdigest(), input=len(ids))
    if fixed_read is not None:
        call = dict(name="read_file", arguments=fixed_read)
        row.update(fixed=True, text="<tool_call>"+compact(call)+"</tool_call>")
        return row, None
    if len(ids) + 192 > model.n_ctx():
        return row, "context_limit"
    result = model(ids, temperature=0, max_tokens=192, repeat_penalty=1.0)
    choice = result["choices"][0]
    row.update(text=choice["text"], output=result["usage"]["completion_tokens"])
    return row, None if choice["finish_reason"] == "stop" else "generation_limit"


def execute(peer, work, mode, model, template, task=TASK, capture=False, fixed_reads=(), present=None,
            requests=None, keep_groups=None):
    model.reset()

    def respond(body, turn):
        # A presentation probe may change the local reader's input only.
        # Capture the original CLI request and never modify the model's reply.
        return local_response(model, template, present(body) if present else body,
                              fixed_reads[turn] if turn < len(fixed_reads) else None)

    command = [peer, work, mode, task]
    if requests is not None:
        command.append(str(requests))
    if keep_groups is not None:
        if mode != "decision" or requests is None:
            raise ValueError("An explicit group count requires decision mode and a request budget")
        command.append(str(keep_groups))
    return interact(command, respond, capture)


def grade(result, files, expected):
    seen, lookups = [], 0
    for i, step in enumerate(result["trace"], 1):
        if "text" not in step:
            continue
        try:
            response = reply(step["text"], i)["response"]
        except ValueError:
            continue
        for item in response["output"]:
            if item.get("name") == "read_file":
                seen.append(json.loads(item["arguments"]))
            elif item.get("name") == "read_evidence":
                lookups += 1
    wanted = [dict(path=p, offset=0, length=4096) for p in files]
    log = result["diagnostic"]
    statuses = re.findall(r"^activity .*?observed .*?status=(\w+)", log, re.M)
    completed = result["exit"] == 0 and result["error"] is None
    exact = completed and result["answer"] == expected
    valid_actions = completed and seen == wanted and statuses == ["ok"]*(3+lookups)
    result.update(exact=exact, reads=len(seen), lookups=lookups,
                  success=exact and valid_actions,
                  input_tokens=sum(t["input"] for t in result["trace"]),
                  output_tokens=sum(t.get("output", 0) for t in result["trace"]))
    return valid_actions


def load_reader(path, context=8192, *, weights=WEIGHTS):
    from jinja2.sandbox import ImmutableSandboxedEnvironment
    model, name = local_model(path, context, weights=weights)
    template = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True).from_string(
        model.metadata["tokenizer.chat_template"])
    return model, name, template


def probe(args):
    model, name, template = load_reader(args.model)
    with args.output.open("x", encoding="utf-8") as stream:
        for idx, target, noise, files, expected in cases():
            if idx % args.parts != args.part:
                continue
            for mode in args.modes[::(-1 if idx % 2 else 1)]:
                with tempfile.TemporaryDirectory() as folder:
                    for path, content in files.items():
                        (Path(folder)/path).write_text(content, encoding="utf-8")
                    result = execute(args.peer, folder, mode, model, template)
                grade(result, files, expected)
                row = dict(model=name, id=idx, mode=mode, target=target, noise=noise, expected=expected, **result)
                print(compact(row), file=stream, flush=True)
                print(idx, mode, result["success"], result["error"], len(result["trace"]), flush=True)


def score(args):
    rows = [json.loads(line) for path in args.predictions for line in path.read_text().splitlines()]
    total = len(list(cases()))
    if (len({r["model"] for r in rows}) != 1 or len(rows) != total*len(args.modes) or
            {(r["mode"], r["id"]) for r in rows} != set(itertools.product(args.modes, range(total)))):
        raise ValueError("Incomplete or mixed experiment")
    report = {}
    for mode in args.modes:
        tests = sorted((r for r in rows if r["mode"] == mode), key=lambda r: r["id"])
        valid = embedded = 0
        for r, (idx, target, noise, files, expected) in zip(tests, cases()):
            if (r["id"], r["target"], r["noise"], r["expected"]) != (idx, target, noise, expected):
                raise ValueError("Changed test")
            # Substrings are diagnostic only. Strict scores require exact text.
            completed = grade(r, files, expected)
            valid += completed
            embedded += completed and expected in r["answer"]
        report[mode] = dict(tasks=total, success=sum(r["success"] for r in tests),
            pairs=sum(a["success"] and b["success"] for a, b in zip(tests[::2], tests[1::2])),
            exact=sum(r["exact"] for r in tests), lookups=sum(r["lookups"] for r in tests),
            calls=sum(len(r["trace"]) for r in tests), inputs=statistics.mean(r["input_tokens"] for r in tests),
            outputs=statistics.mean(r["output_tokens"] for r in tests))
        report[mode]["diagnostics"] = dict(valid_actions=valid, embedded_and_valid=embedded,
            budget=sum("memory_error=budget" in r["diagnostic"] for r in tests))
        print(mode, compact(report[mode]))
    args.output.write_text(compact(dict(model=rows[0]["model"], stats=report))+"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--peer", type=Path)
    cli.add_argument("--modes", choices=MODES+("default",), nargs="+", default=MODES)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", type=Path)
    group.add_argument("--predictions", type=Path, nargs="+")
    cli.add_argument("--part", type=int, default=0)
    cli.add_argument("--parts", type=int, default=1)
    args = cli.parse_args()
    if len(set(args.modes)) != len(args.modes):
        cli.error("Duplicate mode")
    if not 0 <= args.part < args.parts <= 8 or (args.model and not args.peer):
        cli.error("Invalid shard or missing peer")
    probe(args) if args.model else score(args)
