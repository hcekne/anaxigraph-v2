# Evals on a real repository

Small scripts that measure AnaxiGraph on a large existing repository instead of on a benchmark
application. None calls a model, and none is tied to a particular repository: each takes a
throwaway clone, because pull requests are replayed by checking the clone out at their parent
commits. Pull requests are recognised as GitHub merge commits from `fix/`, `feat/` or
`feature/` branches.

| Question | Script | What it reports |
| --- | --- | --- |
| Does the map link the code, and how fast does it answer? | `scripts/map_health.py CHECKOUT` | Internal imports linked, files read, scan, rescan, new-process, new-worktree and brief times |
| Do suggestions point at the files a pull request really changed? | `replay_navigation.py CLONE OUT`, then `compare_navigation.py OUT` | Top-1, top-3 and top-10 hits against plain keyword search (BM25), and candidate ranking signals chosen on half the pull requests and judged on the other half |
| Which tests would be picked for each pull request? | `replay_tests.py CLONE --coverage ... --junit ... --reads ...` | Share of suite time picked, how often the whole suite is selected and why, and whether any test that executed or read a changed file was left out |
| How much of the suite does a change need, and what would lower it? | `reach_report.py CLONE --suite NAME` | Test reach: the share of suite time the typical past change needs, where it comes from, the parts ranked, the files that cost most, and what-ifs, each replayed |
| Where are the walls between the parts, and does a change add a reach-around? | `walls.py CHECKOUT --scope DIR`, with `--base REVISION` for what a change adds | Per part the names other parts use of it (its doors), uses of private names across parts, and the new ones since a revision; reads a `tach.toml` for declared parts |
| Would picking by the names that changed, instead of by file, be worth it? | `interface_picking.py CLONE --suite NAME` | A trial rule replayed over the same past changes, strict and lenient, against today's rule and the best case; not in the product |
| Would the picked tests have caught a fault? | `plant_faults.py CLONE FAULTS.json --run '...' --out DIR` | For each planted fault: the test files that fail in a whole-suite run, and those among them the selection would have left out |

`replay_tests.py` needs one recorded run of the suite at the clone's commit, made with one
coverage context per test and the reads recorder (for pytest: `-p anaxigraph_reads --cov
--cov-context=test --junitxml=...`, see the usage guide). `plant_faults.py` needs the record
saved in the clone with `anaxigraph record-tests`, and runs the project's own suite command
once per fault and once without any. These runs are the only steps that execute project code.
`reach_report.py` reads the record saved in the clone and replays merged pull requests, or
every commit on the main line with `--history commits`. It measures test reach for the
[product roadmap](../../docs/roadmap.md). `walls.py` needs neither a record nor history: it reads
the map of the checkout, and of an earlier revision when asked what a change adds.

A ranking signal belongs in the product only when it beats keyword search here. A selection
rule belongs there only when the replay leaves out no test that executed or read a changed
file, and the planted faults show no failing test file left out. Results are in
[the real-repository plan](../../docs/real-repository-plan.md).

## Does a planted fault produce a new report?

Use a trusted disposable clone with exactly one saved test record. Each entry in
`faults.json` supplies a unique `name`, a relative file `path` and the `old` and
`new` text for a single replacement, or `create` for a new file. Run from the
AnaxiGraph repository with a fresh output directory outside the clone.

```bash
uv run python experiments/real_repository/plant_faults.py /scratch/clone faults.json \
  --run 'cd backend && python -m pytest tests -q --junitxml={out}/junit.xml' \
  --out /scratch/faults-01
```

