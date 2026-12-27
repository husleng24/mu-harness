// Pi supplies the original four factory functions. Only their operations
// cross the guest boundary. The supervisor independently owns each vote,
// path, command, deadline, observation and change measurement.
import { isDeepStrictEqual } from "node:util"
import { dirname } from "node:path/posix"

const root = "/src"

function bytes(value, capacity) {
    if (typeof value !== "string" || value.length > 4 * Math.ceil(capacity / 3)) return null
    const data = Buffer.from(value, "base64")
    return data.length <= capacity && data.toString("base64") === value ? data : null
}

export function register(pi, factories, send) {
    const pending = new Map()
    let stopped = false

    function check(ctx, valid) {
        if (!valid || stopped) {
            stopped = true
            pending.clear()
            ctx.abort()
            throw new Error("Pi study stopped")
        }
    }

    async function exchange(ctx, packet) {
        check(ctx, ctx.cwd === root)
        try {
            const reply = await send(packet)
            check(ctx, reply && typeof reply === "object")
            return reply
        } catch {
            check(ctx, false)
        }
    }

    pi.on("tool_call", async (event, ctx) => {
        const { toolCallId: id, toolName: name, input } = event
        check(ctx, !event.parentToolCallId && !pending.has(id) && pending.size < 8)
        const saved = structuredClone(input)
        const { mode } = await exchange(ctx, event)
        if (mode === "deny") return { block: true, reason: "permission denied" }
        check(ctx, (name === "bash" && (mode === "git" || mode === "execute")) ||
            (name === "read" && mode === "read") ||
            ((name === "write" || name === "edit") && mode === "write"))
        pending.set(id, { name, input: saved })
    })

    pi.on("message_end", async ({ message }, ctx) => {
        if (message.role !== "toolResult") return
        check(ctx, !pending.has(message.toolCallId) && Array.isArray(message.content) &&
            message.content.every(p => p.type === "text" && typeof p.text === "string"))
        const result = await exchange(ctx, { type: "observed", id: message.toolCallId,
            content: message.content.map(p => p.text), error: message.isError })
        check(ctx, result.ok === true)
    })

    for (const [name, make] of Object.entries(factories)) {
        // Extract metadata without installing Pi's default local operations.
        const original = make(root, { operations: {} })
        if (original.name !== name) throw new Error("Unexpected Pi tool")
        pi.registerTool({
            ...original, executionMode: "sequential",
            async execute(id, input, signal, update, ctx) {
                const saved = pending.get(id)
                pending.delete(id)
                check(ctx, saved?.name === name && isDeepStrictEqual(input, saved.input))
                let active = true
                async function operation(type, path, fields) {
                    check(ctx, active && !signal?.aborted)
                    if (type !== "exec") {
                        const target = root + "/" + saved.input.path
                        check(ctx, path === (type === "mkdir" ? dirname(target) : target))
                    }
                    const reply = await exchange(ctx, { type, id, ...fields })
                    if (typeof reply.error === "string") throw new Error(reply.error)
                    return reply
                }
                const operations = {
                    async access(path) {
                        check(ctx, (await operation("access", path)).ok === true)
                    },
                    async mkdir(path) {
                        check(ctx, (await operation("mkdir", path)).ok === true)
                    },
                    async readFile(path) {
                        const data = bytes((await operation("readFile", path)).data, 1048576)
                        check(ctx, data !== null)
                        return data
                    },
                    async writeFile(path, content) {
                        check(ctx, name === "edit" || (name === "write" && content === saved.input.content))
                        check(ctx, (await operation("writeFile", path, { content })).ok === true)
                    },
                    async exec(command, cwd, options) {
                        check(ctx, name === "bash" && cwd === root && command === saved.input.command)
                        const { data, status } = await operation("exec")
                        const output = bytes(data, 131072)
                        check(ctx, output !== null && Number.isInteger(status) && status >= 0 && status <= 255)
                        options.onData(output)
                        return { exitCode: status }
                    }
                }
                try {
                    return await make(root, { operations }).execute(id, input, signal, update, ctx)
                } finally {
                    active = false
                }
            }
        })
    }
}
