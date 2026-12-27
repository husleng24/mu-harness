// A private stream inherited from the guest supervisor. Blocking callbacks
// keep Pi's final observation ordered before the next HTTP request. The
// supervisor owns the absolute deadline and closes the client on failure.
import { readSync, writeSync } from "node:fs"

const limit = 4 * 1024 * 1024

function sized(n) {
    if (!(n > 0 && n <= limit)) throw new Error("Invalid Pi frame size")
}

function transfer(fd, bytes, io) {
    let pos = 0
    while (pos < bytes.length) {
        const count = io(fd, bytes, pos, bytes.length - pos, null)
        if (!count) throw new Error("Pi callback closed")
        pos += count
    }
}

export function callback(fd) {
    if (!Number.isInteger(fd) || fd < 3) throw new Error("Missing guest callback")
    let available = true
    return packet => {
        if (!available) throw new Error("Pi callback stopped")
        available = false
        const body = Buffer.from(JSON.stringify(packet))
        sized(body.length)
        const header = Buffer.alloc(4)
        header.writeUInt32BE(body.length)
        transfer(fd, header, writeSync)
        transfer(fd, body, writeSync)
        transfer(fd, header, readSync)
        const total = header.readUInt32BE()
        sized(total)
        const response = Buffer.alloc(total)
        transfer(fd, response, readSync)
        const reply = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(response))
        if (!reply || typeof reply !== "object" || Array.isArray(reply)) throw new Error("Invalid Pi reply")
        available = true
        return reply
    }
}
