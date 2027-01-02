// Only Pi's operation backends change. Its four factories retain the original
// schemas, edit matching, result messages, line selection and truncation.
import {
    createReadToolDefinition, createEditToolDefinition,
    createWriteToolDefinition, createBashToolDefinition
} from "@earendil-works/pi-coding-agent"
import { lstatSync, readSync, writeSync } from "node:fs"
import { access, mkdir, readFile, writeFile } from "node:fs/promises"
import { resolve } from "node:path"

const limit = 1024 * 1024

// The guest owns the canonical cwd and waits for all shell writers to stop
// before returning an observation. Check Pi's actual resolved path, including
// each component of a new file and every alternate spelling it tries.
function project(root, path, directory = false) {
    if (resolve(path) !== path || !(path.startsWith(root + "/") || (directory && path === root)))
        throw new Error("Expected a path inside the workspace")
    let current = root
    for (const part of path.slice(root.length + 1).split("/")) {
        current += "/" + part
        const entry = lstatSync(current, { throwIfNoEntry: false })
        if (!entry) break
        const regular = entry.isFile() && entry.nlink === 1 && entry.size <= limit
        if ((directory || current !== path) ? !entry.isDirectory() : !regular)
            throw new Error("Expected a regular workspace file within 1 MiB")
    }
    return path
}

// One outstanding command on the supervisor-owned stream. An incomplete
// reply cannot be consumed by another request or retried as a local command.
function channel(fd) {
    if (!Number.isInteger(fd) || fd < 3) throw new Error("Missing shell supervisor")
    let ready = true
    return packet => {
        if (!ready) throw new Error("Shell channel stopped")
        ready = false
        const body = Buffer.from(JSON.stringify(packet) + "\n")
        if (body.length > limit) throw new Error("Oversized command")
        for (let pos = 0; pos < body.length;) {
            const n = writeSync(fd, body, pos, body.length - pos)
            if (!n) throw new Error("Shell supervisor disconnected")
            pos += n
        }
        const reply = Buffer.alloc(limit)
        let end = 0
        while (end < limit) {
            const n = readSync(fd, reply, end, limit - end, null)
            if (!n) break
            const newline = reply.subarray(end, end + n).indexOf(10)
            end += n
            if (newline < 0) continue
            if (newline !== n - 1) break
            const value = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(reply.subarray(0, end)))
            if (Object.keys(value).length !== 3 || typeof value.output !== "string"
                || typeof value.exception_info !== "string" || !Number.isInteger(value.returncode)
                || (value.returncode === 0 && value.exception_info)) break
            ready = true
            return value
        }
        throw new Error("Invalid shell supervisor reply")
    }
}

export default function daily(pi) {
    const root = process.cwd()
    const send = channel(Number(process.env.MU_PI_FD))
    delete process.env.MU_PI_FD
    const operations = {
        access: path => access(project(root, path)),
        readFile: path => readFile(project(root, path)),
        mkdir: path => mkdir(project(root, path, true), { recursive: true }),
        writeFile: (path, data) => {
            if (Buffer.byteLength(data) > limit) throw new Error("File exceeds 1 MiB")
            return writeFile(project(root, path), data)
        }
    }
    for (const factory of [createReadToolDefinition, createEditToolDefinition, createWriteToolDefinition])
        pi.registerTool({ ...factory(root, { operations }), executionMode: "sequential" })

    pi.registerTool({
        ...createBashToolDefinition(root, { operations: {} }), executionMode: "sequential",
        async execute(id, input, signal, update, ctx) {
            const operations = {
                async exec(command, cwd, options) {
                    if (signal?.aborted) throw new Error("aborted")
                    if (cwd !== root || command !== input.command) throw new Error("Changed shell proposal")
                    const result = send({ command, tool_call_id: id, timeout: options.timeout })
                    options.onData(Buffer.from(result.output))
                    if (result.exception_info) throw new Error(result.exception_info)
                    return { exitCode: result.returncode }
                }
            }
            return createBashToolDefinition(root, { operations }).execute(id, input, signal, update, ctx)
        }
    })
}
