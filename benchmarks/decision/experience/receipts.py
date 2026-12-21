"""Replay measured text continuations with the C adapter, without a model or a prompt rewrite."""
import argparse
import os
from pathlib import Path

from agent import reply
from .audit import independent_score, lines
from .cases import case
from .flash import MODEL, packet, verify
from .role import BOUNDARY, exchange, present, recorded_calls, verify_continuations
from .trial import digest, require, run, with_examples


def check(directory, task, record, work, stores, flash):
    history = record["steps"]

    def inspect(body, turn):
        step = history[turn]
        require(digest(body) == step["frame"], (task.key, record["arm"], turn, "different CLI request"))
        if turn >= BOUNDARY:
            base = dict(body, input=body["input"][:-1])
            require(present(base, exchange(base), "text") == body, "incorrect copy of retained results")
            if flash:
                require(digest(packet(body, task).decode()) == step["prompt"], "different provider request")
        return body, None

    def answer(body, turn):
        step = history[turn]
        calls = step["calls"]
        event = recorded_calls(calls, turn) if calls else reply(record["answer"], turn+1)
        meta = {k: step[k] for k in ("input", "output", "prompt") if k in step}
        return dict(native_event=event, **meta), None

    source = dict(reader=answer) if flash else dict(replay=record)
    row = run(directory, work, stores, task, record["arm"], record["seed"], **source,
              use_default=True, repeat_batch=True, intervention=inspect)
    for step in row["steps"]:
        step.pop("native_event", None)
    require(all(value == record[k] for k, value in row.items()), "different actions, results or outcome")
    independent_score(task, row)
    return len(history)-BOUNDARY


def replay(directory, rows, flash):
    samples = frames = 0
    for r in rows:
        if r["condition"] != "text":
            continue
        task = case(int(r["case"][:-1]), r["case"][-1])
        frames += with_examples(directory, task, lambda work, stores: check(directory, task, r, work, stores, flash))
        samples += 1
    require(samples == 26 and (not flash or frames == 66), "partial receipt verification")
    print("Flash" if flash else "Qwen", "matching CLI histories", samples, "post-rebuild requests", frames)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("flash", type=Path)
    parser.add_argument("roles", type=Path)
    parser.add_argument("--extra", type=Path)
    args = parser.parse_args()
    require(os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted" and
            not os.environ.get("BENCH_MODEL_API_KEY"), "hosted offline replay only")
    originals = verify(args.flash, MODEL)
    replay(args.directory, verify_continuations(originals, args.roles, MODEL), True)
    if args.extra:
        replay(args.directory, [r for p in sorted(args.extra.glob("resume-*/*.jsonl"))
                                for r in lines(p.read_bytes())], False)
