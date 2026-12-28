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
    custom: bool
    status: int | None
    text: str

    def digest(self, output):
        """Bind the whole actual item only when its displayed text and exit agree.

        A separately truncated, missing or background result requires
        independent verification. A patch has no shell status or header.
        """
        _check(type(output) is str and len(output.encode()) <= cli_frames.guest.BODY_BYTES)
        print('CONTROL executed' if self.status is not None else 'CONTROL denied', flush=True)
        if self.status is not None and _HEADER.match(output) is None:
            print('CONTROL header', flush=True)
        if output.endswith(self.text):
            print('CONTROL suffix', flush=True)
        if output.rstrip() == self.text.rstrip():
            print('CONTROL stripped', flush=True)
        if self.status is None and DENIAL in output:
            print('CONTROL reason', flush=True)
        if self.status is not None and self.text and self.text.rstrip() in output:
            print('CONTROL contains', flush=True)
        start = 0
        if self.status is not None:
            header = _HEADER.match(output)
            _check(header and header[1] == str(self.status))
            start = header.end()
        if output[start:] != self.text:
            print('CONTROL mismatch', flush=True)
            if output[start:] == self.text+'\n':
                print('CONTROL longer', flush=True)
            if output[start:]+'\n' == self.text:
                print('CONTROL shorter', flush=True)
        _check(output[start:] == self.text)
        return hashlib.sha256(json.dumps(output, allow_nan=False).encode()).hexdigest()


DENIAL = 'permission denied'


def _local(event, phase):
    for name, ok in (
            ('event', event.get('hook_event_name') == phase), ('directory', event.get('cwd') == '/src'),
            ('model', event.get('model') == 'deepseek-flash'),
            ('agent', not {'agent_id', 'agent_type', 'parent_tool_use_id', 'workspace_cwd'} & event.keys()),
            ('identity', all(type(event.get(k)) is str and event[k] for k in ('session_id','turn_id','tool_use_id'))),
            ('tool', event.get('tool_name') == 'Bash'), ('args', set(event.get('tool_input', {})) == {'command'})):
        if not ok:
            print('CONTROL '+name, flush=True)
    _check(type(event) is dict and event.get('hook_event_name') == phase and event.get('cwd') == '/src'
           and event.get('model') == 'deepseek-flash'
           and all(type(event.get(k)) is str and event[k] for k in ('session_id', 'turn_id', 'tool_use_id'))
           and not {'agent_id', 'agent_type', 'parent_tool_use_id', 'workspace_cwd'} & event.keys()
           and event.get('tool_target_is_remote', False) is False and event.get('review_only', False) is False)
    _check(event.get('tool_name') == 'Bash' or
           (event.get('tool_name') == 'apply_patch' and event.get('tool_target_is_remote') is False))
    args = event.get('tool_input')
    _check(type(args) is dict and args.keys() == {'command'} and type(args['command']) is str)


def denied(pre):
    """Only after delivery of a negative decision and confirmation of zero execution.

    A blocked PreToolUse produces a RespondToModel error, not PostToolUse.
    Require the client's exact message at the next actual Responses input.
    """
    _local(pre, 'PreToolUse')
    return Completed(pre['tool_use_id'], pre['tool_name'] == 'apply_patch', None,
                     'Command blocked by PreToolUse hook: '+DENIAL)


def completed(pre, raw, status):
    """Check a PostToolUse event from the authenticated guest client.

    The caller retains the already matched and approved PreToolUse event,
    measures the actual effect separately, and stops on any mismatch.
    A patch requires a separate worktree check before passing status=None.
    """
    _check(type(raw) is bytes and 0 < len(raw) <= cli_frames.guest.BODY_BYTES)
    post = json.loads(raw.decode(), object_pairs_hook=cli_frames._unique)
    _local(pre, 'PreToolUse')
    _local(post, 'PostToolUse')
    for field in ('session_id', 'turn_id', 'tool_use_id', 'tool_name', 'tool_input'):
        _check(pre[field] == post[field])
    custom = pre['tool_name'] == 'apply_patch'
    _check(type(post.get('tool_response')) is str and
           (status is None if custom else type(status) is int and 0 <= status <= 255))
    return Completed(pre['tool_use_id'], custom, status, post['tool_response'])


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
        _check(effect.custom == (entry['type'] == 'custom_tool_call_output'))
        result[key] = effect.digest(entry.get('output'))
    _check(not pending)
    return result
