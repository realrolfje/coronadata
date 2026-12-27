#!/bin/sh

set -eu

stage="setup"
trap 'status=$?
if [ "$status" -ne 0 ]; then
    printf "Coronadata daily update failed at stage '%s' (exit %s).\n" "$stage" "$status" >&2
fi' 0

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$project_dir"
"$project_dir/install.sh"
: "${PYTHON_BIN:=$project_dir/.venv/bin/python}"
export PYTHON_BIN

stage="working-tree check"
working_tree_status=$(git status --porcelain)
if [ -n "$working_tree_status" ]; then
    echo "Refusing to update: the working tree is not clean." >&2
    echo "Commit, stash, or discard local changes first." >&2
    exit 1
fi

stage="pulling upstream changes"
git pull --ff-only
stage="running tests and checking the preserved history"
CORONADATA_WARN_HISTORY_DIGEST=1 "$PYTHON_BIN" -m unittest discover -s tests
stage="updating feeds and rendering graphs"
./creategraphs.sh
stage="building normalized data"
"$PYTHON_BIN" scripts/buildNormalizedData.py
stage="checking normalized data parity"
"$PYTHON_BIN" scripts/checkNormalizedParity.py
stage="validating variant taxonomy"
"$PYTHON_BIN" scripts/validateVariantTaxonomy.py
stage="checking build health"
"$PYTHON_BIN" scripts/checkBuildHealth.py

echo "Build completed without blocking source errors."
echo "Review the changes, then run ./publish.sh to commit and push generated data."
