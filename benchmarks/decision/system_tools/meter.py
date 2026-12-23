"""Fixed single-batch DeepSeek meter. No retry, fallback, raw request log or reasoning log."""
import hashlib
import http.client
import json
import time

REQUESTS = 128
PER_TRIAL = 16
MAX_TOKENS = 4096
CAP = 1048576
UNITS_PER_CNY = 100_000_000
COST_LIMIT = 10 * UNITS_PER_CNY
MODEL = "deepseek-flash"
# Conservative reference peak rates: CNY/million hit, miss, output = .04, 2, 8.
# Report an estimate, not the account invoice or a hard currency ceiling.
RATES = (4, 200, 800)


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def post(key, payload):
    connection = http.client.HTTPSConnection("api.deepseek.com", timeout=180)
    try:
        connection.request("POST", "/chat/completions", payload,
                           {"Authorization": "Bearer "+key, "Content-Type": "application/json"})
        reply = connection.getresponse()
        return reply.status, reply.read(CAP+1) if reply.status == 200 else b""
    finally:
        connection.close()


class Meter:
    def __init__(self, send, record):
        self.send, self.record = send, record
        self.attempts, self.units = 0, 0
        self.stop = None
        self.trials = {}

    def request(self, body, case, arm):
        if self.stop:
            return None
        trial = case+":"+arm
        if self.attempts >= REQUESTS or self.trials.get(trial, 0) >= PER_TRIAL:
            self.stop = "request_budget"
            return None
        if self.units >= COST_LIMIT:
            self.stop = "cost_budget"
            return None
        names = ["read_file", "write_file", "apply_edits", "bash", "read_job"] if arm == "base" else ["bash", "read_job"]
        try:
            actual = [t["function"]["name"] for t in body["tools"] if t["type"] == "function"]
            if (actual not in (names, names+["read_evidence"]) or len(actual) != len(body["tools"])
                    or body["model"] != "local" or body["reasoning_effort"] != "low"
                    or body["max_tokens"] != MAX_TOKENS or body["stream"] is not False
                    or body["tool_choice"] != "auto" or not isinstance(body["messages"], list) or not body["messages"]):
                raise ValueError("Changed contract")
            request = dict(body, model=MODEL)
            payload = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode()
            if len(payload) > 262144:
                raise ValueError("Request capacity")
        except (KeyError, TypeError, ValueError):
            self.stop = "invalid_request"
            return None
        self.attempts += 1
        self.trials[trial] = self.trials.get(trial, 0)+1
        event = dict(kind="attempt", attempt=self.attempts, case=case, arm=arm, turn=self.trials[trial],
                     request_bytes=len(payload), request_sha256=hashlib.sha256(payload).hexdigest(), utc=int(time.time()))
        if event["turn"] == 1:
            common = dict(request); common.pop("tools")
            event["common_input_sha256"] = hashlib.sha256(json.dumps(common, sort_keys=True).encode()).hexdigest()
        # This append must complete before the HTTP send. An unfinished attempt
        # is unknown spending and cannot be silently replayed on a rerun.
        self.record(event)
        result = dict(kind="usage", attempt=self.attempts, case=case, arm=arm)
        start = time.monotonic()
        response = None
        try:
            status, raw = self.send(payload)
            result["http_status"] = status
            if status != 200 or len(raw) > CAP:
                raise ValueError("HTTP or response capacity")
            response = json.loads(raw, object_pairs_hook=unique)
            usage = response["usage"]
            values = [usage[k] for k in ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "completion_tokens")]
            if (response["model"] != MODEL or any(type(n) is not int or n < 0 for n in values)
                    or type(usage.get("prompt_tokens")) is not int or usage["prompt_tokens"] != sum(values[:2])
                    or type(usage.get("total_tokens")) is not int or usage["total_tokens"] != sum(values)
                    or values[2] > MAX_TOKENS):
                raise ValueError("Unknown usage")
            units = sum(n*rate for n, rate in zip(values, RATES))
            self.units += units
            result.update(hit=values[0], miss=values[1], output=values[2], model=MODEL,
                          units=units, cumulative_units=self.units)
            choices = response["choices"]
            if len(choices) != 1 or choices[0]["finish_reason"] not in ("stop", "tool_calls", "length"):
                raise ValueError("Invalid choices")
            calls = choices[0]["message"].get("tool_calls") or []
            result["finish"] = choices[0]["finish_reason"]
            result["call_names"] = [c["function"]["name"] for c in calls]
            result["undeclared"] = [name for name in result["call_names"] if name not in actual]
            if result["finish"] == "length":
                # Let the production adapter report its own model failure.
                result["length_limited"] = True
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, IndexError):
            self.stop = "transport_protocol_or_metering"
            response = None
        result["elapsed_ms"] = round((time.monotonic()-start)*1000)
        result["stop"] = self.stop
        self.record(result)
        return response
