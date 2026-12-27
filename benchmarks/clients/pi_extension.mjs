// Loaded explicitly by the pinned Pi CLI in the disposable study guest.
import {
    createReadToolDefinition as read, createWriteToolDefinition as write,
    createEditToolDefinition as edit, createBashToolDefinition as bash
} from "@earendil-works/pi-coding-agent"
import { callback } from "./pi_callback.mjs"
import { register } from "./pi_operations.mjs"

export default function extension(pi) {
    const send = callback(Number(process.env.MU_PI_FD))
    delete process.env.MU_PI_FD
    register(pi, { read, write, edit, bash }, send)
    if (send({ type: "installed" }).ok !== true) throw new Error("Pi study admission failed")
}
