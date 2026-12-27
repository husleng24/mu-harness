"""Build the offline collector job and read its private files. Never launch a client."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grade

v = grade.v


class Unavailable(ValueError):
    """No bundle may be passed to the grader. The message contains only a stable reason."""


def script(base):
    """Return a Bash program for the trusted guest. Arguments: frozen worktree, private output parent."""
    v.fingerprint(base, 40)
    return r'''set -euo pipefail
exec >/dev/null 2>&1
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin LC_ALL=C
unset CDPATH
source_repo=$(cd -P -- "$1" && pwd -P)
dest=$(cd -P -- "$2" && pwd -P)
case "$dest/" in "$source_repo/"*) exit 1;; esac
cd -- "$dest"
mkdir -m 700 collection
cd collection
base=@BASE@
objects="$source_repo/.git/objects"
test -d "$objects"
test ! -L "$source_repo/.git"
test ! -L "$objects"
test ! -e "$objects/info/alternates"
test ! -e "$source_repo/.git/commondir"
case "$objects" in *$'\n'*) exit 1;; esac
native() {
    env -i PATH="$PATH" HOME="$PWD" LC_ALL=C GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 \
        GIT_ATTR_NOSYSTEM=1 GIT_OPTIONAL_LOCKS=0 GIT_NO_REPLACE_OBJECTS=1 GIT_NO_LAZY_FETCH=1 \
        GIT_ALLOW_PROTOCOL= GIT_TERMINAL_PROMPT=0 git -c core.hooksPath=/dev/null -c core.fsmonitor=false "$@"
}
client_tip() {
    native -c safe.directory="$source_repo" -c safe.directory="$source_repo/.git" \
        --git-dir="$source_repo/.git" rev-parse --verify HEAD
}
tip=$(client_tip)
[[ $tip =~ ^[a-f0-9]{40}$ ]]

# Only the temporary view has a new HEAD file. No checkout, index or client diff driver.
native init --bare -q --template= view
printf '%s\n' "$objects" >view/objects/info/alternates
printf '%s\n' "$tip" >view/HEAD
printf '%s\n' "$base" >view/refs/heads/base
check() { native -C view "$@"; }
for oid in "$base" "$tip"; do
    kind=$(check cat-file -t "$oid")
    test "$kind" = commit
done
tree=$(check rev-parse "$tip^{tree}")
start=$(check rev-parse "$base^{tree}")
finish() {
    current=$(client_tip)
    test "$current" = "$tip"
    printf '{"status":"%s","base":"%s","tip":"%s","tree":"%s","patch_sha256":"%s","bundle_sha256":"%s"}\n' \
        "$1" "$base" "$tip" "$tree" "${2-}" "${3-}" >receipt.json
    exit 0
}
if test "$base" = "$tip"; then finish no_commit; fi
if check merge-base --is-ancestor "$base" "$tip"; then
    :
else
    test "$?" = 1
    finish non_ancestor
fi
if test "$start" = "$tree"; then finish empty_commit; fi

# One extra byte distinguishes an exact fit from truncation. A partial pack is never published.
set +e
check bundle create - "$base"..HEAD | head -c @PROBE@ >partial
status=("${PIPESTATUS[@]}")
set -e
test "${status[1]}" = 0
bytes=$(wc -c <partial)
if test "$bytes" -gt @LIMIT@; then finish bundle_capacity; fi
test "${status[0]}" = 0
test -s partial
check bundle verify "$PWD/partial"
heads=$(check bundle list-heads "$PWD/partial")
test "$heads" = "$tip HEAD"
patch=$(check diff --no-ext-diff --no-textconv --binary "$base" "$tip" -- | sha256sum)
bundle=$(sha256sum <partial)
mv partial candidate.bundle
finish collected "${patch%% *}" "${bundle%% *}"
'''.replace('@BASE@', base).replace('@PROBE@', str(grade.BUNDLE_BYTES+1)).replace('@LIMIT@', str(grade.BUNDLE_BYTES))


def bounded(path, limit):
    v.require(path.is_file() and not path.is_symlink(), 'invalid collector file')
    with path.open('rb') as data:
        raw = data.read(limit+1)
    v.require(0 < len(raw) <= limit, 'invalid collector file size')
    return raw


def read(base, returncode, private):
    """Return (delivery, bundle) for grade.commit_script, or raise Unavailable. Require a confirmed exit."""
    try:
        v.require(type(returncode) is int and returncode == 0, 'unconfirmed exit')
        v.fingerprint(base, 40)
        folder = Path(private)/'collection'
        v.require(folder.is_dir() and not folder.is_symlink(), 'missing collection')
        facts = v.parse(bounded(folder/'receipt.json', 1024))
        status = facts.pop('status')
        v.require(set(facts) == {'base', 'tip', 'tree', 'patch_sha256', 'bundle_sha256'}
                  and facts['base'] == base, 'inconsistent collection')
        for key in ('tip', 'tree'):
            v.fingerprint(facts[key], 40)
        path = folder/'candidate.bundle'
        if status == 'collected':
            bundle = bounded(path, grade.BUNDLE_BYTES)
            grade.commit_script(base, facts, bundle)
            return facts, bundle
        v.require(status in ('no_commit', 'empty_commit', 'non_ancestor', 'bundle_capacity')
                  and (status == 'no_commit') == (facts['tip'] == base)
                  and facts['patch_sha256'] == facts['bundle_sha256'] == ''
                  and not path.exists() and not path.is_symlink(), 'invalid rejection')
    except (ValueError, KeyError, OSError, TypeError):
        raise Unavailable('execution_failed') from None
    raise Unavailable(status)
