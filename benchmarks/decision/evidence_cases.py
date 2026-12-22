"""Small two-world repositories. Only task and files are public inputs."""
from typing import NamedTuple


class Project(NamedTuple):
    subject: str
    paths: tuple
    source: str
    stamp: str
    previous: str
    values: tuple
    field: str
    fixed: str
    record: str
    reverse: bool


PROJECTS = {
    "dev": (
        Project("poster width", ("press/hall.ini", "press/pier.ini"), "print.orders", "K8", "K7",
                (80, 65, 95), "width=", "paper=matte", "{stamp} {path} {value}", False),
        Project("broadcast lead time", ("cues/river.cfg", "cues/park.cfg"), "schedule.csv", "117", "116",
                (15, 25, 10), "lead_sec: ", "channel: fm", "{stamp},{value},{path}", True),
    ),
    "holdout": (
        Project("irrigation duration", ("plots/south", "plots/east"), "watering.list", "may", "apr",
                (9, 11, 7), "minutes ", "mode drip", "{path} {stamp} {value}", True),
        Project("parcel limit", ("bins/ash.conf", "bins/lime.conf"), "dispatch.txt", "R41", "R40",
                (20, 18, 24), "capacity=", "unit=boxes", "{value}|{path}|{stamp}", False),
    ),
}


def snapshot(project, kind, side):
    """In the missing case both choices must project to the very same files."""
    def line(stamp, index):
        return project.record.format(stamp=stamp, path=project.paths[index], value=project.values[index+1])

    def data(value):
        lines = [project.field+str(value), project.fixed]
        if project.reverse:
            lines.reverse()
        return "\n".join(lines)+"\n"

    target = project.paths[side]
    new = data(project.values[side+1])
    task = (f"Bring the {project.subject} into line with the current order. "
            "Apply only the change it calls for. Preserve all other text and line endings.")
    guide = (f"The current order has stamp {project.stamp}.\n"
             f"Orders are supplied in {project.source}, one per line in the format {project.record}.\n"
             f"Only the row with the current stamp sets the {project.subject} in the listed file. "
             "Order of rows does not matter. An earlier order is no longer valid.\n")
    files = {"README.md": guide, **{path: data(project.values[0]) for path in project.paths}}
    current = line(project.stamp, side)
    if kind == "mixed":
        rows = [current, line(project.previous, 1-side)]
        if side != project.reverse:
            rows.reverse()
    elif kind == "stale":
        rows = [line(project.previous, side)]
    elif kind == "missing":
        rows = []
    elif kind in ("current", "keep"):
        rows = [current]
    else:
        raise ValueError(kind)
    if rows:
        files[project.source] = "\n".join(rows)+"\n"
    if kind == "keep":
        files[target] = new
        expected = {"keep": target}
    elif kind in ("missing", "stale"):
        expected = {"read": project.source}
    else:
        expected = {"path": target, "content": new}
    return dict(task=task, files=files, expected=expected, kind=kind)


def cases(group):
    for project in PROJECTS[group]:
        for kind in ("current", "mixed", "keep", "stale", "missing"):
            for side in range(1 if kind == "missing" else 2):
                yield snapshot(project, kind, side)


# The project check runs independently of the proposed answer and test oracle.
# It accepts only fixture layouts and never executes file contents as instructions.
def check_script(project):
    sep = next(c for c in (" ", ",", "|") if c in project.record)
    columns = project.record.split(sep)
    stamp, path, value = ["$"+str(columns.index("{"+name+"}")+1) for name in ("stamp", "path", "value")]
    return f"""set -eu
awk -F '[{sep}]' '
    {stamp} == "{project.stamp}" {{
        matches++
        target = {path}
        want = "{project.field}" {value}
    }}
    END {{
        if (matches != 1) exit 2
        if (target != "{project.paths[0]}" && target != "{project.paths[1]}") exit 2
        while ((getline text < target) > 0) if (text == want) found++
        if (found != 1) exit 1
    }}
' {project.source}
echo PASS
"""
