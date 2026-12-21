"""Audit serial readback without modifying any archived score or asking a model."""
import csv
from pathlib import Path
import sys

from . import inventory, matched, review
from .trial import require

KEY = ("panel", "model", "case", "seed", "arm")
ADDED = ("same_batch_readback", "ordered_passed")


def reconcile(file, rows):
    """Every original column must match before the supplementary comparison."""
    def key(row):
        return tuple(str(row[k]) for k in KEY)

    with file.open(newline="") as stream:
        archived = {}
        for old in csv.DictReader(stream):
            require(key(old) not in archived, "duplicate archived row")
            archived[key(old)] = old
    for row in rows:
        old = archived.pop(key(row))
        require(row.keys() - old.keys() == (set(ADDED) if row["task"] == "edit" else set()),
                "different score columns")
        for field, value in old.items():
            actual = row.get(field)
            if isinstance(actual, bool):
                actual = int(actual)
            require(value == ("" if actual is None else str(actual)), f"changed {key(row)} {field}")
        if row["task"] == "edit":
            yield dict(study=file.stem, **{k: row[k] for k in (*KEY, "files", "normal", "readback",
                                                              "passed", *ADDED)})
    require(not archived, "missing archived rows")


def compare(root, corpus):
    def revision(folder):
        return (folder / "revision.txt").read_text().strip()

    study, shared, edits = root / "study", root / "matched", root / "edits"
    yield from reconcile(study / "scores.csv", review.collect(study, revision(study), corpus))
    yield from reconcile(shared / "matched.csv", matched.summarize(shared, revision(shared)))
    yield from reconcile(edits / "edits.csv", review.edit_rows(edits, corpus, revision(edits)))


if __name__ == "__main__":
    root, source, output = map(Path, sys.argv[1:])
    report = list(compare(root, inventory.sources(source)))
    for row in report:
        if row["same_batch_readback"]:
            print(row)
    review.write_csv(output, report)
    print("Checked edit scores", len(report), "additional deliveries",
          sum(r["ordered_passed"] - r["passed"] for r in report))
