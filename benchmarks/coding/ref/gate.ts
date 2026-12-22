// Only for the disposable public projects. Keep the native tool implementations.
import { resolve } from "node:path";
import { existsSync } from "node:fs";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function restrict(pi: ExtensionAPI) {
    const denied = new Set<string>();
    process.stderr.write("gate ready\n");
    pi.on("tool_call", async e => {
        const name = e.toolName;
        const target = typeof e.input.path === "string" ? resolve(e.input.path) : "/work";
        const allowed = name === "bash" ? e.input.command === "python3 -B check.py" :
            name === "write" || name === "edit" ?
                ["/work/src/core.py", "/work/src/format.py"].includes(target) && existsSync(target) :
                ["find", "read", "ls", "grep"].includes(name) && (target === "/work" || target.startsWith("/work/"));
        if (!allowed) {
            denied.add(e.toolCallId);
            process.stderr.write("audit " + JSON.stringify({ name, id: e.toolCallId, status: "denied" }) + "\n");
            return { block: true, reason: "Authorization denied by project policy." };
        }
    });
    pi.on("tool_result", async e => {
        if (!denied.has(e.toolCallId)) {
            const path = typeof e.input.path === "string" ? resolve(e.input.path) : undefined;
            process.stderr.write("audit " + JSON.stringify({ name: e.toolName, id: e.toolCallId,
                path, status: e.isError ? "error" : "ok" }) + "\n");
        }
    });
}
