"""Task-scoped development and evidence for the one-shot Linux deployment."""
import json
import hashlib
from pathlib import Path
import re
import time

import isolated_git


class FlashBudget:
    """One serial task. Local peak tariff in 10^-8 CNY per token, independent of discounts."""

    max_prompt = 1048576
    hit_rate, miss_rate, output_rate = 4, 200, 800

    def __init__(self, value, max_tokens, *, adaptive=False):
        if type(max_tokens) is not int or max_tokens <= 0:
            raise ValueError("invalid output reservation")
        if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,8})?", value):
            raise ValueError("--budget-cny requires decimal CNY with up to eight fractional digits")
        whole, _, fraction = value.partition(".")
        self.limit = int(whole + fraction.ljust(8, "0"))
        if not self.limit or self.limit >= 1 << 64:
            raise ValueError("--budget-cny must be a positive 64-bit amount in units of 10^-8 CNY")
        self.ceiling = max_tokens
        self.adaptive = adaptive
        self.spent = 0
        self.state = "ready"

    @property
    def max_tokens(self):
        """Proposed or pending output. Only settlement changes the balance.

        Below one token, quote the minimum so available() refuses the call.
        """
        if not self.adaptive:
            return self.ceiling
        free = self.limit - self.spent - self.max_prompt * self.miss_rate
        return min(self.ceiling, max(1, free // self.output_rate))

    @property
    def hold(self):
        return self.max_prompt * self.miss_rate + self.max_tokens * self.output_rate

    def available(self):
        return self.state == "ready" and self.spent + self.hold <= self.limit

    def reserve(self, max_tokens):
        """Bind the hold to the actual wire limit before allowing a transfer."""
        if type(max_tokens) is not int or max_tokens != self.max_tokens:
            raise ValueError("Flash output limit does not match reservation")
        if not self.available():
            raise ValueError("Flash request cannot be funded")
        self.state = "reserved"

    def unsent(self):
        """Release only on positive evidence of expiry before HTTP dispatch."""
        if self.state != "reserved":
            raise ValueError("no pending Flash request")
        self.state = "ready"

    def settle(self, response):
        """Only unambiguous usage releases a reservation, even on an unusable decision."""
        if self.state != "reserved":
            raise ValueError("no pending Flash request")
        self.state = "unresolved"

        def unique(pairs):
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("duplicate response field")
            return obj

        try:
            reply = json.loads(response.decode("utf-8"), object_pairs_hook=unique)
        except (ValueError, RecursionError):
            raise ValueError("ambiguous or invalid Flash response") from None
        usage = reply.get("usage") if isinstance(reply, dict) else None
        if not isinstance(usage, dict):
            raise ValueError("missing Flash usage")

        def count(key, default=None):
            n = usage.get(key, default)
            if type(n) is not int or n < 0:
                raise ValueError("invalid Flash usage")
            return n

        prompt, output = count("prompt_tokens"), count("completion_tokens")
        if "prompt_cache_hit_tokens" in usage or "prompt_cache_miss_tokens" in usage:
            hit, miss = count("prompt_cache_hit_tokens"), count("prompt_cache_miss_tokens")
        else:
            hit, miss = 0, prompt
        if (not 0 < prompt <= self.max_prompt or output > self.max_tokens or hit + miss != prompt or
                count("total_tokens", prompt + output) != prompt + output):
            raise ValueError("inconsistent or out-of-range Flash usage")
        self.spent += hit * self.hit_rate + miss * self.miss_rate + output * self.output_rate
        self.state = "ready"

    @staticmethod
    def _cny(units):
        whole, fraction = divmod(units, 100000000)
        return f"{whole}.{fraction:08d}"

    def snapshot(self):
        """Before dispatch, the balance includes this call's prospective reservation."""
        pending = self.hold if self.state != "ready" else 0
        result = dict(remaining_cny=self._cny(self.limit - self.spent - pending),
                      reservation_cny=self._cny(self.hold))
        if self.adaptive:
            result["max_tokens"] = self.max_tokens
        return result

    def report(self):
        return dict(self.snapshot(), budget_cny=self._cny(self.limit), spent_cny=self._cny(self.spent),
                    unresolved_cny=self._cny(self.hold if self.state != "ready" else 0))


COUNTER_MAX = (1 << 63) - 1  # The Linux worker's journal uses signed SQLite integers.


class WorkBudget:
    """Admission on the controller's monotonic clock. Never extend the guest lease or an outer deadline."""

    lease_seconds = 900

    def __init__(self, deadline, *, verify, export, seconds=None, cost=None):
        # Start before the guest. The relay waits up to five seconds for
        # worker exit. The supervisor's cleanup happens outside that lease.
        now = time.monotonic()
        self.cost = cost
        self.external = deadline is not None
        review = 5 + (180 if verify else 0)
        stops = [(now + self.lease_seconds - review, "lease")]
        if deadline is not None:
            # Only an outer deadline also covers group drain, worker reap,
            # unmount, CLEAN transmission, VM exit and Git reconstruction.
            teardown = 4 * 5 + 15
            reconstruction = isolated_git.RECONSTRUCT_SECONDS * (2 if export else 1)
            stops.append((deadline - teardown - reconstruction - review, "outer_deadline"))
        if seconds is not None:
            stops.append((now + seconds, "user"))
        self.work_until, self.work_limit = min(stops)

    def work_ms(self):
        return max(0, int((self.work_until - time.monotonic()) * 1000))

    def model(self):
        # The comparison ledger requires a full 120 s window. The native
        # transport can shorten its timeout to the remaining time.
        if self.external:
            return time.monotonic() + 120 < self.work_until
        return self.work_ms() > 0

    def denial(self):
        if not self.model():
            return "time_budget"
        if self.cost and not self.cost.available():
            return "cost_budget"
        return None

    def snapshot(self, limit, calls):
        result = dict(work_ms=self.work_ms(), work_limit=self.work_limit)
        if limit < COUNTER_MAX:
            result["requests_after_this"] = max(0, limit - calls - 1)
        if self.cost:
            result.update(self.cost.snapshot())
        return result

    def action(self, name, timeout_ms):
        """Milliseconds available at admission, or zero to refuse."""
        left = self.work_until - time.monotonic()
        if name == "bash":
            if self.external and left <= timeout_ms / 1000:
                return 0
            return max(0, min(int(left * 1000), timeout_ms))
        return max(0, int(left * 1000))


class PriorRevision:
    """Observed historical inputs, with no verification or publication authority."""

    def __init__(self, observation, capture):
        self.observation = observation
        self.capture = capture

    def display(self, host, root, spec, contents):
        try:
            if "error" in self.capture:
                raise ValueError("Prior file contents exceed 256 KiB")
            patch = isolated_git.previous_patch(root, spec, contents, self.capture.get("delta"),
                                                self.observation["version"])
        except ValueError as exc:
            host.notify("previous_unavailable", **self.observation, reason=str(exc))
        else:
            host.notify("previous", **self.observation, verification="not_run",
                        sha256=hashlib.sha256(patch).hexdigest(), patch=patch.decode("utf-8"))


class Evidence:
    """Associate explicit self-checks with the revision they actually ran against."""

    def __init__(self):
        self.pending = self.state = None
        self.last = self.previous = None
        self.tests = {}

    def _advance(self, data):
        state = (data["revision"], data["version"])
        if state != self.state:
            self.tests.clear()
        self.state = state

    def begin(self, data):
        if self.pending:
            raise ValueError("Overlapping actions")
        if self.state != (data["revision"], data["version"]):
            self.last = self.previous = None
        self._advance(data)
        self.pending = data["request"], data["name"], json.loads(data["arguments"])

    @staticmethod
    def _disclosed(source, result):
        # Authorization already validated the requested span. Only its matching
        # execution receipt can establish that the bytes were made available.
        if source is None:
            return "disclosure" not in result
        receipt = result.get("disclosure")
        if not isinstance(receipt, dict) or len(receipt) != 9:
            return False
        first, end = receipt.get("retained_from"), receipt.get("end")
        return (all(type(receipt.get(k)) is type(v) and receipt[k] == v for k, v in source.items())
                and receipt.get("sampled") is True and receipt.get("prepared") is True
                and receipt.get("incomplete") is False and type(first) is int and type(end) is int
                and 0 <= first <= source["offset"] and source["offset"] + source["length"] <= end < 1 << 64)

    def record(self, data):
        if not self.pending or self.pending[0] != data["request"]:
            raise ValueError("Unmatched action")
        _, name, args = self.pending
        self.pending = None
        same = None if self.state[1] is None or data["version"] is None else (
            self.state == (data["revision"], data["version"]))
        if self.state != (data["revision"], data["version"]):
            revision, version = self.state
            self.previous = self.last if version and revision > 0 and data["revision"] == revision + 1 else None
        self.last = dict(run=data.get("run", 1), request=data["request"],
                         revision=data["revision"], version=data["version"])
        self._advance(data)
        if name == "bash" and args.get("test") is True and same and data.get("stop") != "time_budget":
            result = json.loads(data["output"]) if data["ok"] else {}
            source = args.get("evidence")
            span = None if source is None else (
                source["job"], source["stream"], source["offset"], source["length"])
            self.tests[(args["cwd"], args["command"], span)] = (
                data["ok"] and result.get("repository_settled") is True and
                result.get("exit_code") == 0 and not result.get("output_incomplete") and
                self._disclosed(source, result))
        return dict(data, name=name, before_equals_after=same,
                    **({"arguments": args} if name == "bash" else {}))

    def status(self, verification):
        if verification == "passed":
            return "verified"
        if verification == "failed" or False in self.tests.values():
            return "failed"
        return "self_tested" if self.tests else "unverified"

    def prior(self, capture):
        """Bind retained bytes to the last observation before the final tree change."""
        if (not self.previous or not isinstance(capture, dict) or
                type(capture.get("revision")) is not int or capture["revision"] != self.previous["revision"] or
                capture.get("version") != self.previous["version"]):
            raise ValueError("Unmatched historical revision")
        return PriorRevision(self.previous, capture)


def options(argv):
    """The C entry owns deployment and network permission, never guest arguments."""
    args = {"path": [], "add": []}
    i = 0
    while i < len(argv)-2:
        name = argv[i][2:]
        i += 1
        if name in ("path", "add"):
            args[name].append(argv[i])
        elif name in args:
            raise ValueError("Repeated option --" + name)
        elif name == "offline":
            args[name] = True
            continue
        else:
            args[name] = argv[i]
        i += 1
    if (argv[-2] != "--" or args.get("provider", "deepseek") != "deepseek" or
            args.get("model", "deepseek-flash") != "deepseek-flash" or
            args.get("reasoning-effort", "high") != "high"):
        raise ValueError("Isolated tasks require deepseek-flash / high")
    if "expected" in args and not args.get("verify"):
        raise ValueError("--expected requires --verify")

    def limit(name, default, maximum):
        raw = str(args.get(name, default))
        if not raw.isascii() or not raw.isdigit() or len(raw) > 20 or not 0 < int(raw) <= maximum:
            raise ValueError("--%s must be in 1..%d" % (name, maximum))
        return int(raw)

    if "work-seconds" in args:
        args["work-seconds"] = limit("work-seconds", None, COUNTER_MAX)
    # Keep the previous grant for invocations without a monetary budget.
    # Each decision can propose at most MU_TASK_ACTIONS (8) actions.
    requests = limit("requests", COUNTER_MAX if "budget-cny" in args else 70, COUNTER_MAX)
    steps = limit("steps", min(COUNTER_MAX, requests * 9), COUNTER_MAX)
    adaptive = args.get("max-tokens") == "auto"
    if adaptive and "budget-cny" not in args:
        raise ValueError("--max-tokens auto requires --budget-cny")
    ceiling = 65536
    task = dict(model="deepseek-flash", effort="high", requests=requests,
                steps=steps, timeout=limit("command-timeout-ms", 120000, 180000),
                tokens=ceiling if adaptive else limit("max-tokens", ceiling, ceiling),
                search=True, write=True, text=argv[-1])
    return args, task


def run(host, argv, *, deadline=None, preview=False):
    """An outer controller may supply its absolute local monotonic deadline in seconds."""
    args, task = options(argv)
    cost = None
    if "budget-cny" in args:
        cost = FlashBudget(args["budget-cny"], task["tokens"], adaptive=args.get("max-tokens") == "auto")
    if not preview and cost and not cost.available():
        raise ValueError("cost_budget requires at least " + cost.snapshot()["reservation_cny"] + " CNY per request")
    root = Path(args.get("workspace", ".")).resolve(strict=True)
    host.check(host.outside(host.BASE, root), "deployment inside workspace")
    target = Path(args["output"]) if args.get("output") else None
    if target:
        target = target.parent.resolve(strict=True) / target.name
        host.check(host.NAME.fullmatch(target.name) and len(target.name) < 256 and
                   host.outside(host.canonical(target.parent), root) and
                   host.outside(target.parent, host.BASE), "invalid or overlapping output")
    files, summary, versions, contents = isolated_git.select(host, root, args["path"], args["add"], target)
    # The local start event already enumerates every input. Do not charge
    # its bounded display frame a second time for the model's selection.
    selection = summary.pop("input_selection")
    if preview:
        host.notify("preview", files=files, inputs=summary)
        host.emit(b"=closed")
        return 0
    verify = ["/bin/sh", "-ec", args["verify"]] if args.get("verify") else []
    spec = dict(isolated=True, build=True, files=files, input_selection=selection,
                changes=[], verify=verify, expected=args.get("expected", ""))
    # Older controllers print the entire worker result before cleanup.
    if getattr(host, "SUPPORTS_PREVIOUS", False) and callable(getattr(isolated_git, "previous_patch", None)):
        spec["previous_evidence"] = True
    if "on-model-failure" in args:
        spec["on_model_failure"] = args["on-model-failure"]
    offline = args.get("offline", False)
    budget = WorkBudget(deadline, verify=bool(verify), export=bool(target),
                        seconds=args.get("work-seconds"), cost=cost)
    displayed = {k: v for k, v in task.items() if k not in ("requests", "steps") or v != COUNTER_MAX}
    host.notify("start", workspace=str(root), files=files, inputs=summary, task=displayed,
                lease_seconds=budget.lease_seconds, network=False, offline=offline, verifier=verify,
                on_model_failure=spec.get("on_model_failure"),
                work_ms=budget.work_ms(), work_limit=budget.work_limit, work_seconds=args.get("work-seconds"),
                target=str(target or ""), **(cost.report() if cost else {}))

    def unchanged():
        host.check(host.snapshot(root, spec, target) == (versions, contents), "source or destination drift")

    with host.backend(dict(spec=spec, contents=contents, task=task)) as (reader, writer):
        result = host.execute(reader, writer, task, spec, contents, target, unchanged,
                              native=Evidence(), offline=offline, budget=budget)
    unchanged()
    if isinstance(result, PriorRevision):
        result.display(host, root, spec, contents)
        raise host.Stopped("review_failed")
    offer, checked, status = result
    if offer:
        patch = offer["patch"].encode()
        def reconstruct():
            isolated_git.verify(root, spec, contents, patch, offer["operations"], checked["version"])
        reconstruct()
        digest = hashlib.sha256(patch).hexdigest()
        host.notify("review", operations=offer["operations"], sha256=digest, status=status)
        # Display one quoted line per hunk line, never terminal controls.
        for line in offer["patch"].split("\n")[:-1]:
            host.emit(b"!| " + host.encoded(line)[1:-1])
        if target and host.approve("export", target=str(target), status=status, sha256=digest):
            unchanged()
            reconstruct()
            host.publish(target, versions[1], patch)
    host.notify("delivery", status=status, has_patch=bool(offer), **checked)
    host.emit(b"=closed")
    return 1 if status in ("failed", "incomplete") else 0
