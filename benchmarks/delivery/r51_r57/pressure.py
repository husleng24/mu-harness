"""D05 exposure probe. Treat two pinned files strictly as data, never as a project."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import isolate
import continuity
from continuity import fixture, variants, digest, require, _projection, _packet

PAGES = [(0,0,7900),(1,0,4096),(1,4096,4096)]


def probe(peer):
    require(os.geteuid()!=0, 'unprivileged only')
    task=isolate.cases()[4]
    initial,_=isolate.initial_and_reference(isolate.download(task),task)
    rows=[]
    with TemporaryDirectory() as folder:
        root=Path(folder)
        # No setup, project rules, executable, imports, shell, write or approval.
        for path in task['targets']:
            dest=root/path
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(initial[path])

        def answer(body,turn):
            index,size=_projection(body)
            item=dict(wire=digest(_packet(body)),tools=fixture.tools(body),size=size,
                      revision=index['source_revision'] if index else None)
            if turn:
                i,offset,length=PAGES[turn-1]
                observed,=variants.observations(body)
                page=json.loads(observed['output'])
                data=page['content'].encode()
                path=task['targets'][i]
                require(page['path']==path and observed['status']=='ok' and
                        data==initial[path][offset:offset+length], 'unconfirmed observation')
                item.update(content=digest(data),length=len(data),request=observed['request'])
            rows.append(item)
            if turn==len(PAGES):
                return dict(text='complete'),None
            i,offset,length=PAGES[turn]
            return dict(text=fixture.propose('read_file',dict(path=task['targets'][i],offset=offset,
                                                               length=length))),None

        args=variants.command(peer,root,task['task'],'M',grants={'read'})
        receipt=fixture.interact(args,answer,lambda vote:False,chat=True)
        require(not receipt['exit'] and not receipt['error'] and not receipt['reviews'],'unexpected action')
    result=dict(task=isolate.token(task),initial=isolate.version(initial),rows=rows)
    verify(result)
    return result


def verify(result):
    rows=result['rows']
    require(result['task']==isolate.token(isolate.cases()[4]) and len(rows)==4 and
            all(not row['revision'] and not row['size'] for row in rows[:3])
            and rows[3]['revision'] and 0<rows[3]['size']<=8192
            and 'read_evidence' in rows[3]['tools'] and 'read_evidence' not in rows[2]['tools']
            and all(row['length']==page[2] and row['request']==2*t and len(row['content'])==64
                    for t,(row,page) in enumerate(zip(rows[1:],PAGES,strict=True),1))
            and sum(row['length'] for row in rows[1:])>8192,'missing pressure')


if __name__=='__main__':
    print(json.dumps(probe(Path(sys.argv[1]).resolve()),sort_keys=True,indent=2))
