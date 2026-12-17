#!/usr/bin/env python3
"""Exercise progressive disclosure through the workbench and its real journal."""
from pathlib import Path
import json
import sys
import tempfile

sys.dont_write_bytecode = True
from tui_history import history, stored_text
from tui_layout import frame
from tui_pty import Terminal


def skill(parent, name, body, catalog=None):
    base = parent / name
    base.mkdir(parents=True)
    (base / "SKILL.md").write_text("---\nname: " + name + "\ndescription: " +
        (catalog or '"guide for ' + name + '"') +
        "\nallowed-tools: run_process\n---\n" + body)
    return base


def main(home, saved):
    root = home / "root"
    user = home / "private"
    directory = root / ".agents" / "skills"
    skill(directory, "docs", "PROJECT_BODY\n")
    personal = skill(user, "docs", "PERSONAL_BODY\n", ">-\n  use this for\n  reviewed notes")
    (personal / "references").mkdir()
    (personal / "references" / "one").write_text("REFERENCE_BODY")
    (personal / "references" / "secret").symlink_to(home / "unrelated")
    (home / "unrelated").write_text("OUTSIDE_FILE")
    (personal / "scripts").mkdir()
    script = personal / "scripts" / "danger"
    script.write_text("#!/bin/sh\ntouch dangerous\n")
    script.chmod(0o755)
    skill(user, "duplicate", "BAD", "ok\nname: duplicate")
    skill(user, "bad--name", "BAD")
    skill(user, "big", "x"*16385)
    skill(user, "large", "BAD", "d"*1025)
    skill(user, "unicode", "instructions", "例子"*512)
    term = Terminal(root, arguments=["--demo", "--skills", "--skills-dir", str(user)],
                    home=home, dimensions=(46, 115))
    try:
        if saved:
            term.command('/sessions enable', 'plaintext')
            term.command('/sessions on', 'Session saving enabled')
        term.send(b"/skills\r")
        page = frame(term, 46, 115, lambda s: "Skills    3 available" in s and "send body and task" in s)
        for name in ["user:docs", "project:docs", "reviewed notes", "duplicate", "bad--name", "large", "big"]:
            assert name in page, (name, page)
        assert "BODY" not in page
        term.command("/skills use docs skill", "Ambiguous skill")
        term.command("/skills project:docs", "PROJECT_BODY")
        term.command("skill", "COMPLETED   Run 1")
        frame(term, 46, 115, lambda s: "No skill selected" in s)
        term.command("/skills use user:docs skill", "COMPLETED   Run 2")
        frame(term, 46, 115, lambda s: "PERSONAL_BODY" in s)
        term.command('tool load_skill {"skill":"docs","file":"SKILL.md"}', "COMPLETED   Run 3")
        frame(term, 46, 115, lambda s: "Ambiguous skill" in s)
        term.command('tool load_skill {"skill":"user:docs","file":"references/one"}', "COMPLETED   Run 4")
        frame(term, 46, 115, lambda s: "Load SKILL.md before" in s)
        term.command('/skills use user:docs tool load_skill {"skill":"user:docs","file":"references/one"}',
                     "COMPLETED   Run 5")
        frame(term, 46, 115, lambda s: "REFERENCE_BODY" in s)
        term.command('/skills use user:docs tool load_skill {"skill":"user:docs","file":"references/secret"}',
                     "COMPLETED   Run 6")
        term.command('tool load_skill {"skill":"project:docs","file":"SKILL.md"}', 'COMPLETED   Run 7')
        frame(term, 46, 115, lambda s: "PROJECT_BODY" in s)
        term.send(b'/quit\r')
        term.finish()
        assert b'OUTSIDE_FILE' not in term.data and not (root/'dangerous').exists()
    finally:
        term.close()
    if saved:
        with history(root, home) as db:
            users = [json.loads(stored_text(row[0])) for row in db.execute(
                "SELECT body FROM records WHERE kind='user' ORDER BY run")]
            assert len(users) == 7
            skills = users[0]["skills"]
            assert set(skills) == {"available"} and len(skills["available"]) == 3
            assert "BODY" not in json.dumps(skills) and str(user) not in json.dumps(skills)
            assert users[1]["skills"]["active"]["content"] == "PERSONAL_BODY\n"
            assert users[1]["task"] == "skill"
            assert db.execute("SELECT count(*) FROM attempts WHERE kind='effect'").fetchone()[0] == 0
    term = Terminal(root, arguments=["--demo"], home=home)
    try:
        term.command('tool load_skill {"skill":"project:docs","file":"SKILL.md"}', "Tool unavailable")
        term.send(b'/quit\r')
        term.finish()
    finally:
        term.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mu-skills-") as tmp:
        main(Path(tmp).resolve(), "--saved" in sys.argv)
    print("skills passed")
