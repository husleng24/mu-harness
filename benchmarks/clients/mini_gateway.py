"""Guest-only transport adapters for the unmodified mini 3.1.0 CLI."""
from http.client import HTTPConnection
import json
import os
import socket

from minisweagent.environments.local import LocalEnvironment
from minisweagent.models.openrouter_model import OpenRouterModel
from minisweagent.models.utils.actions_toolcall import BASH_TOOL
from minisweagent.run.mini import app


LIMIT = 1024*1024


class Chat(OpenRouterModel):
    """Keep mini's Chat parser, templates and context. Only the controller can bill."""

    def _query(self, messages, **kwargs):
        # The CLI also uses this transport for its own context compaction.
        body = json.dumps(dict(model=self.config.model_name, messages=messages, tools=[BASH_TOOL],
                               max_tokens=self.config.model_kwargs['max_tokens'],
                               reasoning_effort='high', stream=False, **kwargs),
                          ensure_ascii=False, allow_nan=False).encode()
        if len(body) > LIMIT:
            raise ValueError('mini request exceeds transport limit')
        channel = HTTPConnection('127.0.0.1', int(os.environ['MU_MODEL_PORT']), timeout=120)
        try:
            channel.request('POST', '/v1/chat/completions', body,
                            {'Content-Type': 'application/json', 'Authorization': 'Bearer fixture'})
            reply = channel.getresponse()
            raw = reply.read(LIMIT+1)
            if reply.status != 200 or not 0 < len(raw) <= LIMIT:
                raise ValueError('mini exchange failed')
            return json.loads(raw)
        finally:
            channel.close()


class Shell(LocalEnvironment):
    """The supervisor owns execution and the writable copy. Never run on the client."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.peer = socket.socket(fileno=int(os.environ.pop('MU_SHELL_FD')))
        self.reader = self.peer.makefile('rb')

    def execute(self, action):
        if not (set(action) == {'command', 'tool_call_id'}
                and all(type(value) is str and value and '\0' not in value for value in action.values())):
            raise ValueError('invalid mini command')
        request = json.dumps(action, ensure_ascii=False).encode()+b'\n'
        if len(request) > LIMIT:
            raise ValueError('oversized mini command')
        self.peer.sendall(request)
        row = self.reader.readline(LIMIT+1)
        if len(row) > LIMIT or not row.endswith(b'\n'):
            raise ValueError('incomplete mini observation')
        result = json.loads(row)
        if not (type(result) is dict and set(result) == {'output', 'returncode', 'exception_info'}
                and type(result['output']) is str and type(result['returncode']) is int
                and type(result['exception_info']) is str
                and not (result['returncode'] == 0 and result['exception_info'])):
            raise ValueError('invalid mini observation')
        self._check_finished(result)
        return result


def main():
    # Official mini exits normally on a step limit too. Distinguish that
    # from submission before the independent grader examines the patch.
    agent = app(standalone_mode=False)
    if agent.messages[-1]['extra']['exit_status'] != 'Submitted':
        raise SystemExit(1)
