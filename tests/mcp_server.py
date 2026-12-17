#!/usr/bin/env python3
"""Deterministic local peer for the selected version, no network or external SDK."""
import json
import os
from pathlib import Path
import sys
import time

VERSION = "2026-07-28"
MODE = sys.argv[1]
META = "io.modelcontextprotocol/"
seen = set()
assert not any(key.startswith("MU_") or "KEY" in key or "TOKEN" in key for key in os.environ)


def send(**fields):
    print(json.dumps({"jsonrpc":"2.0", **fields}, ensure_ascii=False), flush=True)


def reply(request, **result):
    send(id=request["id"], result={"resultType":"complete", **result})


def request(method):
    raw = sys.stdin.readline()
    if not raw:
        sys.exit(0)
    value = json.loads(raw)
    assert value["jsonrpc"] == "2.0" and value["method"] == method
    if method != "notifications/cancelled":
        assert value["id"] not in seen
        seen.add(value["id"])
        meta = value["params"]["_meta"]
        assert meta[META+"protocolVersion"] == VERSION
        assert meta[META+"clientInfo"]["name"] == "mu"
        assert meta[META+"clientCapabilities"] == {}
    return value


def record(value):
    with Path("trace").open("a") as output:
        output.write(value+"\n")


discover = request("server/discover")
record("start")
if MODE == "unsupported":
    send(id=discover["id"], error={"code":-32022, "message":"unsupported", "data":{"supported":["2025-11-25"]}})
    sys.exit(0)
if MODE == "hang":
    cancelled = request("notifications/cancelled")
    assert cancelled["params"]["requestId"] == discover["id"]
    record("cancel-start")
    sys.exit(0)
reply(discover, supportedVersions=[VERSION], capabilities={"tools":{"listChanged":True}},
      _meta={META+"serverInfo":{"name":"untrusted-server", "version":"1"}})
first = request("tools/list")
assert "cursor" not in first["params"]
schema = {"type":"object", "properties":{
    "message":{"type":"string","minLength":1,"maxLength":30},
    "count":{"type":"integer","minimum":1,"maximum":3}
}, "required":["message","count"],"additionalProperties":False}
tool = {"name":"echo","description":"Echo a short message","inputSchema":schema,
        "annotations":{"readOnlyHint":True}}
bad = [{"name":"unsafe","inputSchema":{**schema,"required":["message"]}},
       {"name":"hidden","inputSchema":{**schema,"oneOf":[schema]}}]
cursor = 'page"two'
reply(first, tools=bad, nextCursor=cursor)
second = request("tools/list")
assert second["params"]["cursor"] == cursor
if MODE == "duplicate":
    reply(second, tools=[tool,tool])
elif MODE == "ambiguous":
    reply(second, tools=[{**tool, "name":"unsafe"}])
elif MODE == "cycle":
    reply(second, tools=[], nextCursor=cursor)
elif MODE == "reject":
    reply(second, tools=[])
else:
    reply(second, tools=[tool])
if MODE == "invalidate":
    send(method="notifications/tools/list_changed")
while True:
    r = request("tools/call")
    args = r["params"]["arguments"]
    assert r["params"]["name"] == "echo" and set(args) == {"message","count"}
    message = args["message"]
    record("call "+message)
    content = [{"type":"text","text":"RESPONSE_"+message*args["count"],"_meta":{"nested":"SECRET_META"}}]
    if message == "rpc":
        send(id=r["id"], error={"code":-32602, "message":"bad input"})
    elif message == "cancel":
        cancelled = request("notifications/cancelled")
        assert cancelled["params"]["requestId"] == r["id"]
        record("cancel")
        reply(r, content=[{"type":"text","text":"LATE_RESPONSE"}])
        time.sleep(2)
    elif message == "mismatch":
        send(id=r["id"]+1, result={"resultType":"complete", "content":content})
    elif message == "notify":
        send(method="notifications/tools/list_changed")
        reply(r, content=content)
    elif message == "overflow":
        reply(r, content=[{"type":"text","text":"X"*35000}])
    elif message == "frame":
        reply(r, content=[{"type":"text","text":"X"*50000}])
    elif message == "invalid":
        reply(r, content=[], resultType="unknown")
    else:
        reply(r, content=content, isError=message=="fail", _meta={"private":"SECRET_META"})
