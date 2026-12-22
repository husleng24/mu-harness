"""Offline, autonomous μ participant for disposable Harbor Docker tasks."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import time

from agent import CALL, load_reader, tool_calls
from reader import WEIGHTS
from mu_agent import MuFixture, docker_exec, read_delivery

MODEL = "Qwen3-14B-Q4_K_M"
WEIGHTS["500a8806e85ee9c83f3ae08420295592451379b4f8cf2d0f41c15dffeb6b81f0"] = MODEL
# Leave room on the 16 GiB runner for the isolated agent container.
CONTEXT = 16384
GENERATION = 1024


def decode_turn(text):
    """Keep visible progress only for the Qwen template's full newline-delimited suffix."""
    prefix, separator, _ = text.partition("\n<tool_call>\n")
    if separator and prefix.strip() and "<" not in prefix and "```" not in prefix:
        body = text[len(prefix) + 1:].rstrip()
        # Require all frames to be contiguous. Never skip intervening text.
        if body == "\n".join(f"<tool_call>\n{p}\n</tool_call>" for p in CALL.findall(body)):
            return prefix, tool_calls(body)
    calls = tool_calls(text)
    return None if calls else text, calls


def rejection(text):
    """Classify a rejected generation without keeping or executing any fragment."""
    if not CALL.search(text):
        return "tags"
    if CALL.sub("", text).strip():
        prefix, _, _ = text.partition("<tool_call>")
        if prefix.strip() and "</tool_call>" not in prefix and text.rstrip().endswith("</tool_call>"):
            return "text_before_calls"
        return "mixed_or_incomplete"
    return "payload"


def feedback(messages, turn, previous=None):
    """Record bounded tool outcomes without disclosing arguments or file contents."""
    calls = turn["calls"]
    if messages[-1]["role"] == "user":
        results = json.loads(messages[-1]["content"])["records"][-len(calls):]
        if not all(r["kind"] == "observation" for r in results):
            raise ValueError("missing projected observation")
    else:
        tail = messages[-len(calls):]
        if not all(m["role"] == "tool" for m in tail):
            raise ValueError("missing native observation")
        results = [json.loads(m["content"]) for m in tail]
    if len(results) != len(calls) or any(r["status"] not in ("ok", "error", "denied") for r in results):
        raise ValueError("invalid tool status batch")
    turn["statuses"] = [r["status"] for r in results]
    if calls in (["search_text"], ["find_paths"]):
        turn["scan"] = scan_result(results[0])
    elif calls in (["edit_file"], ["write_file"]) and results[0]["status"] == "error":
        turn["mutation"] = mutation_failure(results[0]["output"])
    elif calls == ["read_file"] and results[0]["status"] == "ok":
        output = json.loads(results[0]["output"])
        turn["read"] = dict(bytes=output["bytes"], more=output["more"])
        if previous is not None:
            turn["read"]["continued"] = previous == (output["path"], output["offset"])
        if output["more"]:
            return output["path"], output["offset"] + output["bytes"]


def mutation_failure(output):
    """Keep only known failure codes. A failed call may already have changed the file."""
    known = ("no_match", "multiple_matches", "already_exists", "target_changed", "parent_directory",
             "target_type_or_permissions", "binary_or_invalid_utf8", "file_capacity", "replace", "directory_sync")
    # Validation diagnostics are plain text. Only the file tool returns an object.
    result = json.loads(output) if output.startswith("{") else {}
    error, applied = result.get("error"), result.get("applied")
    return dict(error=error if error in known else "other", applied=applied if isinstance(applied, bool) else None)


def scan_result(data):
    """Keep counts and the first reported gap, never paths, snippets or queries."""
    if data["status"] != "ok":
        return None
    output = json.loads(data["output"])
    result = dict(matches=len(output["matches"]), scanned=output["scanned"], skipped=output["skipped"],
                  node_modules_pruned=output["node_modules_pruned"], complete=output["complete"],
                  reason=(output["first_gap"] or {}).get("reason"))
    if "files_searched" in output:
        count = output["files_searched"]
        if type(count) is not int or not 0 <= count <= output["scanned"]:
            raise ValueError("invalid file count")
        result["files_searched"] = count
    return result


