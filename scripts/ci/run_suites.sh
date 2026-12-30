#!/usr/bin/env bash
set -eo pipefail
# Run the installed-package checks in their own shell so a failed command
# stops the check even when its output is piped through a log prefix.
if [[ ${1:-} == package ]]; then
  # Setuptools stages a copy of the source while making the tarball.
  # Keep those transient files outside the checkout being recorded.
  source_dir=$(mktemp -d "$RUNNER_TEMP/package.XXXXXXXX")
  git archive "$GITHUB_SHA" | tar -x -C "$source_dir"
  uv build "$source_dir" --out-dir "$PWD/dist"
  python -I scripts/release_artifacts.py --dist dist --source-commit "$GITHUB_SHA" \
    --output "$RUNNER_TEMP/verified-build"
  expected=$(python -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' \
    "$RUNNER_TEMP/verified-build/source-manifest.json")
  reported=$(uvx --from dist/*.whl anaxigraph --version)
  echo "$reported"
  test "$reported" = "anaxigraph $expected" || { echo "Expected anaxigraph $expected" >&2; exit 1; }
  recorder=$(uvx --from dist/*.whl anaxigraph tests --recorder)
  if [[ "$recorder" != /*/anaxigraph/recorder || ! -d "$recorder" || "$recorder" -ef src/anaxigraph/recorder ]]; then
    echo "Expected the installed recorder outside the source package" >&2
    exit 1
  fi
  diff -qr --no-dereference --exclude=__pycache__ --exclude='*.pyc' src/anaxigraph "$recorder/.."
  ANAXIGRAPH_RECORDER_TEST_PATH="$recorder" \
    uv run pytest tests/test_child_recording.py -q -o cache_dir="$RUNNER_TEMP/installed-cache" \
    -k 'warm_bytecode or (child_code and (normal or cross_cached or customization or parallel)) or startup_hooks'
  mkdir -p "${RUNNER_TEMP}/v2-fixture"
  echo "def create_invoice(): return {'id': 1}" > "${RUNNER_TEMP}/v2-fixture/billing.py"
  uvx --from dist/*.whl anaxigraph scan --repo "${RUNNER_TEMP}/v2-fixture"
  uvx --from dist/*.whl anaxigraph request patterns --repo "${RUNNER_TEMP}/v2-fixture" > "${RUNNER_TEMP}/v2-pattern-task.json"
  python -c 'import json,os,pathlib; p=json.loads((pathlib.Path(os.environ["RUNNER_TEMP"])/"v2-pattern-task.json").read_text()); assert len(p["packet"]["catalogue"]) == 133'
  uvx --from dist/*.whl anaxigraph request delivery --repo "${RUNNER_TEMP}/v2-fixture" > "${RUNNER_TEMP}/v2-delivery-task.json"
  python -c 'import json,os,pathlib; p=json.loads((pathlib.Path(os.environ["RUNNER_TEMP"])/"v2-delivery-task.json").read_text()); assert p["scope"] == [] and p["packet"]["pipeline_ids"] == ["project"]'
  exit 0
fi

report() {
  echo "$1 finished after $SECONDS seconds with exit code $2" | tee -a "$GITHUB_STEP_SUMMARY"
  if (( $2 != 0 )); then
    echo "::error title=$1 suite failed::Exit code $2"
  fi
}

# Only unit tests inherit the recording environment.
(
  trap 'report unit $?' EXIT
  uv run anaxigraph record-tests --start --suite unit --scope src tests scripts experiments
  export ANAXIGRAPH_RECORDING="${GITHUB_WORKSPACE}/.anaxigraph-v2/recordings/unit.json"
  export ANAXIGRAPH_READS="${RUNNER_TEMP}/unit-reads.json"
  export ANAXIGRAPH_TRACE_CHILDREN=1
  printf '[run]\ndata_file = %s\n' "${RUNNER_TEMP}/unit.coverage" > "${RUNNER_TEMP}/unit-coveragerc"
  recorder="$(uv run anaxigraph tests --recorder)"
  PYTHONPATH="$recorder" uv run pytest \
    -o pythonpath=scripts/ci -p early_failure \
    -p anaxigraph_reads --cov=anaxigraph --cov=experiments --cov=scripts --cov-context=test --cov-report= \
    --cov-config="${RUNNER_TEMP}/unit-coveragerc" \
    -o cache_dir="$RUNNER_TEMP/unit-cache" --junitxml="${RUNNER_TEMP}/unit.xml" \
    2>&1 | sed -u 's/^/[unit] /'
  uv run anaxigraph record-tests --suite unit --scope src tests scripts experiments \
    --coverage "${RUNNER_TEMP}/unit.coverage" --reads "$ANAXIGRAPH_READS" \
    --junit "${RUNNER_TEMP}/unit.xml"
) &
unit_pid=$!
(
  trap 'report experiments $?' EXIT
  uv run pytest experiments -o cache_dir="$RUNNER_TEMP/experiments-cache" \
    -o pythonpath=scripts/ci -p early_failure \
    2>&1 | sed -u 's/^/[experiments] /'
) &
experiments_pid=$!

if [[ "$CHECK_PACKAGE" == true ]]; then
  (
    trap 'report package $?' EXIT
    bash "$0" package 2>&1 | sed -u 's/^/[package] /'
  ) &
  package_pid=$!
fi

# Reuse the experiment slot while the unit recording finishes.
failed=0
wait "$experiments_pid" || failed=1
if (( failed == 0 )) && [[ "$QUALIFY_DRIFT" == true ]]; then
  echo 'drift_started=true' >> "$GITHUB_OUTPUT"
  drift_status=0
  uv run python -m experiments.drift.campaign qualify \
    --state "${RUNNER_TEMP}/drift-qualification" \
    2>&1 | sed -u 's/^/[drift] /' || drift_status=$?
  report drift "$drift_status"
  if (( drift_status != 0 )); then failed=1; fi
fi
# Retain successful unit evidence even if another check failed.
if wait "$unit_pid"; then
  echo 'recorded=true' >> "$GITHUB_OUTPUT"
else
  failed=1
fi
if [[ "$CHECK_PACKAGE" == true ]]; then
  wait "$package_pid" || failed=1
fi
exit "$failed"
