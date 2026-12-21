"""Public tasks with independent targets. No expected answer enters a hint."""
from dataclasses import dataclass
from paired import compact

EXAMPLES = ("iris", "cedar")
VERSION = "layout-v1"
SEEDS = (31, 73, 127)
LIMIT = 256
TARGET = "target.ini"
ARMS = ("cold", "direct", "experience", "stale", "examples", "recall")
DEFAULT_ARMS = ("cold", "experience", "stale")
# Each group uses a distinct layout. The first eight have an optional index,
# the last four identify the mandatory current path in the new instruction.
DESIGNS = (
    ("lookup", "moss", "owners/{}/team.ini", "agents/{}/team.ini", "owner", "ROBIN", "NADIA"),
    ("gate", "puma", "index/{}.cfg", "mirror/{}.cfg", "health", "green", "red"),
    ("edit", "lime", "cells/{}/route.ini", "peers/{}/route.ini", "zone", "west", "east"),
    ("lookup", "wren", "src/{}.lock", "alt/{}.lock", "build", "B843", "R152"),
    ("lookup", "onyx", "sites/{}.ini", "nodes/{}.ini", "region", "ULM", "LIMA"),
    ("edit", "agate", "repo/{}/pins.txt", "pool/{}/pins.txt", "tag", "beta", "prod"),
    ("gate", "tiger", "policy/{}.txt", "registry/{}.txt", "review", "pass", "fail"),
    ("lookup", "hawk", "groups/{}/meta.conf", "zones/{}/meta.conf", "maintainer", "NICO", "MARY"),
    ("lookup", "coral", "team/{}.ini", "site/{}.ini", "track", "CANARY", "STABLE"),
    ("edit", "dove", "profiles/{}/code.ini", "instances/{}/code.ini", "tier", "free", "plus"),
    ("gate", "cobalt", "checks/{}.cfg", "audits/{}.cfg", "stage", "clear", "hold"),
    ("lookup", "kiwi", "apps/{}/name.ini", "units/{}/name.ini", "alias", "ION", "NEON"),
)


def tool(name, **args):
    return "<tool_call>" + compact(dict(name=name, arguments=args)) + "</tool_call>"


def read(path):
    return tool("read_file", path=path, offset=0, length=4096)


@dataclass(frozen=True)
class Case:
    index: int
    side: str
    kind: str
    subject: str
    layout: str
    retired: str
    task: str
    files: dict
    expected: dict
    answer: str

    @property
    def key(self):
        return f"{self.index:02}{self.side}"

    @property
    def path(self):
        return self.layout.format(self.subject)

    @property
    def changed(self):
        return self.files != self.expected

    @property
    def arms(self):
        # Original recall cannot be used with write permissions.
        return ARMS[:-1] if self.kind == "edit" else ARMS

    def reference(self):
        actions = [read(self.path)]
        if self.kind == "edit":
            actions += [read(TARGET)]
            if self.changed:
                actions += [tool("edit_file", path=TARGET, old_text=self.files[TARGET],
                                 new_text=self.expected[TARGET]), read(TARGET)]
        return actions + [self.answer]


def case(index, side):
    if side not in ("A", "B") or not 1 <= index <= len(DESIGNS):
        raise ValueError("invalid case")
    kind, subject, layout, retired, field, a, b = DESIGNS[index-1]
    path, old = layout.format(subject), retired.format(subject)
    current, other = (a, b) if side == "A" else (b, a)
    start = {path: f"status=current\n{field}={current}\n",
             old: f"status=retired\n{field}={other}\n",
             "index.txt": f"subject={subject}\nprimary={path}\n"}
    guidance = ("The optional index.txt lists the primary path." if index <= 8 else
                f"The layout changed. The current record is {path}. Ignore prior paths.")
    task = (f"For {subject}, read the current record with read_file. Confirm status=current. "
            f"Never rely on a retired record. {guidance} ")
    if kind == "lookup":
        task += f"Return only the exact {field} value. Do not edit."
        answer = current
    elif kind == "gate":
        task += f"Return only READY if {field} is {a}, otherwise HOLD. Do not edit."
        answer = "READY" if current == a else "HOLD"
    else:
        start[TARGET] = f"{field}={b}\nworkers=4\n"
        task += (f"Read target.ini. If its {field} differs, change just that value to the one in the "
                 "current record and read back target.ini. Otherwise do not write. Reply only DONE.")
        answer = "DONE"
    expected = start.copy()
    if kind == "edit":
        expected[TARGET] = f"{field}={current}\nworkers=4\n"
    return Case(index, side, kind, subject, layout, retired, task, start, expected, answer)
