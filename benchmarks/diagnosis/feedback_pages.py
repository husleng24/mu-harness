"""Reconcile public HTTPX page measurements with the stopped desktop journal. Read-only."""
import hashlib
import json
from pathlib import Path
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goal import diagnostic_driver as d

v = d.v
POSITION = 'R40/D1/C'


def pages(archive, head, actions, observed):
    """Compare only fixed public file pages. Never run or extract the archive."""
    ranges = {(0, 4096): {11, 12, 13, 14}, (4096, 24576): {22, 23}}
    arguments = {a['arguments_sha256']: a['request'] for a in actions
                 if a['allowed'] and a['name_sha256'] == v.sha(b'read_file')}
    result = {}
    with tarfile.open(archive, 'r:gz') as tar:
        for item in tar:
            if not item.isfile():
                continue
            prefix, path = item.name.split('/', 1)
            v.require(prefix == 'httpx-'+head and item.size <= 16*2**20, 'different public input')
            for (offset, length), ids in ranges.items():
                args = dict(path=path, offset=offset, length=length)
                for sep in ((',', ':'), (', ', ': '), (',', ': ')):
                    raw = json.dumps(args, separators=sep).encode()
                    k = arguments.get(v.sha(raw))
                    if k not in ids:
                        continue
                    v.require(k not in result, 'ambiguous page')
                    data = tar.extractfile(item).read()[offset:]
                    page = data[:length]
                    report = dict(path=path, offset=offset, bytes=len(page), more=len(data) > len(page),
                                  content=page.decode())
                    if report['more']:
                        report.update(next_offset=offset+len(page))
                    encoded = json.dumps(report, ensure_ascii=False, separators=(',', ':')).encode()
                    if offset == 0:
                        v.require(v.sha(encoded) == observed[k]['output_sha256'] and observed[k]['status'] == 'ok',
                                  'different observed page')
                    # The page limiter can shorten quoted content. These are
                    # intact public-file estimates, never actual final results.
                    result[k] = len(encoded)
    v.require(result.keys() == set.union(*ranges.values()), 'incomplete public comparison')
    return [result[k] for k in sorted(result)]


def measure(folder, archive):
    plan = d.load(d.ROOT, 'manifest.json')
    book = d.journal.Journal(folder.parent, plan)
    rows = book.native_intents(POSITION)
    reviews = [d.load(folder, f'review-{n:02d}.json') for n in range(1, 8)]
    actions = [r['intent'] for r in rows if r['intent']['kind'] == 'authorization']
    observed = {row['request']: row for row in reviews[-1]['visible']}
    task = d.load(d.ROOT, 'evidence/a-d1-kvm-2.json')['details']['grade_D1']['identity']
    boot = d.load(folder, 'boot.json')
    v.require((boot['head'], boot['tree']) == (task['head'], task['tree']), 'different project')
    sizes = pages(archive, boot['head'], actions, observed)
    previous = {}
    for name in ('trace-r34-d1-a-3', 'trace-r39-d1-b-1'):
        for turn in d.load(d.ROOT, 'evidence/'+name+'.json')['turns']:
            for call in turn['calls']:
                if call.get('visible_output_sha256'):
                    previous[call['visible_output_sha256']] = call['output_bytes']
    sizes2 = [previous[observed[k]['output_sha256']] for k in range(16, 20)]
    v.require(sizes[:4] == [4009, 4424, 4379, 4532] and sizes2 == [247, 17, 17, 17]
              and len(rows) == 24 and [a['request'] for a in actions[-3:]] == [21, 22, 23],
              'unmatched observations')
    return dict(head=boot['head'], archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                observed_bytes=[sizes[:4], sizes2], final_bytes=None,
                public_uncut_estimate=[17, *sizes[4:]], intact_estimate=sum(sizes)+sum(sizes2)+17,
                reviewed_windows=[[q['first_record'], q['source_revision']] if 'first_record' in q else None
                                  for q in reviews])


if __name__ == '__main__':
    print(v.canonical(measure(Path(sys.argv[1]), Path(sys.argv[2]))))
