"""Offline, autonomous μ participant for disposable Harbor Docker tasks."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import time

from agent import load_reader, tool_calls
from mu_agent import MuFixture, docker_exec, read_delivery

MODEL = "Qwen3-4B-Q4_K_M"
CONTEXT = 32768
GENERATION = 1024


def scan_result(last):
    """Keep counts and the first reported gap, never paths, snippets or queries."""
    data = json.loads(last["content"])
    if last["role"] == "user":
        data = data["records"][-1]
    if data["status"] != "ok":
        return None
    output = json.loads(data["output"])
    return dict(matches=len(output["matches"]), scanned=output["scanned"], skipped=output["skipped"],
                complete=output["complete"], reason=(output["first_gap"] or {}).get("reason"))


def predict(reader, packet, turn):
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
        return None, dict(row, stop="generation_limit")
    try:
        calls = tool_calls(choice["text"])
    except ValueError:
        return None, dict(row, stop="invalid_response")
    message = dict(role="assistant", content=None if calls else choice["text"])
    if calls:
        message["tool_calls"] = [
            dict(type="function", id=f"c{turn}_{i}",
                 function=dict(name=c["name"], arguments=json.dumps(c["arguments"])))
            for i, c in enumerate(calls)]
    declared = {tool["function"]["name"] for tool in packet.get("tools", [])}
    row["calls"] = [c["name"] if c["name"] in declared else "unknown" for c in calls]
    response = dict(index=0, message=message, finish_reason="tool_calls" if calls else "stop")
    return dict(id=f"r{turn}", choices=[response]), row


class MuLocal(MuFixture):
    """Use the fixture's static worker installation only. The model chooses every action."""

    guidance = ""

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
            *command, "/tmp/mu-worker", "--isolated-harbor", MODEL, "--long", instruction,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=262145)
        turns = []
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
                if turns and turns[-1].get("calls") in (["search_text"], ["find_paths"]):
                    turns[-1]["scan"] = scan_result(packet["messages"][-1])
                if self.guidance:
                    system = packet["messages"][0]
                    if system["role"] != "system":
                        raise ValueError("missing worker policy")
                    system["content"] += self.guidance
                start = time.monotonic()
                response, row = await asyncio.to_thread(predict, self.reader, packet, len(turns))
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
