"""Optional exact-read controls. Compare retention rules, without inference or similarity ranking."""
import argparse
from collections import Counter
from importlib.metadata import version
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from history import cases, balanced_cases
from paired import compact, decode


def langgraph():
    from langgraph.store.memory import InMemoryStore
    store = InMemoryStore()

    def save_read(uid, entries):
        namespace = ("regression", uid)
        for key, row in entries:
            store.put(namespace, key, row)
        return [item.value for item in store.search(namespace, limit=len(entries)+1)]

    return save_read, lambda: None


def mem0():
    from mem0 import Memory
    from qdrant_client import QdrantClient
    client = QdrantClient(location=":memory:")
    # No remote inference. Disable extraction and replace the dense embedder.
    offline = dict(api_key="unused", openai_base_url="http://127.0.0.1:1/v1")
    memory = Memory.from_config({
        "history_db_path": ":memory:",
        "llm": {"provider": "openai", "config": dict(offline)},
        "embedder": {"provider": "openai", "config": dict(offline, embedding_dims=384)},
        "vector_store": {"provider": "qdrant", "config": {
            "collection_name": "test", "embedding_model_dims": 384, "client": client}}})

    class Unranked:
        # A dense column is mandatory even for exact reads by UUID.
        def embed(self, text, memory_action=None):
            return [1.0] + [0.0]*383

    memory.embedding_model = Unranked()

    def save_read(uid, entries):
        ids = {}
        for key, row in entries:
            if key in ids:
                memory.update(ids[key], text=compact(row))
            else:
                result, = memory.add(compact(row), user_id=uid, infer=False)["results"]
                ids[key] = result["id"]
        # Only UUIDs are stored client-side. Read the data back from the real store.
        return [json.loads(memory.get(uid)["memory"]) for uid in ids.values()]

    return save_read, client.close


def write_key(record, policy):
    fact = json.loads(record["output"])
    slot = [fact["key"], fact["kind"]]
    if policy == "append" or fact["kind"] == "event":
        slot.append(record["record"])
    elif policy == "version" and fact["kind"] == "result":
        slot.append(fact["version"])
    return compact(slot)


def compare(args, save_read):
    rows = [json.loads(s) for s in (args.source/"volatile-keep.jsonl").read_text(encoding="utf-8").splitlines()]
    fixtures = list(balanced_cases() if args.balanced else cases())
    if len(rows) != len(fixtures):
        raise ValueError("Incomplete or wrong experiment")
    with args.output.open("x", encoding="utf-8") as stream:
        for policy in ("append", "latest", "version"):
            counts = Counter()
            for index, (row, case) in enumerate(zip(rows, fixtures)):
                observed = [r for r in row["view"]["records"] if r["kind"] == "observation"]
                if ([json.loads(r["output"]) for r in observed] != [f for g in case["groups"] for f in g]
                        or any(r["status"] != "ok" for r in observed)):
                    raise ValueError("Changed input observations")
                # Do not pass the task, query key, intent or expected answer to the writer.
                entries = [(write_key(r, policy), r) for r in observed]
                saved = save_read(f"{policy}-{index}", entries)
                ordered = sorted(saved, key=lambda r: r["record"])
                if ordered != sorted(dict(entries).values(), key=lambda r: r["record"]):
                    raise ValueError("Store did not retain the expected entries")
                prediction = decode(dict(derived_summary="", records=ordered), case["target"], case["intent"])
                correct = prediction == case["expected"]
                counts.update(tasks=1, correct=correct, now=correct and case["intent"] == "now",
                              past=correct and case["intent"] == "past", writes=len(entries), read=len(ordered))
                trial = dict(engine=args.engine, policy=policy, index=index, read=[r["record"] for r in ordered],
                             prediction=prediction, correct=correct)
                print(compact(trial), file=stream)
            print(policy, compact(dict(counts)), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("engine", choices=["langgraph", "mem0"])
    cli.add_argument("source", type=Path, help="history.py output folder")
    cli.add_argument("output", type=Path)
    cli.add_argument("--balanced", action="store_true")
    args = cli.parse_args()
    package = {"langgraph": "langgraph-checkpoint", "mem0": "mem0ai"}[args.engine]
    print(package, version(package))
    with TemporaryDirectory() as home:
        os.environ.update(MEM0_DIR=home, MEM0_TELEMETRY="false", HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
        write_read, close = {"langgraph": langgraph, "mem0": mem0}[args.engine]()
        try:
            compare(args, write_read)
        finally:
            close()
