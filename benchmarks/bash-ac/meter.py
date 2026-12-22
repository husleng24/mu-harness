"""One-attempt Flash transport with a study-wide conservative price reserve."""
import http.client
import json
import time

MODEL = "deepseek-flash"
TOKENS = 8192
LIMIT = 1048576
UNITS = 100_000_000
CEILING = 10 * UNITS
TOOLS = {"read_file", "write_file", "apply_edits", "bash", "find_paths", "search_text", "read_job"}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member")
        result[key] = value
    return result


def cost(hit, miss, output):
    # Frozen Flash peak prices, 2026-12-18: CNY 0.04/2/8 per million
    # cache-hit input / cache-miss input / output tokens; not an invoice.
    return 4 * hit + 200 * miss + 800 * output


def prepare(packet):
    if (packet.get("model") != MODEL or packet.get("reasoning_effort") != "high" or
        packet.get("max_tokens") != TOKENS or packet.get("stream") is not False or
        packet.get("tool_choice") != "auto"):
        raise ValueError("Unexpected model profile")
    messages, tools = packet["messages"], packet["tools"]
    if not isinstance(messages, list) or not messages or not isinstance(tools, list) or not tools:
        raise ValueError("Missing messages or tools")
    names = [t["function"]["name"] for t in tools if t["type"] == "function"]
    if len(names) != len(tools) or len(set(names)) != len(names) or not set(names) <= TOOLS:
        raise ValueError("Unexpected tool registry")
    payload = json.dumps(packet, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(payload) > 262144:
        raise ValueError("Request capacity")
    # UTF-8 bytes conservatively bound byte-tokenized text, plus a generous
    # per-message/tool allowance for provider framing. Validate actual usage.
    token_reserve = len(payload) + 256 * (len(messages) + len(tools) + 1)
    return payload, token_reserve, cost(0, token_reserve, TOKENS)


class Meter:
    def __init__(self, study, save, send):
        self.study, self.save, self.send = study, save, send

    def request(self, packet, trial):
        if self.study.get("stop"):
            return None
        if len(trial["events"]) >= 20:
            trial["stop"] = "request_budget"
            return None
        try:
            payload, reserved_tokens, reserve = prepare(packet)
        except (KeyError, TypeError, ValueError):
            self.study["stop"] = "invalid_request"
            self.save()
            return None
        spent = self.study["charged_units"]
        if spent + reserve > CEILING:
            self.study["stop"] = "cost_budget"
            self.save()
            return None
        event = dict(state="attempted", reserved_units=reserve, charged_units=reserve,
                     request_bytes=len(payload), request_tokens_reserve=reserved_tokens,
                     declaration_bytes=len(json.dumps(packet["tools"], ensure_ascii=False, separators=(",", ":")).encode()),
                     declared_tools=[t["function"]["name"] for t in packet["tools"]],
                     tool_history_bytes=sum(len(m.get("content", "").encode()) for m in packet["messages"] if m.get("role") == "tool"))
        trial["events"].append(event)
        self.study["charged_units"] += reserve
        self.save()  # An interrupted or unmetered attempt keeps the full reserve.
        start = time.monotonic()
        try:
            status, body = self.send(payload)
            event["http_status"] = status
            if status != 200 or len(body) > LIMIT:
                raise ValueError("HTTP or response capacity")
            reply = json.loads(body, object_pairs_hook=unique)
            usage = reply["usage"]
            counters = [usage[k] for k in ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "completion_tokens")]
            if any(type(n) is not int or n < 0 for n in counters):
                raise ValueError("Invalid usage counters")
            hit, miss, output = counters
            if (reply.get("model") != MODEL or hit + miss != usage["prompt_tokens"] or
                hit + miss + output != usage["total_tokens"] or hit + miss > reserved_tokens or output > TOKENS):
                raise ValueError("Usage exceeds reserve or differs from profile")
            units = cost(hit, miss, output)
            event.update(state="metered", input=hit + miss, hit=hit, miss=miss, output=output, charged_units=units)
            self.study["charged_units"] += units - reserve
            # Do not store any response, reasoning, argument body or prose.
            choice = reply["choices"][0]
            event["finish"] = choice["finish_reason"] if choice["finish_reason"] in ("stop", "tool_calls", "length") else "other"
            calls = choice["message"].get("tool_calls", [])
            event["tools"] = [call["function"]["name"] if call["function"]["name"] in TOOLS else "other" for call in calls]
            return body.decode()
        except (OSError, TimeoutError, http.client.HTTPException, KeyError, TypeError, ValueError, IndexError):
            self.study["stop"] = "transport_or_metering_failure"
            event["state"] = "failed" if event["state"] != "metered" else "metered_invalid_response"
            return None
        finally:
            event["elapsed_ms"] = round((time.monotonic() - start) * 1000)
            self.save()


def sender(key):
    def send(payload):
        connection = http.client.HTTPSConnection("api.deepseek.com", timeout=90)
        try:
            connection.request("POST", "/chat/completions", payload,
                               {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, response.read(LIMIT + 1)
        finally:
            connection.close()
    return send
