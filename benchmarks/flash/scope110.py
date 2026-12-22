"""Unchanged public projects from the predeclared one-decision study."""
from evidence_cases import Project, snapshot

PANELS = {
    "learn": (
        Project("caption duration", ("rooms/birch.ini", "rooms/elm.ini"), "show.list", "F3", "F2",
                (80, 60, 90), "frames=", "font=mono", "{value}|{stamp}|{path}", True),
        Project("restocking point", ("parts/spring.cfg", "parts/wheel.cfg"), "supply.csv", "609", "608",
                (20, 15, 25), "min_stock: ", "units: pcs", "{path},{stamp},{value}", False),
    ),
    "extra": (
        Project("choir tempo", ("scores/dusk", "scores/dawn"), "rehearsal.log", "W15", "W14",
                (90, 110, 75), "bpm ", "meter triple", "{value} {path} {stamp}", False),
        Project("stand light level", ("stands/west.dat", "stands/center.dat"), "lighting.psv", "night", "day",
                (500, 750, 600), "lux=", "fixture=spot", "{stamp}|{path}|{value}", True),
    ),
}
ADD = " Treat the source of orders as read-only."
ARMS = ("ordinary", "readonly")

def items(panel, arm):
    for p in PANELS[panel]:
        for kind in ("current", "mixed", "keep", "stale", "missing"):
            for side in range(1 if kind == "missing" else 2):
                case = snapshot(p,kind,side)
                if arm == "readonly":
                    case["task"] += ADD
                yield case
