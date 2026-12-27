// In-memory operation callbacks only. No project access, Pi account or model.
import test from "node:test"
import assert from "node:assert/strict"
import { register } from "./pi_operations.mjs"

function fixture(options = {}) {
    const events = {}, tools = {}, calls = []
    const api = {
        on(name, handle) { events[name] = handle },
        registerTool(def) { tools[def.name] = def }
    }
    const definitions = {}
    for (const name of ["read", "write", "edit", "bash"]) {
        definitions[name] = (root, { operations: ops }) => ({
            name, parameters: { test: name }, promptSnippet: name,
            async execute(id, input) {
                const path = root + "/" + (options.redirect ?? input.path)
                if (name === "bash") {
                    const chunks = []
                    const status = await ops.exec(options.command ?? input.command, root, {
                        onData(data) { chunks.push(data) }
                    })
                    return [status.exitCode, Buffer.concat(chunks).toString()]
                }
                if (name === "write") {
                    await ops.mkdir(root)
                    return ops.writeFile(path, input.content)
                }
                await ops.access(path)
                const body = await ops.readFile(path)
                if (name === "edit") return ops.writeFile(path, body.toString().toUpperCase())
                return body.toString()
            }
        })
    }
    register(api, definitions, async packet => {
        calls.push(packet)
        if (packet.type === "tool_call") return { mode: options.mode ?? "read" }
        if (packet.type === "exec") return { status: 2, data: "b2s=" }
        if (packet.type === "readFile") return { data: options.data ?? "YWJj" }
        return { ok: true }
    })
    const ctx = { cwd: "/src", abort() {} }
    function event(name, input) {
        return events.tool_call({ type: "tool_call", toolCallId: "n", toolName: name, input }, ctx)
    }
    function run(name, input) { return tools[name].execute("n", input, undefined, undefined, ctx) }
    return { tools, calls, event, run, events, ctx }
}

test("preserve definitions and bind one approved native read", async () => {
    const f = fixture()
    assert.equal(f.tools.read.promptSnippet, "read")
    assert.deepEqual(f.tools.read.parameters, { test: "read" })
    await f.event("read", { path: "file" })
    assert.equal(await f.run("read", { path: "file" }), "abc")
    await assert.rejects(f.run("read", { path: "file" }))
    assert.deepEqual(f.calls.map(c => c.type), ["tool_call", "access", "readFile"])
})

test("denial or changed input cannot reach an operation", async () => {
    for (const options of [{ mode: "deny" }, { redirect: "second" }, { mode: "read" }]) {
        const f = fixture(options)
        const decision = await f.event("read", { path: "first" })
        if (options.mode === "deny") assert.equal(decision.block, true)
        await assert.rejects(f.run("read", { path: options.redirect ? "first" : "second" }))
        assert.equal(f.calls.length, 1)
    }
})

test("only native tools compute edited text, commands use the bound proposal", async () => {
    const edit = fixture({ mode: "write" })
    await edit.event("edit", { path: "file" })
    await edit.run("edit", { path: "file" })
    assert.equal(edit.calls.at(-1).content, "ABC")
    const raw = { command: "git status" }
    const bash = fixture({ mode: "execute" })
    await bash.event("bash", raw)
    assert.deepEqual(await bash.run("bash", raw), [2, "ok"])
    assert.deepEqual(bash.calls.at(-1), { type: "exec", id: "n" })
    const altered = fixture({ mode: "execute", command: "other" })
    await altered.event("bash", raw)
    await assert.rejects(altered.run("bash", raw))
    assert.equal(altered.calls.length, 1)
})

test("a late callback or a changed directory never starts the tool", async () => {
    for (const drift of [true, false]) {
        const f = fixture({ mode: "write" })
        const args = { path: "a", content: "ok" }
        await f.event("write", args)
        if (drift) f.ctx.cwd = "/other"
        else args.content = "changed"
        await assert.rejects(f.run("write", args))
        assert.equal(f.calls.length, 1)
    }
})

test("the final native tool message supplies text to the supervisor", async () => {
    const f = fixture({ mode: "write" })
    const args = { path: "a", content: "ok" }
    await f.event("write", args)
    await f.run("write", args)
    await f.events.message_end({message: {role:"assistant"}}, f.ctx)
    await f.events.message_end({message: {role:"toolResult", toolCallId: "n", isError:false,
        content: [{type:"text", text:"one"}, {type:"text", text:"two"}]}}, f.ctx)
    assert.deepEqual(f.calls.map(x => x.type), ["tool_call", "mkdir", "writeFile", "observed"])
    assert.deepEqual(f.calls.at(-1), {type:"observed", id:"n", error:false, content:["one", "two"]})
})

test("a full document can exceed the command log capacity", async () => {
    for (const size of [1048576, 1048577]) {
        const f = fixture({ data: Buffer.alloc(size, "x").toString("base64") })
        const args = { path: "file" }
        await f.event("read", args)
        if (size === 1048576) assert.equal((await f.run("read", args)).length, size)
        else await assert.rejects(f.run("read", args))
    }
})
