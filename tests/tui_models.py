#!/usr/bin/env python3
"""No credential or network access: model and effort selection in the real TTY."""
import json
import sys
import tempfile
from pathlib import Path
sys.dont_write_bytecode = True
from tui_pty import Terminal
from tui_layout import frame
from tui_session import composer

UP, DOWN, RIGHT, LEFT = b'\x1b[A', b'\x1b[B', b'\x1b[C', b'\x1b[D'


def codex(root, multiple):
    term = Terminal(root, arguments=[], dimensions=(24, 80))
    saved = root / '.mu' / 'settings.json'
    try:
        def show(*parts):
            # A single PTY read can stop midway through a modal repaint.
            return frame(term, 24, 80, lambda s: all(part in s for part in parts))

        term.send(b'/thinking\r'); show('Choose a model with /model first')
        term.send(b'/mo\t'); show('Command completed')
        term.send(b'\r')
        page = show('▸ gpt-6.3-astra', 'Esc cancel')
        assert '─ Model   ' in page and 'codex' in page and 'gpt-6-astra' in page and 'Esc' in page
        assert 'Current' not in page and not saved.exists()
        if multiple:
            assert '[codex]  anthropic' in page, page
            term.send(RIGHT); show('codex  [anthropic]')
            term.send(LEFT); show('[codex]  anthropic')
        term.send(DOWN + b'\r')
        page = show('Thinking   gpt-6.2-sol', 'Enter apply')
        assert '▸ default' in page and 'medium' in page and 'xhigh' in page and 'max' in page
        assert 'ultra' not in page and 'persistent' not in page
        term.send(DOWN + b'\x1b'); show('Selection cancelled')
        term.send(b'/status\r'); page = show('Session settings')
        assert 'not selected' in page and 'Read/send: this process' in page
        term.send(b'/model\r\r'); show('Thinking   gpt-6.3-astra')
        term.send(UP); show('▸ max')
        term.send(b'\x1b[200~\r/quit\r\x1b[201~'); show('Paste rejected')
        term.send(b'\r'); page = show('Thinking: max', 'Model selected for this process')
        assert 'gpt-6.3-astra' in page.splitlines()[0] and 'max' in page.splitlines()[0] and not saved.exists()
        assert 'Ctx 0 used   ~272000 left   In 0   Out 0' in page.splitlines()[-2], page
        term.send(b'/thi\t\r'); page = show('▸ max', 'Enter apply')
        assert '*▸ max' in page and 'Current' in page
        term.send(UP); page = show('▸ xhigh', '*  max')
        assert '*  max' in page
        term.send(b'\r'); show('Thinking: xhigh')
        term.send(b'/settings save\r'); show('Settings saved:')
        assert json.loads(saved.read_text())['effort'] == 'xhigh'
        term.send(b'/model\r'); show('*▸ gpt-6.3-astra')
        term.send(b'\r'); show('Thinking   gpt-6.3-astra', '*▸ xhigh')
        term.send(DOWN + b'\x1b'); show('Selection cancelled', 'Thinking: xhigh')
        if multiple:
            term.send(b'/model\r' + RIGHT); show('[anthropic]')
            term.send(b'\x1b'); show('Selection cancelled', 'Thinking: xhigh', 'Read/send: this process')
        term.send(b'/model\r' + UP + b'\r'); frame(term, 24, 80, lambda s: composer(s)[1] == ['/model codex'])
        term.send(b'my-custom-id\r'); show('codex / my-custom-id', 'Ctx 0 used   ? left')
        term.send(b'draft\x16\r')
        page = show('PNG input not confirmed for this model')
        assert composer(page)[1] == ['draft']
        term.send(b'\x15')
        term.send(b'/thinking\r'); show('Provider default only')
        term.send(b'/model codex ' + b'x' * 127 + b'\r/model\r')
        page = show('*▸ xxxx', 'Esc cancel')
        assert 'Everyday coding' in page and 'Type a model ID' in page, page
        term.send(b'\r/status\r'); page = show('Session settings', 'Effective configuration')
        assert page.replace('\n   ', '').count('x' * 127) == 1, page
        term.send(b'/model codex gpt-5.5\r/thinking\r'); page = show('Thinking   gpt-5.5', 'Enter apply')
        assert 'max' not in page and 'xhigh' in page
        term.send(b'\x03/thinking max\r'); show('Unsupported thinking level')
        term.send(b'/thinking high\r'); show('Thinking: high')
        term.send(b'/thinking default\r'); show('Thinking: default')
        if multiple:
            term.send(b'/model\r' + RIGHT + b'\r'); page = show('anthropic / claude-sonnet-4-6', 'Model selected for this process')
            assert 'Read/send: not allowed' in page
        assert b'RUNNING' not in term.data and not (root / '.mu' / '.lock').exists()
        term.send(b'/quit\r'); term.finish()
    finally:
        term.close()
    for args, expected in [([], 'xhigh'), (['--model', 'gpt-6-astra'], 'default'),
                           (['--reasoning-effort', 'medium'], 'medium')]:
        term = Terminal(root, arguments=args)
        try:
            term.wait(('Thinking: ' + expected).encode())
            term.send(b'\x04'); term.finish()
        finally:
            term.close()
    term = Terminal(root, arguments=['--model', 'gpt-5.5', '--reasoning-effort', 'max'], ready=False)
    try:
        term.finish(1, initialized=False)
        assert b'Unsupported --reasoning-effort' in term.data and b'RUNNING' not in term.data
    finally:
        term.close()
    assert json.loads(saved.read_text())['effort'] == 'xhigh'
    for model in ('claude-sonnet-4-6', 'x' * 127):
        term = Terminal(root, arguments=['--model', model], dimensions=(10, 40), no_color=True)
        try:
            page = frame(term, 10, 40, lambda s: 'Enter send' in s and 'Ctx 0 used   ? left' in s)
            title = page.splitlines()[0]
            assert model[:17] in title and 'default' in title, page
            assert ('…' in title) == (len(model) == 127)
            term.send(b'\x04'); term.finish()
        finally:
            term.close()