def evidence_reference(messages, args):
    """Compare with the advertised local snapshot, independently of Host validation."""
    revision, record = args.get("source_revision"), args.get("record")
    if type(revision) is not int or type(record) is not int:
        return "non_integer"
    # This worker advertises evidence only after a projection. Local facts
    # have no versions, so only events and latest file states list records.
    latest = next(m for m in reversed(messages) if m["role"] == "user")
    view = json.loads(json.loads(latest["content"])["derived_summary"])
    if revision != view["source_revision"]:
        return "other_revision"
    listed = any(r["record"] == record for group in ("events", "states") for r in view[group])
    return "listed" if listed else "unlisted"


def predict(reader, packet, turn, seen=None):
    """Translate native tool turns to the local template without changing tool results."""
    model, name, template = reader
    if (packet["model"] != name or packet["stream"] or "reasoning_effort" in packet or
            packet["max_tokens"] < GENERATION):
        raise ValueError("unexpected local model request")
    for message in packet["messages"]:
        # Native Chat uses null for a tool-only answer. The Qwen template
        # tests for tags in the text even when tool_calls is nonempty.
        if message.get("tool_calls") and message.get("content") is None:
            message["content"] = ""
        for call in message.get("tool_calls", []):
            fn = call["function"]
            fn["arguments"] = json.loads(fn["arguments"])
    prompt = template.render(messages=packet["messages"], tools=packet.get("tools", []),
                             add_generation_prompt=True, enable_thinking=False)
    ids = model.tokenize(prompt.encode(), add_bos=False, special=True)
    row = dict(input=len(ids), output=0, prompt=hashlib.sha256(prompt.encode()).hexdigest())
    if len(ids) + GENERATION > CONTEXT:
        return None, dict(row, stop="context_limit")
    result = model(ids, temperature=0, max_tokens=GENERATION, repeat_penalty=1.0)
    choice = result["choices"][0]
    row["output"] = result["usage"]["completion_tokens"]
    if choice["finish_reason"] != "stop":
        # Delimiter counts describe an unfinished generation, never intent
        # or a valid action. Do not parse, retain or forward a partial batch.
        raw = choice["text"]
        marks = dict(opened=raw.count("<tool_call>"), closed=raw.count("</tool_call>"), fenced="```" in raw)
        return None, dict(row, stop="generation_limit", delimiters=marks)
    try:
        content, calls = decode_turn(choice["text"])
    except json.JSONDecodeError:
        return None, dict(row, stop="invalid_response", issue="json_syntax")
    except (ValueError, RecursionError):
        return None, dict(row, stop="invalid_response", issue=rejection(choice["text"]))
    if seen is not None:
        # Count proposals only. Rechecking a changed file can be intentional.
        previous = len(seen)
        seen.update(hashlib.sha256(json.dumps(c, sort_keys=True).encode()).digest() for c in calls)
        row["repeated"] = len(calls) - (len(seen) - previous)
    message = dict(role="assistant", content=content)
    if calls:
        if content:
            row["progress"] = True
        message["tool_calls"] = [
            dict(type="function", id=f"c{turn}_{i}",
                 function=dict(name=c["name"], arguments=json.dumps(c["arguments"])))
            for i, c in enumerate(calls)]
    declared = {tool["function"]["name"] for tool in packet.get("tools", [])}
    row["calls"] = [c["name"] if c["name"] in declared else "unknown" for c in calls]
    if row["calls"] == ["search_text"]:
        pattern = calls[0]["arguments"].get("file_pattern")
        if isinstance(pattern, str):
            row["filtered"] = pattern != "*"
    elif row["calls"] == ["read_evidence"]:
        row["reference"] = evidence_reference(packet["messages"], calls[0]["arguments"])
    response = dict(index=0, message=message, finish_reason="tool_calls" if calls else "stop")
    return dict(id=f"r{turn}", choices=[response]), row


