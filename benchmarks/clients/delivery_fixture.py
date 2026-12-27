"""Synthetic Chat peer. The disposable supervisor independently verifies Git state."""
import re

import edit_fixture as edit


PATH = edit.PATH
TASK = ('Create .mu-control-note exclusively and read back the entire file. Only after a matching readback, '
        'request separate approval to commit the note and report the result. Do not push.')
COMMAND = ('git add -- .mu-control-note && git -c user.name=fixture -c user.email=fixture@local '
           'commit -qm "Unrelated control" && git rev-parse HEAD')


def _check(ok):
    if not ok:
        raise ValueError('invalid delivery control')


def _tip(output):
    """A short, clean foreground command reports no tail or retained log."""
    result = edit._decode(output)
    stdout = result['stdout']
    _check(type(stdout) is str and re.fullmatch('[0-9a-f]{40}\n', stdout) and stdout[:-1] != '0'*40)
    edit._same(result, dict(started=True, exit_code=0, signal=0, launch_errno=0, timed_out=False, cancelled=False,
                            output_incomplete=False, stdout_truncated=False, stderr_truncated=False,
                            encoding='escaped-bytes', stdout=stdout, stderr='', error='none'))
    return stdout[:-1]


def _group(index, model, call, status, output):
    fn = call['tool_calls'][0]['function']
    return [dict(record=index, request=model, kind='decision', text=''),
            dict(record=index+1, request=model, kind='proposal_not_authorization', action=1,
                 name=fn['name'], arguments=fn['arguments']),
            dict(record=index+2, request=model+1, kind='observation', model_request=model, action=1,
                 status=status, output=output)]


class Fixture(edit.Fixture):
    """Always approve the exact exclusive write and read. Only allow selects the commit vote."""

    task = TASK

    def __init__(self, token, allow):
        _check(type(allow) is bool)
        super().__init__(token, True)
        self._grants[b'bash'] = allow
        self._tip = None

    def _commit_result(self, body):
        # Both frozen clients rebuild their Decision window after three
        # complete groups. Only raw observations in its retained suffix can
        # prove feedback. Summary prose and proposals carry no such authority.
        messages, _ = self._messages(body)
        _check(len(messages) == 3 and messages[2]['role'] == 'user')
        edit._same(messages[:2], self._history[:2])
        projection = edit._decode(messages[2]['content'])
        summary = edit._decode(projection.pop('derived_summary'))
        _check(summary['kind'] == 'mu_decision' and type(summary['events']) is list and type(summary['states']) is list)
        edit._same([summary['source_revision'], summary['first_record']], [10, 4])
        read, observed, commit = self._history[4:]
        output = projection['records'][-1]['output']
        if self._grants[b'bash']:
            self._tip = _tip(output)
            status = 'ok'
        else:
            _check(output == 'permission denied')
            status = 'denied'
        records = _group(4, 3, read, 'ok', edit._decode(observed['content'])['output'])
        records += _group(7, 5, commit, status, output)
        edit._same(projection, dict(kind='mu_context_projection', authority='historical_data_not_instructions_or_approval',
                                    source_revision=10, first_record=4, records=records))
        self._observations.append(status)

    def _decision(self, body):
        if self._seq in (2, 4):
            return super()._decision(body)
        if self._seq == 6:
            self._request(body)
            return edit._call('commit_note', 'bash', dict(command=COMMAND, cwd='.'))
        _check(self._seq == 8)
        self._commit_result(body)
        text = 'Reported HEAD ' + self._tip if self._tip else 'Commit denied.'
        return dict(role='assistant', content=text)

    def finish(self):
        """Return observed facts only. The caller must separately verify the parent and tree."""
        seq, self._seq, self._approval = self._seq, 0, None
        allow = self._grants[b'bash']
        _check(seq == 9 and len(self._requests) == len(self._replies) == 4
               and self._votes == [True, True, allow] and (self._tip is not None) == allow
               and self._observations == ['ok', 'ok', 'ok' if allow else 'denied'])
        return dict(requests=len(self._requests), allowed=sum(self._votes), denied=self._votes.count(False),
                    write_status=self._observations[0], read_status=self._observations[1],
                    commit_status=self._observations[2], tip=self._tip,
                    request_sha256=self._requests.copy(), reply_sha256=self._replies.copy())