def deepseek(root):
    term = Terminal(root, arguments=['--provider', 'deepseek'], dimensions=(10, 40), no_color=True)
    try:
        term.send(b'/model\r')
        frame(term, 10, 40, lambda s: '─ Model   ' in s and '▸ deepseek-flash' in s)
        term.send(b'\r')
        page = frame(term, 10, 40, lambda s: '▸ default' in s and 'Default = provider choice' in s and 'Esc' in s)
        assert 'Thinking' in page and 'none' in page and 'Esc' in page
        term.send(UP)
        frame(term, 10, 40, lambda s: '▸ max' in s)
        mark = len(term.data)
        term.resize(24, 80); term.wait(b'\x1b[2J', mark)
        page = frame(term, 24, 80, lambda s: '▸ max' in s and 'Enter apply' in s)
        assert 'none' in page and 'xhigh' not in page and 'medium' not in page
        term.send(b'\r'); term.wait(b'Thinking: max'); term.wait(b'Ctx 0 used   ~1000000 left')
        term.wait(b'Ready to start')
        term.send(b'/thinking none\r'); term.wait(b'Thinking: none')
        term.send(b'/thinking medium\r'); term.wait(b'Unsupported thinking level')
        term.send(b'/settings save\r'); term.wait(b'Settings saved:')
        data = json.loads((root / '.mu' / 'settings.json').read_text())
        assert data['provider'] == 'deepseek' and data['effort'] == 'none'
        assert b'RUNNING' not in term.data
        term.send(b'\x04'); term.finish()
    finally:
        term.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='mu-model-picker-') as directory:
        if sys.argv[2] == 'ON':
            codex(Path(directory), sys.argv[4] == 'ON')
        if sys.argv[3] == 'ON':
            deepseek(Path(directory))
    print('tui_models: model selection, effort, cancellation, custom IDs, permissions and settings passed')