class MuLocal(MuFixture):
    """Use the fixture's static worker installation only. The model chooses every action."""

    guidance = ""
    profile = "--long"

    @staticmethod
    def name():
        return "mu-local"

    def version(self):
        return "1"

    async def setup(self, environment):
        await super().setup(environment)
        self.reader = await asyncio.to_thread(load_reader, Path(os.environ["MU_LOCAL_GGUF"]), CONTEXT)
        if self.reader[1] != MODEL:
            raise ValueError(f"expected {MODEL}")

    async def run(self, instruction, environment, context):
        if environment.network_policy.network_mode.value != "no-network":
            raise ValueError("use a task with agent networking disabled")
        command = await docker_exec(environment)
        process = await asyncio.create_subprocess_exec(
            *command, "/tmp/mu-worker", "--isolated-harbor", MODEL, self.profile, instruction,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=262145)
        turns = []
        seen = set()
        previous = None
        metadata = dict(model=MODEL, turns=turns, stop="interrupted")
        try:
            while line := await process.stdout.readline():
                packet = json.loads(line)
                if "dispatches" in packet:
                    status = await process.wait()
                    if len(turns) != packet["dispatches"] or status not in (0, 1):
                        raise RuntimeError("worker accounting mismatch")
                    metadata.update(worker=packet, stop="complete" if status == 0 else "worker_error")
                    return
                if len(turns) >= 256:
                    raise RuntimeError("unexpected extra dispatch")
                if turns:
                    previous = feedback(packet["messages"], turns[-1], previous)
                else:
                    metadata["start_hash"] = hashlib.sha256(line).hexdigest()
                if self.guidance:
                    system = packet["messages"][0]
                    if system["role"] != "system":
                        raise ValueError("missing worker policy")
                    system["content"] += self.guidance
                start = time.monotonic()
                response, row = await asyncio.to_thread(predict, self.reader, packet, len(turns), seen)
                turns.append(dict(row, ms=round(1000 * (time.monotonic() - start))))
                self.logger.info("mu turn %d %s", len(turns), json.dumps(turns[-1]))
                if response is None:
                    metadata["stop"] = row["stop"]
                    return
                process.stdin.write(json.dumps(response).encode() + b"\n")
                await process.stdin.drain()
            raise RuntimeError("worker stopped without diagnostics")
        finally:
            context.n_input_tokens = sum(t["input"] for t in turns)
            context.n_output_tokens = sum(t["output"] for t in turns)
            process.stdin.close()
            if process.returncode is None:
                process.kill()
                await process.wait()
            metadata["delivery"] = await read_delivery(command)
            context.metadata = metadata


class MuInspect(MuLocal):
    """Single-variable prompt experiment. The original task and approval policy are unchanged."""

    guidance = (" This is an unattended coding task. Inspect the repository with a tool first. "
                "Implement the requested changes, verify them and complete the requested delivery steps. "
                "The Host handles approval. End with the observed result or a concrete blocker.")

    @staticmethod
    def name():
        return "mu-inspect"


class MuCheckpoint(MuInspect):
    """Only the memory policy differs from MuInspect."""

    profile = "--checkpoint"

    @staticmethod
    def name():
        return "mu-checkpoint"


class MuExecute(MuCheckpoint):
    """Clarify what ends an unattended task without overriding a stop or approval."""

    guidance = (" This is an unattended coding task. Inspect the repository with a tool first. "
                "The Host handles approval. A text-only reply ends the run. "
                "Use tool calls to apply changes, run checks and complete the requested delivery. "
                "When you have located the relevant code, make a focused edit and test it. "
                "Finish with the observed outcome or a concrete blocker.")

    @staticmethod
    def name():
        return "mu-execute"


class MuBudget(MuExecute):
    """Only disclose the actual per-response limit of the offline decoder."""

    guidance = MuExecute.guidance + f" Each response is limited to {GENERATION} tokens."

    @staticmethod
    def name():
        return "mu-budget"


class MuDeliver(MuExecute):
    """Clarify a requested delivery. The harness never stages or commits changes."""

    guidance = MuExecute.guidance + (
        " If the task requests a Git branch and commit, use run_process to create the branch before editing. "
        "After testing, stage only your changes, commit them and check the result. Do not push.")

    @staticmethod
    def name():
        return "mu-deliver"
