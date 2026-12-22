#!/bin/bash
# Observe a disposable DeepSWE checkout between requests or after exit. Do not
# refresh the index, change Git configuration or export any paths.
set -euo pipefail
repo=(git --no-optional-locks -c safe.directory="$PWD" -c core.fsmonitor=false)
if "${repo[@]}" diff --quiet --no-ext-diff --no-textconv "$1" HEAD --; then
  committed=no
else
  [[ $? == 1 ]] || exit 2
  committed=yes
fi
# A generated cache can leave the checkout pending for every subsequent
# turn. Track staged and tracked files separately at model boundaries.
case ${2-normal} in
  normal) untracked=normal ;;
  tracked) untracked=no ;;
  *) exit 2 ;;
esac
pending=$("${repo[@]}" status --porcelain=v1 -z --untracked-files="$untracked" | wc -c)
if [[ "$committed" == yes ]]; then
  if (( pending )); then echo both; else echo committed; fi
else
  if (( pending )); then echo pending; else echo clean; fi
fi
