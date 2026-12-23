"""Change declarations only in a disposable, marked source export."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
if not (root/".system-tools-export").is_file():
    raise SystemExit("Refusing to patch a non-experimental tree")
path = root/"adapters/tools/local_tools.c"
text = path.read_text()
edits = {
    'if (i != MU_LOCAL_EVIDENCE && enabled((mu_local_operation_t)i, scope))':
    'if (i != MU_LOCAL_EVIDENCE && enabled((mu_local_operation_t)i, scope) &&\n'
    '            !(scope.exec && (i == MU_LOCAL_READ || i == MU_LOCAL_WRITE || i == MU_LOCAL_EDIT)))',
    'if (hidden((mu_local_operation_t)i, scope)) {':
    'if (hidden((mu_local_operation_t)i, scope) || (scope.exec &&\n'
    '            (i == MU_LOCAL_READ || i == MU_LOCAL_WRITE || i == MU_LOCAL_EDIT))) {'
}
for old, new in edits.items():
    if text.count(old) != 1:
        raise SystemExit("Candidate source no longer matches")
    text = text.replace(old, new)
path.write_text(text)
