#!/bin/bash
# Observe a disposable DeepSWE checkout after the worker exits. Do not
# refresh the index, change Git configuration or export any paths.
set -euo pipefail
repo=(git --no-optional-locks -c safe.directory="$PWD" -c core.fsmonitor=false)
if "${repo[@]}" diff --quiet --no-ext-diff --no-textconv "$1" HEAD --; then
  committed=no
else
  [[ $? == 1 ]] || exit 2
  committed=yes
fi
pending=$("${repo[@]}" status --porcelain=v1 -z --untracked-files=normal | wc -c)
if [[ "$committed" == yes ]]; then
  if (( pending )); then echo both; else echo committed; fi
else
  if (( pending )); then echo pending; else echo clean; fi
fi
