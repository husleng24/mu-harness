"""Match completed local Codex callbacks to their subsequent Responses input."""
from dataclasses import dataclass
import hashlib
import json
import re

if __package__:
    from . import cli_frames
else:
    import cli_frames

# Codex 0.180.0 core/src/tools/context.rs: a completed exec_command hook
# omits the metadata included in response_text. Never strip a header supplied
# by the project itself. Status comes from the supervised command.
_HEADER = re.compile(r'(?:Chunk ID: [a-zA-Z0-9_-]{1,64}\n)?'
                     r'Wall time: [0-9]{1,6}\.[0-9]{4} seconds\n'
                     r'Process exited with code ([0-9]{1,3})\n'
                     r'(?:Original token count: [0-9]{1,10}\n)?Output:\n')


def _check(ok):
    if not ok:
        raise ValueError('unconfirmed Codex feedback')


@dataclass(frozen=True)
class Completed:
    """A single confirmed output. The caller owns batch membership, one use and the approval log."""
    key: str
    status: int | None
    text: str

    def digest(self, output):
        """Bind the whole actual item only when its displayed text and exit agree.

        A separately truncated, missing or background result requires
        independent verification. A patch has no shell status or header.
        """
        _check(type(output) is str and len(output.encode()) <= cli_frames.guest.BODY_BYTES)
        start = 0
        if self.status is not None:
            header = _HEADER.match(output)
            _check(header and header[1] == str(self.status))
            start = header.end()
        _check(output[start:] == self.text)
        return hashlib.sha256(json.dumps(output, allow_nan=False).encode()).hexdigest()


def completed(pre, raw, status):
    """Check a PostToolUse event from the authenticated guest client.

    The caller retains the already matched and approved PreToolUse event,
    measures the actual effect separately, and stops on any mismatch.
    A patch requires a separate worktree check before passing status=None.
    """
    _check(type(raw) is bytes and 0 < len(raw) <= cli_frames.guest.BODY_BYTES)
    post = json.loads(raw.decode(), object_pairs_hook=cli_frames._unique)
    _check(type(pre) is dict and type(post) is dict and pre.get('hook_event_name') == 'PreToolUse'
           and post.get('hook_event_name') == 'PostToolUse' and pre.get('cwd') == '/src'
           and pre.get('model') == 'deepseek-flash' and type(post.get('tool_response')) is str)
    for field in ('session_id', 'turn_id', 'tool_use_id', 'tool_name', 'model', 'cwd'):
        _check(type(pre.get(field)) is str and pre[field] and pre[field] == post.get(field))
    _check(type(pre.get('tool_input')) is dict and pre['tool_input'] == post.get('tool_input'))
    for event in pre, post:
        _check(not {'agent_id', 'agent_type', 'parent_tool_use_id', 'workspace_cwd'} & event.keys()
               and event.get('tool_target_is_remote', False) is False and event.get('review_only', False) is False)
        _check((event['tool_name'] == 'Bash' and type(status) is int and 0 <= status <= 255)
               or (event['tool_name'] == 'apply_patch' and event.get('tool_target_is_remote') is False
                   and status is None))
    return Completed(pre['tool_use_id'], status, post['tool_response'])

def observations(body, effects):
    """Match every completed event to one subsequent native tool output.

    The desktop independently checks the complete batch, proposals and
    request. This function is only for supervision of completed effects.
    """
    _check(type(body) is bytes and 0 < len(body) <= cli_frames.guest.BODY_BYTES and len(effects) <= 8)
    pending = {effect.key: effect for effect in effects}
    _check(len(pending) == len(effects))
    packet = json.loads(body.decode(), object_pairs_hook=cli_frames._unique)
    _check(type(packet) is dict and type(packet.get('input')) is list)
    result = {}
    for entry in packet['input']:
        _check(type(entry) is dict)
        if entry.get('type') not in ('custom_tool_call_output', 'function_call_output'):
            continue
        key = entry.get('call_id')
        _check(type(key) is str and key not in result)
        effect = pending.pop(key, None)
        if effect is None:
            continue
        _check((effect.status is None) == (entry['type'] == 'custom_tool_call_output'))
        result[key] = effect.digest(entry.get('output'))
    _check(not pending)
    return result
