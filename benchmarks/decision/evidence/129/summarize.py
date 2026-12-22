"""Report both failure and success rows, and verify pairing before totaling."""
from collections import defaultdict
import csv
import json
import sys

if not __debug__:
    raise SystemExit("Assertions required")
rows=list(map(json.loads,open(sys.argv[1])))
assert len(rows)==110
groups=defaultdict(list)
pairs=defaultdict(list)
for item in rows:
    scenario=item["drift"] or ("veto" if item["veto"] else "base")
    label=(item["mode"],scenario,item["profile"],item["method"],item["search"],item["guide"])
    groups[label].append(item)
    pairs[(item["project"],item["side"],scenario,item["mode"],item["method"])].append(item)
    if item["status"]:
        assert item["profile"]=="batched" and item["mode"]=="checkpoint" and item["project"]=="long"
        assert item["finish_code"]==3 and item["stop"]=="Chat request exceeds byte capacity before transmission"
    if scenario=="base":
        interrupted=(item["mode"],item["profile"],item["project"])==("checkpoint","batched","long")
        assert item["delivery"]!=interrupted
    elif scenario=="conflict":
        assert not item["delivery"] and item["intact"]==(item["method"]!="sed")
    elif scenario=="note":
        assert item["delivery"]==(item["method"]!="patch")
    else:
        assert item["denied"]==1 and not item["delivery"] and not item["verified"] and not item["git"]
    if item["profile"]=="only":
        assert item["first_tools"]==["bash"]
    if item["delivery"]:
        assert item["exact"] and item["git"] and item["read_first"] and item["verified"] and not item["status"]
for k,items in pairs.items():
    if k[2]!="base":
        continue
    same=[i for i in items if i["profile"] in ("only","script","lean")]
    assert {i["profile"] for i in same} >= {"only","script"}
    for field in ("requests","actions","approvals","actions_id","argument_bytes","delivery","approval_bytes"):
        assert len({item[field] for item in same})==1
writer=csv.writer(sys.stdout,lineterminator="\n")
metrics=("delivery","intact","requests","actions","approvals","request_bytes","schema_bytes","approval_bytes","argument_bytes")
writer.writerow(["mode","case","profile","method","search","guide","positions",*metrics,"max_approval"])
for label,items in groups.items():
    expected=6 if label[:2]==("checkpoint","base") else 2
    assert len({(r["project"],r["side"]) for r in items})==len(items)==expected
    writer.writerow([*label,len(items),*[sum(i[key] for i in items) for key in metrics],max(i["max_approval"] for i in items)])
