#!/usr/bin/env python3
"""Prepare a real committed base, including dirty and staged local changes."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile


def git(where,*args):
    return subprocess.check_output(['git','-C',str(where),*args], env={
        'PATH':'/usr/bin:/bin', 'LC_ALL':'C','HOME':str(where.parent)
    }).decode().strip()


def repository(root):
    main, area = root/'repo', root/'trees'
    main.mkdir()
    area.mkdir(mode=0o700)
    git(main,'init','-q')
    git(main,'config','user.name','offline')
    git(main,'config','user.email','offline@example.invalid')
    for name, text in [('shared file','base'),('answer','before'),('reference','before'),
                       ('staged','clean'),('.gitignore','ignored\n')]:
        (main/name).write_text(text)
    git(main,'add','.')
    git(main,'commit','-qm','base')
    (main/'shared file').write_text('my draft')
    (main/'staged').write_text('local stage')
    git(main,'add','staged')
    (main/'untracked').write_text('unsaved')
    return main,area


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix="mu-trees-") as tmp:
        root = Path(tmp).resolve()
        main, area = repository(root)
        base = git(main,'rev-parse','HEAD')
        other = root/'other'
        other.mkdir(mode=0o700)
        subprocess.run([sys.argv[1], main,area,base,other],check=True,cwd=root)
        assert git(main,'rev-parse','HEAD') == base
        assert git(main,'show',':staged') == 'local stage'
        assert git(main,'show',':answer') == 'before'
        assert (main/'staged').read_text() == 'local stage'
        assert (main/'untracked').read_text() == 'unsaved'
        assert (main/'answer').read_text() == 'after'
        assert (main/'shared file').read_text() == 'merged'
        assert (main/'added').read_text() == 'new'
        assert (area/'mu-trees.json').stat().st_mode & 0o077 == 0
        assert git(main,'worktree','list','--porcelain').count('worktree ') == 2
    print("worktrees passed")