The shell command executes project code. Write the full suite's JUnit XML files
directly under `{out}`. Use exit 0 for a pass, 1 for test failures and another
code for a broken run. The clean run and each edit get separate report folders,
fresh Python cache prefixes and disabled bytecode writes. Check whether the
command passes these settings to its workers. [Reusing old reports or code](../../docs/verification-plan.md#could-the-fault-experiment-miss-a-real-failure)
hid failures in the trial.

Each row of `results.json` names its reports. After an interruption, inspect
the completed rows and use a new output directory for the next trial. The
experiment no longer resumes by name alone. `new_cases` compares the JUnit
class and test names in each file against the clean run. `newly_failing` counts
files with a new failure even when the whole suite was selected. `missed` lists
those outside the prediction. A pre-existing failure in the same file cannot
cancel a different failing test. Use stable case names, including parameter IDs.
JUnit alone cannot establish which code ran or whether every case in each
recorded file ran.

## Can a recorded run use old Python code?

Run `uv run python -m experiments.real_repository.recording_cache` in the dev
environment. The command creates a temporary project, runs four tests, edits
three files while preserving size and modification time, then records pytest
again. Compare the existing cache, disabled writes, a new cache, the settings
from `record-tests --start` and a later timestamp. Look at the failed files
alongside the recording status. The unchanged control should pass throughout.
Times include pytest startup and a child process. The [two-version trial](../../docs/verification-plan.md#can-a-verified-recording-miss-an-edit)
keeps those timings separate from setup and saving the results. CI checks the
suggested settings against all three faults in one run after warming the cache.

## What happens when there is no history to measure?

Run the [pull request replay](replay_tests.py) from V2. Substitute the paths
to the checkout and artifacts of the same test run.

```bash
uv run python -m experiments.real_repository.replay_tests "$clone" \
  --suite shop --scope shop --run-root shop --recorded-root "$original" \
  --coverage "$run/shop.coverage" --reads "$run/reads.json" \
  --junit "$run/junit.xml" --json "$run/changes.json"
```

The command checks the latest 600 merges along the first parent and reports
up to 200 matching changes by default. Use `--scope .` for the entire checkout.
Check the exit status before reading the output. A successful run with no
matching merges writes `[]`. A failed run can leave a previous file in place.
Without measured durations, the time shares are `null`. Unverified evidence
cannot justify a narrower run. The replay simulates selection from a single
recording. It cannot tell whether the historical tests would have passed.

## Can an owner have a test filename?

Use [owner_candidates.py](owner_candidates.py) to compare the current owner suggestions
with two ways of including imported files and with keyword search. For V2, run

```bash
uv run python -m experiments.real_repository.owner_candidates . src/anaxigraph \
  --through be313d8 --count 60 > /tmp/owner-candidates.jsonl
```

The command makes a temporary local clone. It looks back up to 1,000 first-parent
commits for changes to 1–25 existing Python files under the directory you give it.
Choose the directory that ships in the package. Names like `test_record.py` still
count as possible answers. The package directory is used for scoring only.
The search sees the whole parent checkout and the commit subject. Each output line
contains one commit, its targets and the rankings. Count a hit when any target
appears first or anywhere in the first three. Keep private paths and subjects local.

`any_import` tries every module marked as a test that has a resolved import from
an ordinary module. `library` narrows that exception to `test_*.py` files outside
`tests` and `__tests__` without [recognised pytest definitions](first_check.py).
`library_search` gives keyword search the same additional files. These views have
no effect on test selection or review scope. See [the results and limits](../../docs/verification-plan.md#can-an-owner-have-a-test-filename).

### Which test would I edit first?

Add `--checks` to compare the first three test suggestions for the same owners.
For example, with a clone of [Click](https://github.com/pallets/click/releases/tag/8.1.8),
run the following from V2. Set `CLICK` to the clone's directory.

```bash
out=$(mktemp -d)
uv run python -m experiments.real_repository.owner_candidates "$CLICK" src/click \
  --through 934813e4d421071a1b3db3973c02fe2721359a6e --count 60 --checks > "$out/click-checks.jsonl"
jq -s '[.[].checks | select(.targets | length > 0)] as $rows |
  ["brief", "names", "linked_first", "linked_any", "planned"] | map(. as $method |
  {method: $method, cases: ($rows | length),
   first: ([$rows[] | .[$method][0] as $file | select(.targets | index($file))] | length)})' \
  "$out/click-checks.jsonl"
```

Inside `checks`, the targets are existing files that the parent map recognizes as
pytest candidates and the next commit modifies. The brief uses the product's
current suggestions. The other methods start with [test name search](first_check.py).
`linked_first` promotes the first search match with a resolved reference to the
leading owner. `linked_any` accepts a reference to any of the three owners.
Both keep the remaining order. Neither changes the proposed pytest command or
counts a reference as a recorded execution. The [comparison](../../docs/verification-plan.md#does-a-direct-link-pick-a-better-test)
includes the cases without a target and the limitations of this measure.
`planned` gives the search the existing package paths later modified. This
[separate comparison](../../docs/verification-plan.md#what-if-we-know-which-file-will-change)
simulates having located the source. It cannot measure how well the tool
discovers the owner.

## How can I add a first pipeline?

For a Python CLI package using uv, [ci_starter.py](ci_starter.py) proposes a GitHub
Actions workflow. It reads the checkout and prints a patch. It has no project execution,
write or publication step. The command below assumes a Python 3.12 project with a console
command called `invoice` whose `--version` output ends with its package version.

```bash
project=/path/to/invoice
uv run python -m experiments.real_repository.ci_starter "$project" \
  --python 3.12 --version-command invoice
```

The project needs `uv.lock`, a static name and version, a build backend and a console script
in `pyproject.toml`. Declare `pytest` in the dev group or dev extra and set `testpaths`
under `[tool.pytest.ini_options]`. The proposal includes a Ruff check when declared there.
Review any additional checks, runtime versions and branch protection requirements.

Give each required component its own test directory when you want evidence for each one.
For example, a store and a receipt generator can read the same invoice data.

```toml
[tool.pytest.ini_options]
testpaths = ["tests/store", "tests/receipt"]
```

Use simple relative paths without overlap. The job runs pytest once. It requests file
names in the JUnit report and requires a passing test from each declared path. If every
receipt test is skipped, the store tests cannot turn the build green. A change to the
list requires review of the workflow too. Another pass in the same directory can
still hide a missing behavior. Name a specific check with `--require-test`.

### Does the receipt still show two decimal places?

Choose a few tests for public behavior that must work before retaining the
package. Use their pytest node IDs relative to the checkout. For example,
these checks cover the discount calculation and the printed total.

```bash
uv run python -m experiments.real_repository.ci_starter "$project" \
  --python 3.12 --version-command invoice \
  --require-test tests/store/test_discount.py::test_discount \
  --require-test tests/receipt/test_display.py::test_total
```

The proposal checks the files against the declared test directories without
importing project code. The generated job checks for missing or linked required
files before installing dependencies. It checks files from a pinned consumer
immediately after verifying that checkout. Each suite runs its full command once.
Its JUnit report must contain exactly one passing result for each required
file, class and case. A skip, a renamed case or a different parameter cannot
replace that pass. A test can still pass with a missing assertion.

Use simple ASCII paths and names. Quote a specific parameter such as
`'tests/test_tax.py::TestTax::test_rate[vat]'`. The ID in brackets can contain
letters, digits, underscores, dots or hyphens. Check the actual collection
names in a trusted environment. Custom JUnit prefixes and reporting plugins
may change them. Review intentional renames in the workflow as well.

Every invocation writes JUnit in its own `pytest.*` folder under `RUNNER_TEMP`.
Use the path in the current pytest output when investigating a rerun. A successful
exit with [no new report](../../docs/verification-plan.md#can-an-old-test-report-pass-a-new-run)
stops the job. Check the command, pytest configuration and `PYTEST_ADDOPTS`.

After reviewing the proposal, apply it in a trusted disposable checkout.
Omit `--require-test` for directory checks alone.

```bash
set -eu
patch=$(mktemp)
uv run python -m experiments.real_repository.ci_starter "$project" \
  --python 3.12 --version-command invoice \
  --require-test tests/store/test_discount.py::test_discount \
  --require-test tests/receipt/test_display.py::test_total --patch > "$patch"
git -C "$project" apply --check "$patch"
git -C "$project" apply "$patch"
cat "$project/.github/workflows/verify.yml"
```

The proposed job installs locked dependencies, runs the full configured pytest suite,
builds one wheel and installs it into a second environment outside the checkout.
It checks the installed version, console entry point, command output and wheel digest
before retaining the wheel. Build tools may still need downloads. The proposal makes
no assertion about release readiness. It supplies no publisher or deployment.

Existing CI and unreviewed package roots require review. Running the proposal again
leaves local edits alone. To remove the unchanged trial file, use
`git -C "$project" apply -R "$patch"`. See the [local and hosted checks](../../docs/verification-plan.md#first-pipeline-trial)
for the failure cases and remaining limits.

### Will another package work with this wheel?

If a separately packaged app uses the CLI package as a library, name its folder when
generating the proposal. For example, a receipt app imports an invoice function.

```bash
uv run python -m experiments.real_repository.ci_starter "$project" \
  --python 3.12 --version-command invoice-demo --consumer receipt
```

Each package needs its own `pyproject.toml`, `uv.lock`, build backend, static version,
pytest development dependency and test paths. The consumer must be a direct subfolder
with a different distribution name and an unconditional dependency on the provider.
Only the root package needs a console command. The [two-package trial](../../docs/verification-plan.md#will-the-installed-wheel-work-for-a-separate-consumer)
uses a local source for that dependency in `receipt/pyproject.toml`.

```toml
[project]
name = "invoice-receipt"
version = "1.0.0"
dependencies = ["invoice-demo>=0.1,<0.2"]

[tool.uv.sources]
invoice-demo = {path = ".."}
```

The generated job checks the tracked package manifests and names before installation.
Adding a new Python or Node package requires reviewing the tests. After building the
root wheel once, it installs the consumer and its locked dependencies in a separate
environment, omitting the provider. It then installs the exact wheel, checks installed
dependencies, runs the consumer's tests and checks the wheel digest again. Pytest runs
with importlib mode and its `pythonpath` setting cleared to avoid testing local source
in place of the installed code. Check custom plugins and import hooks separately.

This supports one named consumer in the same checkout. Other layouts, including uv
workspaces and independently versioned checkouts, need a separate plan. Older clients
already in use may still depend on the previous interface.

### Will an earlier consumer still work?

Before creating the first workflow, identify a trusted release of the app still
in use. Supply its full Git commit ID in the same repository. In this example
`receipt-v1` is the reviewed release tag in the invoice project.

```bash
prior=$(git -C "$project" rev-parse --verify 'receipt-v1^{commit}')
uv run python -m experiments.real_repository.ci_starter "$project" \
  --python 3.12 --version-command invoice-demo --consumer receipt \
  --consumer-baseline "$prior"
```

Use the Git root and make sure its history includes that commit. The experiment
reads the earlier consumer's declarations without switching your checkout. The
name and folder must match the current consumer. Its development dependencies and
test paths may differ. Check that the revision can be fetched on the runner.

The proposed job first checks the current pair. It then checks out the pinned
revision under `.previous`, verifies the commit and runs that receipt's tests
against the same wheel using its own lockfile. Review the earlier code before
running it. Keep the pin while that version is supported. Git history alone cannot
tell you when customers have upgraded.

To [require the receipt check](../../docs/verification-plan.md#did-the-critical-test-itself-pass)
on both versions, include both options when generating the proposal.
The first refers to the current files and the second to the pinned commit.

```bash
uv run python -m experiments.real_repository.ci_starter "$project" \
  --python 3.12 --version-command invoice-demo --consumer receipt \
  --consumer-baseline "$prior" \
  --require-test receipt/tests/test_receipt.py::test_receipt \
  --require-test .previous/receipt/tests/test_receipt.py::test_receipt
```

Check rollback separately. In a disposable copy of the new consumer environment,
install the exact earlier wheel whose digest you verified. Check the installed
version, dependencies and visible behavior with the current consumer. The
[upgrade trial](../../docs/verification-plan.md#can-the-packages-change-in-either-order)
shows why a passing upgrade can still leave a broken rollback.

## Can an independent check finish sooner?

The [pipeline trial](../../docs/verification-plan.md#first-experiment) starts with one question.
Would moving a check off the last job let a developer merge sooner, while preserving every
required result? Read the commands and their inputs first. The [V2 review](v2-drift.json)
names the reusable setup, the check, its report and the reason the check can run independently.
Its digest pins that decision to one workflow. Recheck the underlying scripts and consumers
before acting on the proposal, even when the workflow is unchanged.

Reproduce the historical case from a V2 checkout with `gh`, `jq` and the development environment.
This reads GitHub and writes only to a temporary folder. The example uses the exact workflow
reviewed at `c58e17e` so later edits to CI do not change the question.

```bash
set -eu
out=$(mktemp -d)
git archive c58e17e .github/workflows/ci.yml | tar -x -C "$out"
runs=$(jq -r '.ci.runs[].run | split("/")[-1]' docs/evidence/agent-workflows-and-ci-2026-12-28.json)
uv run python -m experiments.real_repository.ci_timing --github hcekne/anaxigraph-v2 $runs > "$out/history.json"
uv run python -m experiments.real_repository.ci_proposal "$out" \
  experiments/real_repository/v2-drift.json "$out/history.json" > "$out/proposal.json"
jq -e 'select(.status == "proposed") | .timing' "$out/proposal.json"
jq -jr '.patch' "$out/proposal.json" > "$out/parallel.patch"
jq -jr '.control_patch' "$out/proposal.json" > "$out/control.patch"
(cd "$out" && git apply --check parallel.patch && git apply parallel.patch && git apply -R parallel.patch)
cmp "$out/.github/workflows/ci.yml" <(git show c58e17e:.github/workflows/ci.yml)
```

For local replay, omit `--github` and pass one JSON file per attempt. Each file contains
`run` (the GitHub run object for that attempt), `jobs` (the matching API response including
`total_count`) and `workflow_sha256` (the digest of the workflow bytes at `head_sha`).
These are supplied observations. The reader checks the run, attempt, revision and job counts.
The GitHub reader fetches the workflow by commit and rejects incomplete job pages.

The ten first attempts show Python 3.12 finishing last every time. Median workflow time
was 479 seconds from creation to the workflow update, including queueing. The last job
finished after 478.5 seconds at the median. The runners together spent 786 seconds.
The 93.5 seconds available for overlap describe the old schedule. Only paired runs can
measure time saved. Use `required_wait` with all required workflow paths and attempts for a
commit to see whether another workflow determines the wait. Missing requirements, failed
runs or gaps in the sequence leave the time to success unknown.

The proposal handles one read-only Ubuntu job, optionally a single matrix axis. It checks
the captured declaration and compares both edited workflows against the full source.
It keeps the exact commands, separates reviewed timing boundaries in both arms and makes
a missing report an error. Review shell state across those boundaries. A matching digest
alone cannot establish independence. If a slower job would still finish at the same time,
the result is `keep`. Incomplete evidence or an unsupported workflow gives `unknown`.
Neither result includes an edit.

Inspect both patches. Apply each to a **separate disposable copy** of the same source.
Run both workflows and compare their artifacts, actual runtimes, failures and runner cost.
Require the additional job wherever branch rules name individual checks. To undo the
trial apply the same patch with `git apply -R`. No command here dispatches CI, changes branch
rules or authorizes skipping work.

## Which faster tests would shorten a build?

Compare a proposed reduction in test time with the wait for every job in one workflow.
The [V2 example](../../docs/evidence/ci-test-cost.json) names the reviewed jobs, workflow
digest, suite step, Python versions and test artifacts. Replay its three original pushes
while the logs and artifacts are available. This needs read access through `gh`.

```bash
uv run python -m experiments.real_repository.ci_test_cost \
  docs/evidence/ci-test-cost.json --fraction 0.10 \
  --github 52620819882 52622495145 52624252395
```

If the workflow calls scripts, review those files too. The
[overlapping package checks](../../docs/evidence/timing-inputs.json) list the suite
launcher, test reporter, package validator, two simulation inputs and dependency lock.

```bash
uv run python -m experiments.real_repository.ci_test_cost \
  docs/evidence/timing-inputs.json --fraction 0.10 \
  --github 52671307326 52672289587 52673365526 52675303408 52676569272 52677169099
```

Read `suite_feedback` first. The [six-push comparison](../../docs/verification-plan.md#how-soon-do-both-package-checks-finish)
measures seconds from workflow creation, including queue and setup. For each suite,
compare the earliest and latest finish among its listed jobs **within each run**, then
take medians. We add the script's whole-second offsets to the start of its step.
Rounding can differ by a second. Cap the estimate at the recorded step end.
`last_on_final_job_runs` counts runs where the suite reported the largest offset
on a job that finished last. Each tied suite counts once per run. A final job
without a suite report contributes no counts. Work after the tests can still
determine the wait. The time when someone saw the results remains unknown.

Set `review.runner_inputs` to a nonempty map of repository paths to lowercase SHA-256
digests. Each measured job must record the same workflow and all listed files. A missing
or changed input stops the ranking. Review the difference and group runs separately.
Older reviews return `runner_inputs: null`. They check the supplied workflow digest and
flag a conflicting recording, but leave helpers unchecked. The list covers only the
inputs you name. The tool cannot establish which scripts actually executed.

`files` ranks individual changes by the median reduction in the wait for the last job.
Each row models cutting 10% from the recorded time of **one file** wherever it runs.
`whole_suite` makes the reduction to all recorded test times at once. Never add the rows.
A faster suite may have to wait for other work on its runner. Another runner can
then become the last to finish. Compare `modelled_test_reduction_s` with
`modelled_runner_reduction_s` and `modelled_wait_reduction_s`. Only a separate paired
trial can establish actual savings. Keep all required checks.

Use this experiment for independent jobs with fixed start times, serial tests inside the
measured suite and unchanged work after the suites finish. Check those assumptions first.
The reader does not interpret dependency graphs or estimate CPU contention, other required
workflows or deployment time. For another workflow, copy the example's `review`, verify the
workflow bytes and list every job. Use `null` for an unaffected job such as lint. For each
measured job, name its recorded Python version, artifact and all `peers` finishing in that
step. The V2 log reader expects a line like `unit finished after 160 seconds with exit code 0`
for each suite, timed from the same step start. Logs and records remain supplied reports.

For local replay, omit `--github` and supply `review` and `samples` in one JSON file. Each
sample contains `attempt`, the raw run, jobs and workflow digest object used by
`ci_timing`, and `reports`, one object per measured job. Each report has the numeric
`job_id`, `record` containing the verified test record and `finished_after_seconds`
such as `{"experiments":79,"drift":133,"unit":160}`. The last offset must match the
recorded step duration within one second. The reader rejects failed or repeated runs,
mismatched revisions and incomplete reports. Files absent from a measured job are listed
under `excluded_files` and left out of the individual ranking.

## Which checks have to finish earlier?

Give `ci_test_cost` a goal in whole seconds. For example, to explore finishing
[this build](https://github.com/hcekne/anaxigraph-v2/actions/runs/52685933300)
30 seconds sooner, run

```bash
uv run python -m experiments.real_repository.ci_test_cost \
  docs/evidence/timing-inputs.json --earlier 30 --github 52685933300
```

Read `wait_target.runs`. Each row shows the target wait from workflow creation
to the last required job. Only jobs that finished after the target appear.
For each job, `earlier_s` gives how much sooner it must finish. Under `suites`
you can see how much sooner each result must arrive if setup and later work
take the same time. In this example, the simulation needed 30 seconds and the
unit result needed 16. **Do not add them.** They overlap. A faster prerequisite
can move both results.

If `outside_suites_s` is positive, even instant suite results would leave
that many seconds to find elsewhere. A required job without timing details
puts its whole shortfall here. Review the queue, setup and later steps.
`suite_runs` counts each suite at most once per run across runners.
`multiple_suite_runs` shows how often several different suites need to move.
`other_work_runs` counts runs with a shortfall outside the timed suites.

This calculation uses the observed job starts and whole-second log offsets.
It is independent of `--fraction`. Keep all checks and test a concrete change
against the [observed wait](../../docs/verification-plan.md#which-checks-stand-between-us-and-a-shorter-wait).

## Would reusing a passing run hide a failure?

Try the proposed rule against prior pushes before changing CI. The following pair
had identical package code and a different result. Run these commands from V2
with Git history for both commits and read access to the GitHub runs.

```bash
out=$(mktemp -d)
uv run python -m experiments.real_repository.ci_timing \
  --github hcekne/anaxigraph-v2 42609362658 42615536075 > "$out/history.json"
uv run python -m experiments.real_repository.ci_reuse . "$out/history.json"
uv run python -m experiments.real_repository.ci_reuse . "$out/history.json" --inputs src
```

The first replay compares every tracked top-level entry, including directory contents
and file modes. The second compares only `src`. Its one match reports a failure and
identifies `experiments` as the omitted change. For another project, supply its Git
root and consecutive push attempts from one branch, including failures and retries.
Use the current `ci_timing` reader so the history includes branch and repository
identities. To replay locally, pass one raw attempt file per argument to that reader.

Use literal top-level names. For example, `--inputs pyproject.toml uv.lock` compares
dependency files alone. Alternatively `--exclude docs` compares everything outside
that folder. The workflow bytes, job names and runner labels must still match.
An earlier run must have passed on its only attempt before the next push arrived.
The replay compares adjacent pushes in the supplied history. It cannot detect omitted
runs. An unfinished later run contributes no evidence that the rule worked.

Inspect `matches` for the two run IDs, changed entries, subsequent outcome and
first failed step. `observed_runner_seconds` counts actual runner time for those
later first attempts. It cannot predict time saved. The [100-push replay](../../docs/verification-plan.md#would-reusing-a-pass-have-hidden-a-failure)
found failures under both narrow input rules. Run all required checks. This
experiment only reads Git objects and supplied results.

## How early could a developer see a failure?

Use `--feedback` to group the attempts of each run. For example, inspect a deliberate format
error and a historical push that passed on retry.

```bash
uv run python -m experiments.real_repository.ci_timing --feedback \
  --github hcekne/anaxigraph-v2 52566044144 43772730125
```

The first attempt failed in both runs. The second run ID took 525 seconds from creation
to its first successful finish, including the wait for a rerun. Keep the full list of
outcomes. A rerun of the same revision cannot tell us how many edits a fix needed.

For a baseline, select consecutive pushes of one workflow and include every attempt. Keep
manual fault trials separate. The first failed step ends when GitHub records its result.
Open the job log to find the failing command if the step combines several. A missing
timestamp contributes no timing. A developer watching a step can see the error while other
checks continue. The time to a notification or to a correct result needs separate evidence.
See [V2's replay and workflow trials](../../docs/evidence/early-feedback-2026-12-29.json).

## How long until the build passed again?

Take one failed push, every rerun and every later push up to the first success
on that branch. Include an unfinished series to see which measurements are missing.
For example, inspect a V2 format failure and the next push in a checkout with
both commits. The [saved example](../../docs/evidence/ci-recovery.json) includes
the edit review used here.

```bash
work=$(mktemp -d)
uv run python -m experiments.real_repository.ci_timing --github hcekne/anaxigraph-v2 \
  42769031788 42769895484 > "$work/pair.json"
jq '.series[1].edits' docs/evidence/ci-recovery.json > "$work/edits.json"
uv run python -m experiments.real_repository.ci_recovery . "$work/pair.json" \
  --required-job 'V2 Python 3.11' --required-job 'V2 Python 3.12' \
  --reviews "$work/edits.json"
```

The example took 694 seconds from submission through the last required job.
The first failed step took 173 seconds. The next push fixed the formatting.
The measured gap between runs was 271 seconds. CI occupied 423 seconds,
including queue time. Overlapping attempts count once in elapsed time.

Name every required job, including consumers. Missing results leave the time
to a pass unknown. This trial supports one workflow, one changed commit per
push in first-parent order and reruns before the next push. It checks workflow
bytes in Git and reports when they changed. Review changes to the checks themselves.

Omit `--reviews` to leave later pushes unclassified. After inspecting the failure
and diff, record the later `run`, full `revision`, `reason` and the earlier failed
run it `addresses`. Set `addresses` to `null` for an unrelated edit. A reviewed
repair counts once even if it fails. Check `unreviewed_pushes` before interpreting
a zero. Neither the review nor these times establish delivery or developer effort.

## How long did a coding task take through CI?

Use the [same attempt history](#how-long-until-the-build-passed-again) with
`--task` to include time before the first push. This also accepts a first
push that passed. Reproduce a [two-push task](../../docs/evidence/task-cycle.json)
from a checkout with both commits and read access to the workflow runs.

```bash
set -eu
work=$(mktemp -d)
record=docs/evidence/task-cycle.json
jq '.rows[0].start' "$record" > "$work/task.json"
jq '.rows[0].reviews' "$record" > "$work/reviews.json"
uv run python -m experiments.real_repository.ci_timing --github hcekne/anaxigraph-v2 \
  52645083578 52646030264 > "$work/attempts.json"
uv run python -m experiments.real_repository.ci_recovery . "$work/attempts.json" \
  --task "$work/task.json" --reviews "$work/reviews.json" \
  --required-job 'V2 Python 3.11' --required-job 'V2 Python 3.12'
```

Record a short task ID, a start time with timezone, repository, workflow path,
branch and full base commit when work begins. Add the final candidate commit
when reporting. Include every attempt from the first change to that candidate.
The base must be the first parent of the first push. Use one workflow and
one changed commit per push. Include every required job, including consumers.

The top-level clock begins at the first workflow creation. The `task` clock
begins at `started`. Its `first_failed_step_seconds` uses the earliest reported
failed step across attempts. `until_pass_seconds` stays unknown until all
required jobs pass. `repair_pushes` stays unknown if any later push lacks
a review. Local repairs and deployment need separate evidence.

### When did the log first name a test in that revision?

The [failure reader](#can-i-reproduce-a-failed-pytest-job-locally) records
`first_seen` for a matching file. Its `first_case` requires an unambiguous
test definition and uses the earliest matching timestamp. A collection
error may identify only a file. Keep that distinction in the task clock.

With `work` from the example above, use the full logs for both failed jobs.

```bash
git clone -q --no-checkout --local . "$work/failed"
git -C "$work/failed" checkout -q --detach 3db20a1
for job in 162916196923 162916197405; do
  uv run python -m experiments.real_repository.failed_checks "$work/failed" \
    --github hcekne/anaxigraph-v2 "$job" > "$work/$job.json"
done
uv run python -m experiments.real_repository.ci_recovery . "$work/attempts.json" \
  --task "$work/task.json" --reviews "$work/reviews.json" \
  --required-job 'V2 Python 3.11' --required-job 'V2 Python 3.12' \
  --pytest-report "$work/162916196923.json" --pytest-report "$work/162916197405.json"
```

Provide one completed report per failed job. Omit this option if logs are
unavailable. The reader checks job identity, the failed step interval and
the definition at the failed revision. It records the supplied log digest
for comparison. The digest alone cannot establish the origin of the report.
Logs are untrusted hints. They cannot authorize a skipped check or earn
credit for a repair.

## What ran again after a failed installation?

Replay the two V2 publications using their historical publisher run IDs. This only reads
metadata. The publisher had other jobs for unrelated workflows that were skipped. List
**every** job expected for these releases to ask for an elapsed time to success.

```bash
uv run python -m experiments.real_repository.ci_timing --feedback \
  --required-job 'Validate exact standalone V2 release artifacts' \
  --required-job 'Publish exact V2 artifacts through the established identity' \
  --required-job 'Verify public V2 hashes and installation' \
  --github hcekne/anaxigraph 41473127890 45083476596
```

In the [recorded example](../../docs/evidence/release-feedback.json), installation failed
45 seconds into the first attempt. That job finished at 47 seconds. The next attempt
started 55 seconds later and finished in 19 seconds. Its only new work was verification.
An extra successful job, a missing or skipped requirement or a repeated required name
leaves the time to success unknown. Without a job list, every observed job must pass.

Omit `--feedback` to inspect the individual jobs. On a partial retry, GitHub can assign a
new ID to an earlier success and keep its original start and finish. The reader matches
the name, runner, labels, timestamps, result and all steps against the preceding attempt
of the same run and source. It reports the prior job under `carried_from`. The old duration
remains visible and contributes no extra runner time. Unexplained reversed clocks fail
the replay. Supply all attempts for local replay too.

To check the earlier parts of the [release timeline](../../docs/verification-plan.md#time-to-a-verified-package),
read the source and build runs linked in the two release notes.

```bash
uv run python -m experiments.real_repository.ci_timing --github hcekne/anaxigraph-v2 \
  41471489578 41472319180 45082635558 45083367949
```

Use the recorded run IDs and package manifest to connect workflows. The publishing
repository has its own revision. Close timestamps alone cannot identify a release.

## Which package check comes next?

The caller supplies a trusted build manifest for one wheel and one source archive.
Keep it pinned to the reviewed source and build. The experiment reads JSON only. Replay
the [local rehearsal](../../docs/evidence/package-check.json) with its earlier listing.

```bash
set -eu
out=$(mktemp -d)
record=docs/evidence/package-check.json
jq '.manifest' "$record" > "$out/build.json"
jq '.example | {listings: .listings[:1]}' "$record" > "$out/observations.json"
check_package() {
  uv run python -m experiments.real_repository.package_check "$out/build.json" "$out/observations.json"
}
result=0
check_package || result=$?
test "$result" = 2
jq '.example' "$record" > "$out/observations.json"
check_package
```

Exit 2 means more evidence is needed. Keep the complete history for this upload.

1. Append each package listing under `listings`. On `retry_listing`, wait the suggested
   seconds and refresh just the listing. The five waits total 60 seconds. The caller must
   also bound each read and the whole job.
2. On `download`, obtain both files from the configured registry. Record their names and
   SHA-256 digests computed from the downloaded bytes under `downloads`.
3. On `install`, use a clean environment and the exact verified wheel. Record the wheel
   digest, package name, observed version, installation exit code and a separate behavior
   result under `installed`. Preserve a failure and stop.

Exit 1 indicates a problem. Exit 0 means the supplied reports agree with the manifest.
The caller remains responsible for authentication, the source and report identities,
and executing its check. Nothing here uploads, deploys or confirms live availability.
The [fixture test](test_package_check.py) exercises the command through an offline install.

## Does the upgrade work for an existing user?

Run `uv run pytest -q experiments/real_repository/test_tool_upgrade.py` to
exercise the [upgrade guide](../../docs/usage.md#upgrading-from-100) offline.
The test copies only the uv operation and version constraint into a command
for a sample tool in a temporary directory. It checks the actual executable
after a pinned install, the documented migration and a later patch.
The [published wheel trial](../../docs/verification-plan.md#did-an-existing-installation-get-the-new-command)
also checks the behavior of `anaxigraph tests`.

## Compare the schedules

Declare the two revisions, workflow hashes, event, runner labels, required successful steps
and expected artifacts before examining times. Keep a dispatch log with one run ID per arm
in each pair, control first on odd pairs. Include failed, incomplete and retried runs. The
[recorded study](../../docs/evidence/ci-trial.json) contains an example under `study`.

Pass `ci_comparison` that study and a JSON array from `ci_timing`. For each attempt supply
`inputs` from an independent check of source differences, environment and cache logs.
Supply `verified_artifacts` only after checking the uploads, their digests and contents.
A passing job alone cannot provide either field. The comparison checks the supplied
observations against the study. Missing results, retries or an incomplete pair prevent a
recommendation. The comparison reports the runner cost of complete pairs and lists excluded
attempts separately. A positive difference means the candidate finished sooner.

To replay the V2 measurements, use the **recorded observations for these runs only**.
This re-fetches the timings and checks the attempt, revision and job IDs before joining the
observations. The original artifact checks are described in `method`. This replay cannot
repeat those checks after GitHub removes the logs and uploads.

```bash
set -eu
out=$(mktemp -d)
e=docs/evidence/ci-trial.json
jq '.study' "$e" > "$out/study.json"
ids=$(jq -r '.study.pairs[] | .control, .candidate' "$e")
uv run python -m experiments.real_repository.ci_timing --github hcekne/anaxigraph-v2 $ids > "$out/runs.json"
jq --slurpfile trial "$e" '
  $trial[0] as $t | map(
    $t.receipts[.run|tostring] as $r |
    if .attempt == 1 and .revision == $r.revision and
       ([.jobs[].id] | sort) == $r.job_ids and
       ($r.artifact_ids | unique | length) == ($t.study.artifacts | length)
    then . + {inputs: $t.study.inputs, verified_artifacts: $t.study.artifacts}
    else error("No matching trial observation") end
  )' "$out/runs.json" > "$out/observations.json"
uv run python -m experiments.real_repository.ci_comparison "$out/study.json" "$out/observations.json" > "$out/result.json"
diff -u <(jq -S '.result' "$e") <(jq -S . "$out/result.json")
```

For a new trial, record fresh observations for each attempt. Never copy the expected values
from this example into another study's measurements. Investigate any discrepancy and test a
deliberate failure before acting on a recommendation.

## Which check would actually catch a bug?

The [first-check trial](../../docs/verification-plan.md#first-check-results) compares the
current brief with search over pytest file and function names. A third ordering moves one
search result to the front if the recorded test ran a likely owner or read it directly.
The record must be verified, passing and match the revision and captured files. Leave out
`--record` to try search alone. The experiment proposes a pytest argument list. It never
runs that command. Check the project's test environment and working directory before using it.

Replay the retry example while GitHub retains the record. The original trial
predates individual case fingerprints. Use the later [ten-fault replay](../../docs/evidence/timed-first-check.json)
for a complete record. The final command runs the first observed file in the
disposable checkout on working code.

```bash
set -eu
out=$(mktemp -d)
gh run download 52714511425 -R hcekne/anaxigraph-v2 \
  -n unit-test-record-3.11 -D "$out"
git clone -q --local --no-checkout . "$out/source"
git -C "$out/source" checkout -q --detach e5f465f
task=$(jq -r '.[] | select(.name == "retry-count") | .task' \
  experiments/real_repository/first-check-cases.json)
uv run anaxigraph prepare "$task" --repo "$out/source" --database "$out/map.sqlite" > "$out/task.json"
uv run python -m experiments.real_repository.first_check "$out/source" "$task" \
  --changed src/anaxigraph/workflows/progress.py --plan-from "$out/map.sqlite" \
  --record "$out/unit.json" > "$out/ranking.json"
jq '.planned | {first_pytest, observed}' "$out/ranking.json"
(cd "$out/source" && uv run --locked --extra dev python -m pytest -q -- tests/test_workflow_recovery.py)
```

To repeat the measurements, pin a clean revision and freeze the requests before checking the
answers. The [ten examples](first-check-cases.json) also describe the substitutions used to
simulate defects. Pass only the task text to the ranking methods. Record a full clean run and
keep its JUnit test identifiers. On a disposable checkout introduce one substitution, run each
distinct first suggestion separately, then run the union of all three shortlists plus the
additional tests listed under `also_tested` in [the results](../../docs/evidence/first-check.json).
Match the test identifiers against the clean run. Inspect the failures and undo the substitution
before continuing. A missing test, collection error or failure already present in the clean run
cannot demonstrate a useful suggestion. Keep normal CI obligations unchanged.

## Which tests use the function I plan to change?

After editing, give the experiment two checkout directories. Here is how
to reproduce the [broken caller](../../docs/verification-plan.md#can-we-find-the-caller-without-naming-the-function)
with the original tests. Use disposable local copies for this example.

```bash
out=$(mktemp -d)
for tree in before after; do
  git clone -q --local --no-checkout . "$out/$tree"
  git -C "$out/$tree" checkout -q --detach be43fd1
done
file=src/anaxigraph/indexing/python.py
git show "3db20a1:$file" > "$out/after/$file"
task=$(jq -r .task docs/evidence/caller-checks.json)
uv run python -m experiments.real_repository.first_check "$out/after" "$task" \
  --before "$out/before" | jq '{function_edits, caller_checks}'
```

`--before` compares top-level Python functions, including decorators and
defaults. It ignores ordinary comments and changes in line numbers.
All added and changed functions it can identify contribute to the search,
even when the output shows only the first 20 IDs per group. Review removed
functions in the earlier tree. Look at `review` for other changes, including
methods, imports and settings. Check diagnostics for missing inputs.
An empty list cannot establish that the edit is safe.

Before editing, copy a Python function's full ID from the map. Repeat
`--symbol` for related functions. To try the [history tool example](../../docs/verification-plan.md#can-a-caller-point-to-an-earlier-failure)
on the current checkout, run this from the V2 root.

```bash
uv run python -m experiments.real_repository.first_check . \
  'Speed up indexing without changing which imports count' \
  --symbol 'symbol:src/anaxigraph/indexing/python.py#_import_fingerprint' \
  --symbol 'symbol:src/anaxigraph/indexing/python.py#_outlives_its_call' \
  | jq .caller_checks
```

Look at the first call site in each other file for each function. The report
shows up to 20 such pairs, including the reasons for the suggested checks.
`files_pytest` proposes at most three files. It favors tests that call the
function, then tests linked to a caller, then a nearby `test_<caller>.py`
with a matching name. A `name_hint` has no resolved link to that caller.
The script never runs pytest. Review the arguments and run them in the
environment belonging to the checkout under test.

Inspect functions in `without_caller` and callers counted in
`without_test_link` separately. Same-file and
unresolved calls are outside this search. A link to a test file cannot
tell which paths it exercises. Keep the full suite and consumer checks.

## Which calls need different arguments?

With the [two directories above](#which-tests-use-the-function-i-plan-to-change),
inspect the current arguments against both versions of each changed function.

```bash
uv run python -m experiments.real_repository.first_check "$out/after" "$task" \
  --before "$out/before" | jq .function_edits.arguments
```

Each mismatch names a caller, line and function. The current argument count
and keyword names fit the earlier declaration and fail the edited one.
Check `caller_edited` before attributing the problem to a particular edit.
The search includes every resolved line outside the defining file, even if
the caller list shows an earlier, compatible call. It shows at most 20
mismatches and counts the rest.

Review `unsupported_functions` and `uncompared`. Decorators can change
which arguments work. Unpacking can supply missing arguments. Calls on one
line must agree on positional count and keyword names. A call that already
fails against the earlier declaration needs separate investigation.
This experiment ignores types and values, never invokes the functions and
cannot establish that a call runs. Keep checking behavior and consumers.

## Does mypy check these callers?

With `--symbol` or `--before`, inspect `caller_checks.mypy` in the
[first check](#which-tests-use-the-function-i-plan-to-change). For example,
use the two local copies from that section.

```bash
uv run python -m experiments.real_repository.first_check "$out/after" "$task" \
  --before "$out/before" | jq '.caller_checks | {callers, mypy}'
```

`outside` counts distinct Python callers outside every path in
`[tool.mypy].files`. The comparison includes callers beyond the first 20
shown. The proposed `argv` keeps all declared paths and adds up to three
files, preferring non-test paths and then sorting by name. The report
includes a call site for each suggestion. Check `unsupported` for paths
that cannot be included safely.

This trial handles up to 50 literal mapped paths in the root
`pyproject.toml`. A competing mypy configuration, plugins, globs, module
or package lists, or a stale manifest can leave `argv` empty. Review the
arguments and configuration before running any check in a trusted project.
Compare the original and proposed commands on both versions using the
project's environment. Look for new errors. Imports can already bring a
caller into scope and CI may supply different arguments. A passing type
check leaves the behavior and required consumer checks to verify.

## What should I run after editing a test?

From V2, give [edited_checks.py](edited_checks.py) the working directory. For
example, after editing a test in V2 itself, run

```bash
uv run python -m experiments.real_repository.edited_checks .
```

The experiment compares the files currently on disk with the Git commit in
`baseline_revision`. It sees staged and unstaged edits together, including
new untracked files Git would list. It leaves the index alone. Reverting
an edit on disk can therefore hide a change that would still be committed.
Review the staged diff separately. It reads original Git blobs directly,
so checkout filters or line endings can make a file look changed.

The experiment only suggests arguments. It never imports the project or
runs a test. To compare plain folders, use a different starting point or
replay a committed edit, give the original directory first. This form
reports the original snapshot ID in `baseline`. For example, replay V2's
Git inventory edit from two temporary local clones.

```bash
out=$(mktemp -d)
git clone -q --no-checkout --local . "$out/before"
git clone -q --no-checkout --local . "$out/after"
git -C "$out/before" checkout -q --detach 2cfdeef
git -C "$out/after" checkout -q --detach c8eb27b
uv run python -m experiments.real_repository.edited_checks "$out/before" "$out/after" \
  > "$out/checks.json"
jq '{edited_pytest, files_pytest, other_test_paths, capture_notes}' "$out/checks.json"
```

Review the argument lists before running either in the edited project's own
environment. `edited_pytest` names new or changed test definitions, including all
parameter cases. `files_pytest` includes the other checks in those files. A null
command means no candidate. Never treat it as a passing result.

The experiment compares parsed definitions, including function decorators. It
recognizes `test_` functions and direct methods of `Test` classes in conventional
`test_*.py` and `*_test.py` files. A shared fixture, a class decorator or external
data can change behavior without editing any of those definitions. Check the
supporting paths and capture notes. Custom collection, inherited tests and aliases
can change what pytest actually runs. Keep the full project and consumer checks.
See the [paired trials and limitations](../../docs/verification-plan.md#what-if-the-developer-has-already-edited-a-test).

## Can I reproduce a failed pytest job locally?

Use [failed_checks.py](failed_checks.py) from V2. Give it a clean checkout of the
failing commit and the **job** number from GitHub Actions. For example, while
the [job log](https://github.com/hcekne/anaxigraph-v2/actions/runs/42958526171/job/130319288562)
is available, run this from V2 with a signed-in `gh` CLI.

```bash
out=$(mktemp -d)
git clone -q --no-checkout --local . "$out/failed"
git -C "$out/failed" checkout -q --detach 6dbd18521
uv run python -m experiments.real_repository.failed_checks "$out/failed" \
  --github hcekne/anaxigraph-v2 130319288562
```

For a job still running, the same command can [preview a completed failure](../../docs/verification-plan.md#when-can-an-agent-read-the-error).
An empty `preview_steps` means no failing step has finished yet. Otherwise
the numbers identify the successful checkout and up to ten completed failing
steps. This requires one earlier step named `Run actions/checkout@…`.
The preview digest covers the joined step logs. Recheck after the job ends
for the complete log. The reader makes one request for metadata and one
per required log each time you invoke it. It does not poll.

To replay saved evidence, replace the last line with
`--local /path/to/job.json /path/to/job.log`. Supply the job metadata and raw
timestamped log for that job. Keep them outside the checkout. A partial log with
in-progress metadata gives a preview. A completed job must have failed.

Review the output before running anything in the failing project's own environment.
`cases_pytest` suggests functions with all parameter cases. `files_pytest` covers
the other cases in those files and can help diagnose a collection error.
The reader recognizes V2's early notice and the pytest short summary. It checks
the job times, one logged Git checkout hash and the local revision. Logs can
contain misleading output, and two simultaneous jobs can use the same source.
These checks cannot authenticate a supplied log or reproduce the runner environment.

The experiment requires the `git log -1 --format=%H` line and its result, a log
of at most 16 MB, conventional paths relative to the repository root and the
same pytest naming conventions as the edited-test experiment. Inspect the job
directly for other formats, missing commands, unmatched reports or a different
revision such as a merge commit. Keep all consumer and delivery checks.
See the [replays and costs](../../docs/verification-plan.md#can-we-reproduce-the-failure-locally).

### Which checks could I run before pushing?

From this V2 checkout, inspect a workflow in the project you are editing.
This works offline and includes local edits.

```bash
uv run --offline python -m experiments.real_repository.local_checks . .github/workflows/ci.yml
```

Replace the first dot with the checkout path. The workflow path is relative
to that checkout. Read `steps` in declaration order. Open the workflow at
`line` and review any `argv` before running a check from the project root.
The reader keeps repeated checks, marks explicit conditions and matrices,
and reports why other steps need inspection. An `inspect` path points to
a possible definition such as `tox.ini`. It does not establish what will run.

The reader shares the [failed step](#which-static-checks-failed) rules.
It also recognizes the starter's `.venv/bin/ruff` spelling and `.venv/bin/mypy`.
It does not install tools, run project commands or contact GitHub.
Check `partial_evidence` and the omitted job and step counts. Even with
all steps listed, a long script may be incomplete. A literal command can
run project code, change files or require setup. Keep the full CI checks.
See the [local trials](../../docs/verification-plan.md#what-can-we-catch-before-pushing).

### Which static checks failed?

Add `--steps` to a GitHub lookup to request the workflow location and a
suggested argument list for each completed failed step. Use the job ID
from the Actions URL and a clean checkout of that job's revision.

```bash
uv run python -m experiments.real_repository.failed_checks "$checkout" \
  --github "$owner/$repo" "$job" --steps
```

Look in `static_checks.steps`. Each `line` points to the start of the matching
workflow step. A null `argv` includes the reason to inspect the job manually.
The reader checks the run attempt, the logged checkout revision, checkout
and step positions, working directory and Bash command header. It needs a
unique job at those positions and an untruncated list of jobs and steps.
It recognizes literal Ruff check and formatting checks, mypy, Node checks
and tests, and Python scripts named `scripts/quality.py` or `scripts/check_*.py`.
The command can start with `uv run`. The project must have the required tools
and environment. Review the suggestions, especially project scripts, before
running them. Never execute raw job logs.

This option reads the checkout and individual failed step logs even after
completion. It makes an additional request for the workflow run attempt.
With an active job the report can still change. A completed failure in a
later step may add more checks. Keep the ordinary full-log lookup for pytest
cases in complex steps. For the [V2 trial](../../docs/verification-plan.md#can-we-use-the-time-before-the-job-ends),
running all nine known static checks locally was faster than querying GitHub.

## Can earlier commits suggest a test?

If you know which source files you intend to change, add their current paths to the
first-check comparison. To repeat [case 1](../../docs/evidence/test-history.json) at
the point before the fix, run from this repository with its Git history available.

```bash
set -eu
out=$(mktemp -d)
git worktree add --detach "$out/source" b012597
uv run python -m experiments.real_repository.first_check "$out/source" \
  "Keep navigation and cached consumers when a file appears or disappears" \
  --changed src/anaxigraph/analysis/test_selection.py > "$out/prior.json"
jq '{revision, names, history, planned, first_pytest}' "$out/prior.json"
git worktree remove "$out/source"
```

`history.suggestions` lists up to three test files most often edited with any given
source file. Each commit counts once. Ties favor alphabetical order. The experiment
reads up to 1,000 non-merge commits through the checkout's revision and ignores
commits touching over 30 files. Check `status` and `through_revision`. A shallow clone
can hide earlier changes. `history.reranked` sorts the first three name matches by
the same counts, keeping search order for ties. Neither changes `first_pytest`.

When you know which source files will change, pass them with `--changed`.
`planned.first_pytest` gives a separate command. Among the test name matches,
it promotes one file with a direct reference to a supplied source module.
Check `planned.direct_sources` to see which ones. The map excludes modules it
classifies as tests from the source list. This can exclude some libraries too.
If no direct reference matches, `basis` says `names_only`. With no usable match
it says `no_match` and the command is null. Run it yourself if appropriate.
The reference does not prove execution or replace checks other components need.

For a line to inspect **inside that first file**, look at `planned.call_example`.
`call_line` is the earliest direct call from an identified test to a function
in one of the planned Python modules. `target` identifies that function.
`test_count` counts distinct calling tests in the file. Repeated calls from
one case count once. Fixture and helper calls alone produce no example.

`planned.first_pytest` still checks the whole file. The optional
`planned.call_example.pytest` focuses on the one example, including its
parameters. In the [file-reader trial](../../docs/verification-plan.md#where-in-the-suggested-file-should-i-look)
the single case missed three encoding failures that the file caught. Verify
collection and use a clean checkout or [a fresh Python cache](../../docs/usage.md#recording-after-a-quick-edit)
when trying these commands.

The [history trial](../../docs/verification-plan.md#can-earlier-edits-point-to-a-useful-first-test)
exposed production modules named like tests. Since the ten-fault trial, name search
requires a `test_*.py` file with an indexed `test_` function at module level or under
a name starting with `Test`. This approximation can miss generated tests or custom
discovery rules. Check actual collection before relying on a command.

## Can I use a map I already have?

If you know the source paths and have a trusted local AnaxiGraph database
for this checkout, request just the planned test. For example, from V2
after `prepare` using the default database, run

```bash
uv run python -m experiments.real_repository.first_check . \
  "Keep file size and encoding checks during source capture" \
  --changed src/anaxigraph/indexing/discovery.py \
  --plan-from .anaxigraph-v2/knowledge.sqlite
```

Use `planned.first_pytest` to try the whole file. The experiment never
runs the tests. It reads the checkout again and reuses compatible
structural facts in memory. Look at `snapshot_id` and
`indexing.modules_parsed` to see which version it checked and how many
modules needed parsing. Your database and task baseline stay as they were.
The experiment uses the default file scope, even if you excluded files
when creating the map.

Add `--record path/to/unit.json` to compare against a passing full run
of the same revision and files, including case fingerprints. The
[retry example](#which-check-would-actually-catch-a-bug) shows the complete command.
`planned.observed.matches` lists up to three test files that ran or read
one of the named sources, in order of how closely the names match the task.
Each `pytest` array starts in `planned.observed.run_root` relative to the
checkout. The reported seconds measure cases in that suite. A separate
test command also pays for startup. Keep the static suggestions and
follow up with all required checks, including separate consumers.

A missing map, an unreadable schema or a map for another path produces
an error. Omit `--plan-from` to start fresh or to compare owners, history,
specific functions or an earlier checkout. The
[timing trial](../../docs/verification-plan.md#does-an-existing-map-get-me-a-test-result-sooner)
includes the cost of creating the map.

## Which test reached the line I plan to edit?

Before editing an existing line, compare tests that ran any line of its file with tests
that ran that particular line. Use the original checkout and the raw **passing** reports
from [recording pytest](../../docs/usage.md#tests-for-a-change), including worker files
beside the reads report. The compact CI record lacks individual line contexts.

For the [first example](line-check-cases.json), set `source` to the clean V2 checkout
at `944a783` where pytest ran and `out` to its report directory. Run from this repository.

```bash
uv run python -m experiments.real_repository.line_check "$source" \
  "Only the workflows of the job that runs a suite count as its CI setup" \
  src/anaxigraph/application/selection.py 232 \
  --coverage "$out/unit.coverage" --reads "$out/reads.json" --junit "$out/junit.xml"
```

Paths and line numbers refer to the original checkout, starting at line one. Set
`--run-root backend` if pytest ran in `backend/`. Each result gives pytest arguments for
one function with all its parameters and for its whole test file. Run from `run_root`
in the project's own test environment. A null result means no matching call was observed.
The experiment never runs the suggested commands or changes the required checks.

Both rankings search test paths, classes and function names with BM25. Ties favor lower
total JUnit time across all parameters, then alphabetical order. Only pytest call contexts
with matching JUnit identities count. A setup hook or an import alone earns no credit.

To [repeat the comparison](../../docs/verification-plan.md#does-knowing-the-line-help),
freeze both answers for all 15 cases using only the task, path and line. In a separate
clean checkout replace the unique `current` line with `prior`, run each distinct suggestion
and restore the file between commands. Compare all test identifiers with the clean run.
As a separate check, find module-level `test_*` functions with added lines in that commit's
`tests/` diff, including decorators. Run those still present under the same path and name
as a group against the same reversion. The original commit is known only in hindsight.
