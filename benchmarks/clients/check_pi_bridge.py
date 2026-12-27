"""Run a real Node callback stream with synthetic Pi events and no project, model or external socket."""
import base64
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pi_bridge
import pi_session

CLIENT = r'''
import assert from "node:assert/strict"
import { callback } from "./pi_callback.mjs"
const send = callback(Number(process.env.MU_PI_FD))
const id = "n"
assert.equal(send({ type: "installed" }).ok, true)
assert.equal(send({ type: "tool_call", toolName: "edit", toolCallId: id,
    input: {path: "file", edits: [{oldText: "ab", newText: "AB"}]} }).mode, "write")
assert.equal(send({ type: "access", id }).ok, true)
const { data } = send({ type: "readFile", id })
const text = Buffer.from(data, "base64").toString()
assert.equal(text, "ab" + "\n".repeat(1048574))
assert.equal(send({ type: "writeFile", id, content: text.toUpperCase() }).ok, true)
assert.equal(send({ type: "observed", id, content: ["done"], error: false }).ok, true)
'''


def main():
    project, console = Mock(), Mock()
    text = b'ab'+b'\n'*1048574
    project.file.side_effect = [dict(ok=True), dict(data=base64.b64encode(text).decode()), dict(ok=True)]
    project.revision.return_value = '1'*64
    console.vote.return_value = b'write'
    peer = pi_session.Pi(console, project)
    local, remote = socket.socketpair()
    env = dict(PATH=os.environ['PATH'], MU_PI_FD=str(remote.fileno()))
    with local, remote, subprocess.Popen(['node', '--input-type=module', '--eval', CLIENT], cwd=HERE,
                                        pass_fds=(remote.fileno(),), env=env, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
        remote.close()
        try:
            bridge = pi_bridge.Bridge(local, peer, time.monotonic_ns()+10_000_000_000)
            bridge.handle()
            bridge.post(b'initial')
            for _ in range(5):
                bridge.handle()
            bridge.post(b'next')
            if proc.wait(timeout=3) or local.recv(1):
                raise ValueError('unexpected Node exit or extra callback')
        finally:
            if proc.poll() is None:
                proc.kill()
        project.file.assert_called_with('writeFile', 'file', text.decode().upper())
        console.vote.assert_called_once()
        console.post.assert_called_with(b'next', {'n': pi_session._digest('done')})
    print('Node/Python Pi callback, 1 MiB edit, one vote and observed feedback OK')


if __name__ == '__main__':
    main()
