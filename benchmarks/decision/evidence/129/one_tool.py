"""Change only the experimental tool listing and the now-invalid guidance in an exported copy."""
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
if (root/".git").exists() or not (root/".offline-copy").is_file():
    raise SystemExit("Use a fresh archive prepared by run.sh")

def replace(s, before, after):
    assert s.count(before) == 1, before
    return s.replace(before, after)

p = root/"adapters/tools/local_tools.c"
s = p.read_text()
s = replace(s, 'i != MU_LOCAL_EVIDENCE && enabled((mu_local_operation_t)i, scope)',
            'i == MU_LOCAL_PROCESS && enabled((mu_local_operation_t)i, scope)')
s = replace(s, 'If truncated, use read_job before the next bash.',
            'Filter large output locally. Truncated bytes may be unavailable.')
start = s.index('    /* A lookup has no public revision')
end = s.index('    for (i = 0; i < MU_LOCAL_COUNT; ++i)', start)
s = s[:start]+s[end:]
p.write_text(s)
p = root/"app/task.c"
s = p.read_text()
s = replace(s, 'and read_file.directory_rules ', 'and relevant nested AGENTS.md ')
s = replace(s, 'Use read_evidence for missing historical details.', 'Flag missing historical details as unverified.')
p.write_text(s)
