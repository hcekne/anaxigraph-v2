# Using AnaxiGraph during development

AnaxiGraph is most useful when its understanding influences a real change. Use it to find the
right owner, reuse existing behavior, evaluate a smaller public interface, and choose the checks
that belong to that change. Ask for a deeper review when you want a second opinion on an area,
then give the findings you accept to the coding agent as concrete work.

## Install and run

AnaxiGraph requires Python 3.11 or newer. These examples use
[1.3.0 from PyPI](https://pypi.org/project/anaxigraph/1.3.0/).
See the [release notes](releases/1.3.0.md) for changes and upgrade checks.

```bash
uvx --from anaxigraph==1.3.0 anaxigraph scan --repo /absolute/path/to/your/repo
uvx --from anaxigraph==1.3.0 anaxigraph status --repo /absolute/path/to/your/repo
uvx --from anaxigraph==1.3.0 anaxigraph serve --repo /absolute/path/to/your/repo
```

Open `http://127.0.0.1:8766`. Scanning uses no models; Mapping and other model workflows require an
authenticated, installed Codex or Claude CLI. For a persistent executable:

```bash
uv tool install 'anaxigraph>=1.3.0,<2'
anaxigraph scan --repo /absolute/path/to/your/repo
uv tool upgrade anaxigraph
```

The installed requirement permits later stable releases. To keep an exact version, use the pinned
`uvx --from` form instead. Restart dashboard and MCP processes after upgrades. For source development,
run `uv sync --locked` in this repository and prefix commands with `uv run`; from another directory,
use `uv run --project /absolute/path/to/anaxigraph-v2 anaxigraph ...`. Always set `--repo`.

The dashboard's Repository chooser switches each browser tab independently. Add a local checkout
by its absolute path; its map, settings and saved analyses stay separate. The service's configured
MCP repository does not change when you switch the browser. The overview counts all mapped modules
and their source lines, excluding blank lines and comments. Structural refresh runs in the
background; reopening the page reconnects to its progress and the previous map remains available
until a new scan is saved. It does not start a semantic Mapping workflow or make model calls.

Open **Make a change** to draft a task and file list while the map loads.
The draft stays in this page through a retry or manual refresh. Actions
become available once the map is ready. Use **Prepare change brief** to
submit your task. Reloading the page or switching repositories can lose
an unsent draft.

Evals & Benchmarks is a maintainer facility for developing AnaxiGraph. Its assets live under
`experiments/dashboard_evals`, outside the distributed application. It appears when a trusted
AnaxiGraph source installation analyses an AnaxiGraph checkout; ordinary project dashboards and
wheel installations omit it. The evidence ledger remains available through the CLI and API.
The raw JSON task debugger also lives there; independent request/submit operations remain
available through CLI, MCP and HTTP for every project. Normal workflow controls stay in each dashboard.

## Upgrading from 1.2.0

Keep the database and existing baselines. Stop processes using the installation you
are replacing, then run the upgrade and check the result.

```bash
uv tool upgrade anaxigraph
anaxigraph --version
```

If an exact pin keeps you on 1.2.0, run `uv tool install 'anaxigraph>=1.3.0,<2'`.
Update separate CLI and MCP pins, then restart the affected processes. Use
`prepare` on a familiar task and look for `first_checks`. It can be null if
the task has no strong matches in test files.

## Upgrading from 1.1.0

Back up the local `.anaxigraph-v2/` folder and any shared `anaxigraph/record.json`.
Stop the processes using the installation you will replace. If your uv tool
installation allows newer versions, run the following commands.

```bash
uv tool upgrade anaxigraph
anaxigraph --version
```

If the version is still 1.1.0, replace the old exact pin with
`uv tool install 'anaxigraph>=1.3.0,<2'`.
Update any separate `uvx --from` or MCP pin to `anaxigraph==1.3.0`.
Verify `anaxigraph --version` in the environment each process uses, then restart it.

The first map refresh may take longer while the parser rebuilds file facts.
Use the same Python version for recording and selection. Get the new recorder
directory with `anaxigraph tests --recorder` and [record a fresh full run](#tests-for-a-change)
with the new CLI and recorder together. Older records lack the case inventory
needed to narrow tests after edits. Keep existing CI and consumer checks.

## Upgrading from 1.0.0

For a persistent uv tool, replace any old version pin and check the installed command.

```bash
uv tool install 'anaxigraph>=1.1.0'
anaxigraph --version
anaxigraph tests --help
```

The test selector requires 1.1.0 or later. This command also accepts 1.3.0.
Running `uv tool upgrade anaxigraph` can leave 1.0.0 installed because [uv keeps the original
version constraint](https://docs.astral.sh/uv/concepts/tools/#upgrading-tools).
After the install above, use `uv tool upgrade anaxigraph` for future upgrades.

For a CLI or MCP launcher using `uvx --from`, change its exact pin to
`anaxigraph==1.3.0`. Restart the dashboard or MCP processes that use the updated
installation or launcher.

If you used `ci-plan` or the `ci_plan` MCP tool, record a full pytest run and switch to
`anaxigraph tests` or `tests_for_change`. The new selector uses observed test activity.
[Record a suite and check its predictions](#tests-for-a-change).

## Upgrading from 0.9.x

1.0 is a replacement implementation with breaking CLI, MCP and state boundaries. Existing scripts,
plugin commands and client configurations need updating. Commands such as `up`, `understand` and
`plan` are not 1.0 commands; start with `scan`, `serve`, and the current `--help`. Configure stdio MCP
with `uvx --from anaxigraph==1.3.0 anaxigraph mcp --repo /absolute/path/to/your/repo` and verify an
actual `scan` or `prepare_change` call. The [README](../README.md#connect-a-coding-agent) shows the JSON.

Before trying 1.0 on an existing checkout, stop the old service and back up its local database,
configuration and tracked `anaxigraph/` records outside that checkout. Preserve the old records
before exporting new ones into the same folder. 1.0 uses `.anaxigraph-v2/knowledge.sqlite` locally
and `anaxigraph/record.json` for portable analyses. It does not import legacy 0.9.x database or record
schemas automatically. Unsupported portable formats are rejected and preserved; compatible V2
portable records can be reused when their source and analysis identities match. Scan to build a
new structural map, then run Mapping or selected reviews to build new understanding.

After backing up state, [replace the old uv tool pin and verify the new command](#upgrading-from-100).
Reconfigure and restart services separately.

Python/PYI parsing is supported. JavaScript and TypeScript files are read for their imports,
exports, top-level declarations and the uses of those names; types are not checked, member calls
are not resolved and path aliases are not followed. Other languages are fingerprinted only. The
replacement selectively implements useful capabilities; it does
not restore the legacy feature set or promise compatibility with old workflow outputs.

If an existing workflow still needs 0.9.x, temporarily run the old pinned package without replacing
your installed 1.0 command:

```bash
uvx --from anaxigraph==0.9.1 anaxigraph --help
```

Use the [legacy documentation](https://github.com/hcekne/anaxigraph/tree/v0.9.1) for its commands
and keep its state separate. Previous PyPI releases remain available; a package upgrade does not
migrate an already running legacy service.

## Everyday agent loop

1. **No scan is needed.** `prepare_change`, `assess_plan`, `validate_change`, `inspect`,
   `modules`, `reviews`, `tests_for_change` and new `analysis_request` calls read the checkout
   as it is: a file edited since the last call is read again, and only the files its change can
   affect are linked again. The first call reads the checkout once. A new worktree
   can start from facts saved by another worktree of the same repository.
   [Moving a project](#moving-a-project) can preserve this work too.
   Use `scan` for an explicit refresh and report.
   Its `map_health` counts the imports between the checkout's own files that were linked and
   the source files left unread, and a `warning` there means dependency, consumer and test
   answers are incomplete. Structural reading uses no model calls. If semantic understanding
   is wanted and missing, run Mapping; compatible unchanged understanding is reused.
   A first manual annotation request also initializes the structural map. Review kinds that need
   current semantic briefs still require Mapping; structural refresh does not invent understanding.
2. **Prepare** a substantial task with `prepare_change`. Keep its baseline and task identity.
   [Version 1.3.0](releases/1.3.0.md) adds `first_checks`. Read these first when the
   behavior may live in another package. Up to three test files can match task words or a
   quoted command such as `publish-index` or `--preview-only`. Inspect the line and follow
   relevant `unresolved_imports` in the dependency. A matching file may exercise a
   different feature. Verify the actual behavior and test collection. These leads remain
   separate from observed links in `tests` and recorded execution in `test_reach`.
   The `design_brief` includes questions to answer before planning and any closed
   families near the task (see [component principles](component-architecture-principles.md)).
   It then names likely owners, contracts, test links and relevant saved recommendations.
   Where a test run was recorded (see [Tests for a change](#tests-for-a-change)), `test_reach`
   estimates the share of recorded test time for an edit inside a function or at the
   top level of each likely owner. Where the second figure is much higher, introducing a
   name closer to its users may cost less to test. `assess_plan` does the same for named files.
   Each estimate includes existing changes to that file. When a function ran during import,
   its effects can reach other modules. In that case even a body edit counts like a top-level
   change. Changes to cached results or other shared state can also widen the actual selection.

   Read `current_checkout` alongside those estimates. It gives the recorded Git revision
   when available, the number of inputs that differ and the selection across **all** those
   differences. A shared setup edit can require every test even when the planned function
   edit alone looks cheap. See `everything_because` for the first reason and `tests` for
   the full selection. An unchanged checkout can have no tests selected even when the
   next edit will need many. Keep the required CI checks in either case.
   Use `inspect` to expand a module or saved review; `inspect("charter")` returns the general principles.
   Entity inspection starts compact; follow `next_offset` to page relationships, or pass `full=true`
   for complete entity annotations and contracts. Plan assessment returns changes and decisions;
   `include_brief=true` explicitly repeats the preparation brief.
3. **Assess the plan** before a substantial edit. `assess_plan` continues the prepared task even
   when its description is reworded. In 1.3 pass up to 100 relative paths. Check `verification`
   for possible entry points, files they mention and new directories to check for collection.
   Review the project's own instructions and CI. Confirm the focused test fails for the
   intended reason, then run the required suites against the final change.
   Adopt, defer or reject relevant material architecture findings
   from a review, with a reason. An extension-point finding, for a plan that adds a member to a
   family by editing its registrar, is advice under `architecture.advisory`: nothing is required,
   and a decision you record remains visible at validation. A family is a set of modules in
   one folder whose classes share a base class or protocol; sharing a helper module is not one.
   An accepted recommendation is a decision to do work, not evidence that it is done.
   For a planned Python file, look for **Related test examples** in the dashboard
   or `test_examples` in the response. For example, `billing.py` may point to
   `tests/test_billing.py` when that file refers to the module and defines
   a test. Exact filename matches come first. If space remains, a private
   module such as `_billing.py` may point to `test_billing.py`. For
   `orders/totals.py`, look for `test_orders_totals.py` or `test_totals_orders.py`.
   Each group follows plan order and each example needs a direct reference.
   Inspect the example before adding a regression case. Up to three appear.
   Each entry gives the test file, an example line and `argv` to try from
   the checkout root in the project's test environment.
   A null result means the reader found no matching example under these
   conventions. Pytest discovery can differ. Keep all required checks.

   Assessment shows up to twelve required decisions per batch, with total/resolved/remaining
   counts. Submit that batch and assess again for the next one. Decisions survive process
   restarts and optional trial-log pruning. Use `inspect("plan", full=True)` (CLI:
   `anaxigraph inspect plan --full`) to read the complete current task checkpoint.
4. **Implement and check** the change. Prefer local behavior and public-contract tests; include
   consumers when contracts, behavior, shared resources or configuration can affect them. Keep the
   project's required checks.
5. **Validate** the candidate against the original baseline. Supply check commands, exit
   codes and the candidate snapshot ID. Explain unresolved findings or missing checks.
   Review and recorded-test selection use the same captured snapshot. `checkout_current=false`
   means files changed during validation: completion remains unqualified, and the task baseline
   stays pinned. Validate again against the current files and supply matching check receipts;
   receipts for the earlier candidate remain stale. CLI output is a report; use its
   `completion_allowed` field to decide whether it qualifies the change.
   Validation compares observed private accesses, cycles and consumers with the pinned baseline.
   Files entering or leaving production/test analysis scope are labelled `scope_changed`,
   including cycles affected indirectly; reclassification does not establish an architectural
   improvement. Newly relevant concerns stay visible. The boundary summary gives rescoped
   paths and their total; `full=true` also expands its findings and rescoped-path lists.
   Its default `findings` show introduced, worsened, changed or improved observations; unchanged
   observations are counted in `findings_summary`. Changed evidence remains visible even when
   the count stays equal. New concerns precede improvements. `findings_truncated` reports the
   50-item default limit. Pass the returned `findings_expand` arguments, use CLI `validate --full`,
   or select **Include unchanged structural findings** in the dashboard for the complete list.
   This changes the display, not test selection, check status or the comparison baseline.
   Persisted proposal obligations remain unverified: neither a disposition nor the disappearance
   of a static warning establishes that the proposal's behavior was implemented.

Start a separate task with a new `prepare_change`. Use `continue_task=true` or an explicit
`baseline_id` when continuing across changed wording or commits. Scanning alone does not advance
the pinned baseline. To start over from the working files, pass `baseline_id="current"` (CLI:
`--baseline-id current`). The dashboard's **Start new change from current files** action uses this single capture;
it clears the previous task plan even when the files and task wording are unchanged. Ordinary
preparation keeps the original baseline. Status shows saved state and does not refresh source.
Source changes during a model run require a new run for the new snapshot; compatible accepted
batches are reused. Stronger models cannot fix stale inputs.
Cached batches and final reconciliation honor that same frozen workflow snapshot, even when
another scan advances the saved map. New requests refresh normally; old submissions remain bound
to their original capture.
Previously assessed obligations remain with the task after source edits. Reordering review findings
preserves their IDs, as does reuse of an identical scoped review; changing a finding's content
requires a fresh decision. A new task clears the local plan checkpoint. It is not part of the
portable analysis record.

### Moving a project

If you move a folder with its local `.anaxigraph-v2/knowledge.sqlite`, the
first call at the new path checks the files again. It can reuse structural
facts when the database has exactly one earlier checkout. Changed files
and affected links get fresh analysis. The original path keeps its own
baseline, annotations and reviews. Start a new task at the new path.
Both paths take space in the database.

A fresh Git clone normally starts without that local database. Keep it
private. Use [portable records](#cicd-and-portable-records) to share analyses.
AnaxiGraph ignores incomplete facts borrowed from another folder. If it
reports that the current map or a pinned snapshot is incomplete, preserve
the database. Restore a working backup for the original comparison or
prepare a new baseline in a separate database. A new baseline cannot
verify changes made before it.

## Reviews are requested, not scheduled

Model reviews cost one or more model calls per module, so run one when you want its answer and
scope it to the modules in play. Nothing in AnaxiGraph schedules them.

| Work | When it is worth asking | What to do with the result |
| --- | --- | --- |
| Structural reading | Automatic on every call; no model calls | Ownership, references and exact checkout identity. |
| Semantic Mapping | When you want written summaries for the modules you are working in | Read sentences first; expand only relevant details. |
| Patterns and architecture | Before or after reshaping an area, scoped to that area | Inspect useful proposals and turn selected ones into implementation tasks. |
| Fresh Eyes | A milestone or a change of direction where an independent design is worth its cost | Compare all three alternatives with requirements and current source before choosing changes. |
| CI/CD | When component boundaries, shared build inputs or workflows change, or CI is slowing down | Validate scope, improve the pipeline and update check declarations. |

A whole-repository run on a large codebase is a deliberate, paid action: Mapping and pattern
screening each take one model call per production module. Completed batches are saved
immediately; resume unfinished work instead of starting everything again.

If a mapping run stops, check the local progress and the portable file separately.
On an unchanged checkout, resuming can reuse an analysis saved just before the worker
stopped. A call interrupted before its result was saved may have to run again.
`record_exported` reports whether this attempt wrote `anaxigraph/record.json`.
Even a failed run can export partial work. If a retry fails to replace the file,
`export_error` explains why and the previous file can still be on disk. Fix the write
problem and resume the same run. A successful retry clears the error. Commit and push
the updated record separately if you want another checkout to receive it.

One workflow at a time can own a checkout. If a second client tries to start or
resume work while the first is queued or running, check the active run's status.
The rejected request leaves progress alone. A worker that exits or cannot save
its final status can leave an `interrupted` run. Fix any storage problem and
resume it from the same checkout. Separate clones have separate locks.

Default semantic Mapping covers executable production modules. Tests and inert namespace markers
remain in the structural map; use explicit module scopes or configuration `include_tests: true`
to annotate them too. Progress reports needed/reused/excluded module counts. Unchanged compatible
annotations need no model calls; explicit saved model and review choices remain part of reuse.
Contract citations also bind freshness: changing or removing their supporting files makes the
annotation stale locally and prevents import as current in another clone. Original saved content
remains intact. Legacy annotations citing external files need refreshed evidence; unaffected
source-only annotations retain their existing identities.
Python files with module-level test functions and imports from `conftest` also follow this test
policy, even with unconventional filenames. Full inspection records the source convention in
`test_basis`; this is not proof that a runner collected the file. Explicit test function names
and paths remain discoverable, and explicit review scopes include these files.

Pattern runs include catalogue screening, detailed review of selected opportunities, and focused
workers for boundaries, package/repository options, independent verification and CI/CD. Screening,
pattern detail and architecture workers receive the selected modules' implementation alongside
graph facts and concise annotations. Missing neighboring implementation remains unknown. These
source copies are transient; saved reviews and portable records retain fingerprints, not another
copy of the code. Pattern runs do not run Fresh Eyes. Fresh Eyes receives behavior summaries rather than current source or topology,
and keeps three design alternatives at subsystem and product levels.

Current material Pattern findings (ratings 2–3) appear in `assess_plan` alongside architecture
findings. Record adopt, defer or reject with a reason. Optional, unknown, stale and unrelated
findings do not require decisions. Preparation and assessment use the same proposal IDs;
validation retains those decisions as intent and leaves implementation unverified.

Saved scoped advice stays available after unrelated edits when its inputs, relevant resources and
validation still match. Review listings retain the original `snapshot_id` and show the
`checked_snapshot_id` used to verify applicability. `current` means matching inputs, not a new
model review or verified implementation. Source, policy, cited-document or relevant resource
changes can make it stale. Reading availability does not rewrite the original capture.
For architecture tasks, preparation includes a compact reference to all three Fresh Eyes options
alongside its two highest-ranked material proposals. Product reviews rely on saved child results,
so pruning transient request packets does not discard their validity.

Defaults use Luna/low for mapping and discovery, and Sol/medium for selected details and positive
architecture/CI finding review. Existing explicit model choices are preserved. Global ordered
review passes intentionally replace dedicated finding reviewers; the effective policy is shown
in settings and run status. A blank timeout means unlimited waiting, while a finite value sets a
per-call deadline. Inspect measured attempts and failures before changing models or concurrency.

## Instructions for your project's agents

Adapt this block for the target repository's `AGENTS.md` or equivalent instructions:

```text
Use AnaxiGraph for substantial code changes:
- Prepare the task before editing; no scan is needed first. Keep the original baseline.
- Inspect likely owners, public contracts and relevant saved recommendations. Reuse existing capabilities.
- Assess substantial plans. Record adopt/defer/reject reasons for material architecture findings.
- Keep components cohesive, public interfaces small, implementation details private and tests independently runnable.
- After editing, execute the appropriate project checks, then validate against the original baseline.
- Run Patterns or Fresh Eyes only when asked or when you want a second opinion; scope the run to the modules you are changing.
- Revisit CI/CD when architecture or shared build inputs change. Use declared check inputs; widen for contracts, consumers and unresolved impact.
- Turn accepted recommendations into concrete tasks. Report what was changed, deferred or rejected and why.
- Report whether AnaxiGraph helped: which advice you used, what it changed, wasted output/calls, and anything important it missed.
```

Reviews are a team decision. You can ask an agent to conduct a review and implement selected
improvements in one task. It should inspect source, test the change and report the actual result.

## Tests for a change

AnaxiGraph can say which test files a checkout needs, from a record of what each test ran and
read. Your project produces the recording by running its own suite; AnaxiGraph never runs tests.

Start a recording before testing, then run your suite with per-test coverage and the reads
recorder. Starting captures source fingerprints and leaves any saved map alone.
The recorder fingerprints the finished coverage and JUnit outputs. Saving the
results refreshes the map and checks the source again before replacing the previous
record. Keep generated reports outside source inputs. This first example assumes a
clean checkout without restored Python caches. For a reused checkout, apply the
[cache settings below](#recording-after-a-quick-edit) before starting pytest.

```bash
(
  anaxigraph record-tests --start --suite backend --scope backend/ || exit 1
  anaxi_recording_dir="$PWD/.anaxigraph-v2/recordings"
  export ANAXIGRAPH_RECORDING="$anaxi_recording_dir/backend.json"
  export ANAXIGRAPH_READS="$anaxi_recording_dir/backend-reads.json"
  export COVERAGE_FILE="$anaxi_recording_dir/backend.coverage"
  recorder=$(anaxigraph tests --recorder) || exit 1
  result=0
  (
    cd backend || exit 2
    PYTHONPATH="$recorder" python -m pytest tests \
      -p anaxigraph_reads --cov=app --cov=migrations --cov-context=test --cov-report= \
      --junitxml="$anaxi_recording_dir/backend-junit.xml"
  ) || result=$?
  if (( result > 1 )); then exit "$result"; fi
  anaxigraph record-tests --coverage "$COVERAGE_FILE" \
    --junit "$anaxi_recording_dir/backend-junit.xml" --reads "$ANAXIGRAPH_READS" \
    --suite backend --scope backend/ --run-root backend || exit 1
  exit "$result"
)
```

This Bash example saves completed runs even when a test failed. It returns the
pytest exit code after a successful save. A setup or recording error fails the step.

A complete recording covers one pytest invocation, including its declared pytest-xdist workers.
Missing, interrupted or mixed worker reports, source changes detected during recording
or processing and replaced output files leave the last valid record intact.
Use the full suite command. The recorder flags individual test IDs (`::`) and
cases pytest reports as deselected, including through `-k` or `-m`. Such runs
cannot replace a full recording. A replacement that omits a previously
recorded case in an unchanged test file also stops before writing. Use a
separate suite name for a different set of tests. On a first run, or a clean
runner without a previous record, AnaxiGraph cannot tell that a directory
was left off the command. Review the collection paths and exclusions.

Early termination such as `--maxfail=1` is
incomplete even when pytest exits with an ordinary test-failure status. Source identities are
checked before and after testing and again when saved; this is project-produced evidence,
not independent attestation of execution or complete behavioral coverage.

`record-tests` answers with what the record is worth. `every_change` estimates the share of
test time common to any edit. `whole_suite_because` explains rules that force all tests,
including an unverified recording. The denominator, `recorded_seconds`, adds the recorded
durations of test files still present. New tests have no recorded cost yet. With no
measured time, shares are null. Runner setup and parallelism also affect the actual wait.
`loaded_but_not_measured` counts, per folder, the code other than tests that the run loaded
without coverage measuring it; name those folders with `--cov`, and with `--scope` where they
lie outside the suite's folders, and record again. Until then a change to any such file
selects the whole suite. A test that read the file as text cannot identify all the tests
that ran its code.

Coverage shows the code each test ran. Name every folder the suite loads code from with
`--cov`, also one that a tool loads by path, such as database migrations: coverage then lists
the files no test loaded as well, and a file it was not measuring cannot be told from those.
Test files and their helpers need no measuring: a changed one stands for itself and for the
tests that import it, also when it is a helper that started a process.
The reads recorder adds what coverage cannot see: the files a test read as data, the folders
it scanned, whether it started another process, and which modules the run loaded at all. It
uses the standard library and pytest, so it runs in your test environment without
AnaxiGraph installed there; `anaxigraph tests --recorder` prints its folder. It writes
`.anaxigraph-reads.json` where the run started (`ANAXIGRAPH_READS` names another place), one
file per worker under pytest-xdist, and takes the nearest folder with a `.git` entry as the
checkout (`ANAXIGRAPH_ROOT` names it where there is none). Separately launched or multi-machine shards need a shared completion protocol before their
combined reports can qualify a narrow selection; the current recording contract does not
provide that protocol.

For direct children launched with the same Python interpreter, optionally set
`ANAXIGRAPH_TRACE_CHILDREN=1` before pytest. Children that inherit the recording environment
report source loads, data reads and further process starts into one bounded 10 MB log beside
the reads report. Only children that exit before the parent seals its report can replace its
opaque-process fallback. A module that started a process the recording could not see into
stands for its other tests too when it has a function that caches or sets shared state, since
those tests may share the result; a test helper or `conftest.py` that started one stands for
the tests that use it. Code that keeps nothing beyond the call stands only for the tests that
started the process. A result kept some other way, such as in a module-level dictionary changed
in place, is not seen: the whole suite on the main branch remains the safety net.
This adds no dependency to the child and does not inject recorder settings into cleaned or
independently configured environments. Crashes, forced termination, missing or late receipts,
isolated startup (`-I` or `-S`), existing startup customizations and unobserved descendants keep
conservative selection. Pytest-xdist's controller startup is still unobserved and keeps the
whole-suite fallback; child tracing does not yet make parallel runs select narrowly.

Executable `.pth` files and custom Python startup modules can read inputs before the recorder
loads. Such a parent run requires the full suite; such a child retains the launching tests'
opaque-process fallback. Path-only `.pth` files and an exactly reviewed, inactive coverage
initializer remain compatible. Changed or active startup code is not assumed harmless.
The Python that Debian and Ubuntu ship has such a startup module (`sitecustomize`), so a
recording made with it selects the whole suite for every change. Record with a Python that has
none: the one `actions/setup-python` installs in CI, or one from `uv python install`.
Source that Python opens to print a line of a traceback or a warning is not counted as data
the test read: the code it belongs to ran in the same test.
Older observation records remain readable but require a fresh recording before narrowing checks.
Refresh records that lack `provenance.unfiltered` or individual case fingerprints,
including earlier v3 records. A run with JUnit skips, including expected failures
reported as skips, also keeps the full suite after edits. Keep the
normal full verification command even when a selection looks small.
Observation format v3 records the source filename of executed code as well as importer reads.
This covers warm bytecode, external cache directories and modules loaded without a persistent
`sys.modules` entry. V1/v2 recordings are retained, but require full checks after a change until
refreshed; their cache-name observations could miss an affected test.
Refresh the whole recorder folder from the current AnaxiGraph installation before recording again.

`--scope` names the folders the suite depends on, and `--run-root` the folder it ran in. The
record lands in `.anaxigraph-v2/test-records/`; carry it between machines as a CI artifact.
Use `--scope .` for the whole checkout, including root-level modules; relative folder paths are
normalized. Older records with ambiguous scopes require full checks after edits until refreshed.
Source-based test-role hints never remove recorded runtime consumers from this selection.
A worktree without one uses the record of the worktree that recorded most recently.

Module inspection also shows recorded file-level test consumers, with pagination, baseline
provenance and changed-source/test indicators. The dashboard links those tests from the module
panel. These observations help examine coupling; they are not complete current CI scope.

Ask with the `tests_for_change` tool, or in CI with `anaxigraph tests --paths`, which prints one
test file per line and nothing when the whole suite is needed. The record is compared with the
checkout itself, so everything that differs from the recorded run counts and the selection
widens by itself as the record ages. MCP replies show up to 200 paths per suite by default.
When `test_files_truncated` is true, pass `full=true` to `tests_for_change` for the complete list.
`validate_change(full=true)` and CLI `validate --full` also expand test lists. The selected count
and test obligations are the same in both views. A test file is selected when:

- a recorded test in it executed a changed source file, including executable Python under `docs/`;
- it read a changed file as data, wherever in the checkout that file is, or scanned the folder
  a file appeared in or left. Code that reads a file once and keeps it serves other tests
  without reading again, so the tests that ran the code which did the reading are selected too;
- what a changed file does at import changed (module-level values, signatures, class bodies,
  cached functions, functions that set shared state, and any function the recorded run saw
  running outside a test), and the test imports the file or executed a module that uses it.
  The same holds again for every module whose own import-time code uses the file, since such
  a module passes the change on to its own users. Data read while a module was imported
  counts as part of that module. This rule applies to any change to a new module.
- it changed itself or is new, a helper it imports changed, or a `conftest.py` above it changed;
- the record cannot name its inputs. A test that ran only pytest setup code and made no
  recorded reads still qualifies. AnaxiGraph recognizes modules containing `pytest_*`
  functions, `@fixture` or `@pytest.fixture` decorators and decorated functions in
  `conftest.py`. An edit to that setup still selects the tests that executed it.
- it started a process whose reads are not seen (a `git` command working outside
  the checkout does not count). The tests of a measured process-starting helper also run, since
  it may keep the result for later callers. These run whenever anything changed. An opaque
  start outside a test, or in code coverage did not measure, requires the whole suite.

The whole suite is selected, with the reason, when a changed input cannot be attributed:

- a file other than `.py` appears or disappears inside the suite's scope. This also covers
  non-Python files under `docs/` and `.md`, `.rst` or `.adoc` guides anywhere in the checkout.
  A navigation test can ask whether a guide exists without opening it or listing its folder.
  Even if one test opened the guide, another may depend only on its presence. The separate
  workflow rule below still applies.
- a file inside the scope that nothing in the recorded run read, such as a container file,
  or a file the test run itself read;
- a dependency list or lock file inside the scope or an ancestor folder (`requirements*.txt`, `constraints*.txt`,
  `pyproject.toml`, `setup.py`, `setup.cfg`, `Pipfile`, `*.lock`): the suite is installed from
  it before any test runs, so a test that reads it does not stand for what depends on it;
- a local action under `.github/actions/` or a workflow under `.github/workflows/` can
  change the commands or environment before a test starts. Inside GitHub Actions,
  AnaxiGraph follows `GITHUB_WORKFLOW_REF` and local job-level `uses` calls. When it
  can follow the chain, `ci_workflows` lists the files treated as shared setup.
  Other workflows still select their recorded readers. A comment or a line of
  shell output containing `uses:` does not count as a call. When a file is missing,
  has changed since capture, cannot be parsed or exceeds the limits of 16 files
  and 64 KiB per file, every changed workflow counts as shared setup.
- a Python file that was removed: what still imports it is not in the record;
- a Python file listed as loaded but unmeasured, even inside the suite's scope.
- a module that nothing imports and whose folder nothing scanned, when it is new, was not
  measured, or changed what it does at import. Something other than an import statement loads
  such a file, and the record cannot say for which tests. The same holds when following the
  users of a changed file ends at such a module.

For content edits to existing prose, source in another language and files outside the scope,
the recorded readers still determine the selection, subject to the setup rules above.
A Python file that the recorded run did not load selects nothing.

A legacy record or one made without source-bound `--reads` remains readable, but selects the
whole suite when any mapped input differs or is absent from its baseline. Its underlying
coverage-only rules additionally mean: a changed file inside the scope that the suite cannot
import (data, configuration, source in another language) selects the whole suite; only a file that coverage
lists without a line counts as not loaded, which takes the `--cov` setting above.

Use the same Python implementation and minor version for recording and selection.
Switching from Python 3.11 to 3.12 or back rebuilds the map on the next read. An older
test recording stays available, but the parsers can describe the same code differently.
This can widen checks for function edits. Refresh the recording with the new interpreter
before comparing test costs. Python 3.12 can read `type Price = int` and track changes
to that public declaration. Python 3.11 reports a parse error for that syntax.

Run the whole suite on your main branch regardless. These are not seen:

- a test that only checks whether a file exists. The full-suite fallback above covers
  specific additions and removals. Existence checks on Python source and on other projects'
  out-of-scope data can still be missed.
- state that one test or a session-wide fixture sets up and another test uses;
- file metadata checks such as size. A test with another recorded input can still be
  missed. Aliased fixture decorators outside `conftest.py` and indirect setup helpers
  can look like ordinary project code.
- a module-level import whose name the importing file also assigns;
- a module that, when imported, changes what another module keeps, for the tests that only ask
  that other module;
- a file that a build step turns into something the tests use, when a test also reads the file
  itself;
- a file AnaxiGraph does not read at all: one that git ignores, a database file, a file over
  2 MB, or anything inside `dist`, `build` or `node_modules`.

### Recording after a quick edit

On a reused checkout, Python can run old compiled code after a same-size edit
within one second. A [verified recording missed three such edits](verification-plan.md#can-a-verified-recording-miss-an-edit).
Verification checks that the source and reports belong to the run. It cannot tell
whether the interpreter read an older copy. Disabling bytecode writes alone
leaves old copies readable.

`record-tests --start` now offers `fresh_python_env`. Merge those two entries into
the environment of the pytest process before it starts. The prefix is unique to
the recording and bytecode writes are disabled. The command leaves the current
shell and existing caches alone. For example, in Bash with `jq` replace the start
command above with these two lines.

```bash
started=$(anaxigraph record-tests --start --suite backend --scope backend/) || exit 1
prefix=$(jq -er '.fresh_python_env.PYTHONPYCACHEPREFIX' <<<"$started") || exit 1
```

Inside the subshell, just after `cd backend`, add this line.

```bash
export PYTHONPYCACHEPREFIX="$prefix" PYTHONDONTWRITEBYTECODE=1
```

On older versions, point `PYTHONPYCACHEPREFIX` at a new empty directory and set
`PYTHONDONTWRITEBYTECODE=1`. This can slow imports. Check child commands that
clear their environment or ignore Python settings. Use a clean checkout when
those processes might see old files. Apply the same precaution when comparing
predictions on a reused runner.

### Compare a prediction with a full pull-request test run

The nightly job saves the main branch's test record. Download it to
`.anaxigraph-v2/test-records/` in the pull-request checkout. Configure the artifact upload
to include hidden folders. Use the same AnaxiGraph revision in both jobs.

In the pull request's existing test step, start a recording and run the full suite once.
This example starts at the repository root. The pytest exit code stays the result of the step.

```bash
anaxigraph record-tests --start --suite backend --scope backend/
reports="$PWD/.anaxigraph-v2/recordings"
export ANAXIGRAPH_RECORDING="$reports/backend.json"
export ANAXIGRAPH_READS="$reports/pr-reads.json"
export PYTHONPATH="$(anaxigraph tests --recorder)${PYTHONPATH:+:$PYTHONPATH}"
(cd backend && python -m pytest tests -p anaxigraph_reads --junitxml="$reports/pr-junit.xml")
```

Run the comparison from the repository root in a separate step that also runs when pytest
finds a failure. The saved nightly record still supplies the prediction.

```bash
reports="$PWD/.anaxigraph-v2/recordings"
anaxigraph tests --ran "$reports/pr-junit.xml" --reads "$reports/pr-reads.json"
```

Read each suite's `shadow.evidence_status` alongside `shadow.missed`. A `source-bound`
comparison ties the test results to a completed run on the code being checked. `missed` names
test files with new failures outside the selection, including new failures in a previously
failing file. A legacy record without testcase identities subtracts no failures. JUnit alone
gives an unverified comparison and an unmatched testcase raises an error.

Check `incomplete_because` for the next action. `missing_recorded_test_files`
lists absent files still in the checkout. `incomplete_test_files` lists files
with skipped cases or a previously recorded case missing from the report.
Each list shows up to 20 files. A renamed or removed case in a retained file can
also trigger this check. Review the change and refresh the baseline after a
full run. A filtered comparison keeps any observed failures visible. Exclude
incomplete comparisons from the [pull request count](verification-plan.md#when-tests-may-be-skipped)
even when `missed` is empty.

## CI/CD and portable records

The CI/CD review reads pipeline declarations and proposes improvements. The earlier declared-input
planner (`ci-plan`, `anaxigraph/ci-policy.json`) was retired from the product in November 2026:
no project in its trials authored the policy it needs. Its code and tests live in
`experiments/declared_ci/` for the drift campaign that qualified it; use `tests_for_change`.
The [policy reference](change-request-ci-delivery.md#declare-accepted-tasks) explains task inputs,
ordering, consumed outputs, fallbacks, cache keys and release/scheduled checks.

CI reviews read bounded runner and selector scripts, their working directories and local Python
imports. A **current** review can still have **partial evidence**. For example, a workflow
may name a local action that is missing or a command whose arguments were redacted.
In the saved review, check `delivery_coverage.incomplete_declarations` for the affected
workflows and actions. Check `package_scripts_partial` for redacted or unreadable root
`package.json` scripts. A project without that file needs no special configuration.

For a command such as `uv run python -m invoice.check` the reader looks in the
declared working directory for `invoice/check.py`, package initializers and
`invoice/check/__main__.py`. It follows visible local imports, including
relative imports. It recognizes simple lines beginning with `python -m` or
`uv run python -m`, including Python 3 version suffixes, in steps, package scripts
and referenced `.sh` and `.bash` files. It does not interpret shell state,
changes of directory, installed packages or dynamic names. Check the CI
environment for names in `delivery_coverage.unresolved_modules`. A module
can be installed even if the checkout contains no matching file.

For a filtered review, `prepare` shows `delivery.scope_status` as `filtered`. Read
`delivery.coverage.partial_evidence` separately to see if any selected inputs were incomplete.
The dashboard, saved review list, workflow result and `prepare` share a `coverage_note`.
For example, if a step calls a missing local action, the note points to the start of that
step. Open the file at that line to check the action path. The full saved review includes
`delivery_coverage.first_incomplete_input` when a job or step can be located.

The reader examines at most eight referenced files. When it reaches that limit,
`first_omitted_script` names the next mapped file, `omitted_scripts` lists up
to eight of the remaining paths and `omitted_scripts_total` counts distinct
paths still waiting. Check the other paths too. The count excludes unresolved
paths and files the reader could only discover by opening an omitted file. Redacted
references do not supply file contents. The same file may still be referenced elsewhere
or appear by name in the component map. A project without a recognized workflow keeps
its project-level assessment and counts zero pipelines.

AnaxiGraph recalculates coverage when a saved or imported review matches the checkout.
A workflow run shows what was known at the time. Open the saved review to check whether
it still applies. An assessment alone never grants permission to skip a check.

To supply observed test-selection evidence, use the separate experimental collector from this checkout:

```bash
uv run python experiments/feature_drift/collect_evidence.py \
  --repo /path/to/repo --output /path/to/repo/anaxigraph/ci-evidence.json
```

The collector explicitly runs that repository's `.venv` tests and selector from `ci.json`; its test
environment needs pytest-cov. The AnaxiGraph service never runs project tests. The canonical report
refreshes atomically after success; other output paths must be new. Add `--measure-diff --changed path`
(repeat `--changed` for the complete diff) to time full and selected checks on the same source.

To make selector safety a required CI check, include the complete changed-path set:

```bash
uv run python experiments/feature_drift/collect_evidence.py \
  --repo /path/to/repo --output /path/to/repo/anaxigraph/ci-evidence.json \
  --changed src/payments.py --changed tests/test_payments.py --check
```

This experiment performs coverage collection once and fails its own check on gaps; timing
comparisons remain optional. The supplied-evidence audit, gate and declared planner now live in
`experiments/declared_ci/`. The feature-drift runner applies that gate to product validation
externally. Ordinary `prepare_change`, CI review and `validate_change` do not require the
experiment's `ci.json` or `ci-evidence.json` protocol. The old `--runtime-context` and
`--require-ci-evidence` validation options have been removed; use the experimental collector's
`--check` for that protocol. Product validation still attributes current, stale and failed
check receipts; recorded test selection and prospective shadow checks remain separate evidence.


Commit `anaxigraph/record.json` after full workflows or explicit export. A nightly cloud job can
pull a repo, run its selected reviews, export and commit the record. Another clone scans locally
and reuses analyses whose inputs still match. Mapping, exporting, and committing/pushing are
separate operations. Ignore `.anaxigraph-v2/`, which contains local indexes, progress and trial data.

## Learning from real use

The [audit follow-up](audit-followup-2026-10-27.md) records current fixes and earlier trial measurements.

Periodically ask coding agents what they actually consulted, which recommendations changed their
implementation, which were rejected, and what the tool failed to find. Ask for examples and source
references rather than general impressions. Check whether the next change was easier, whether
required checks stayed useful, and whether CI feedback got faster without missed regressions.

The local evidence ledger distinguishes supplied context, inspected entities, model usage and
reported outcomes. `anaxigraph evidence --repo /absolute/path/to/your/repo` reads it; add `--export` to save a local report.
Retention is bounded and reports dropped history. Missing provider prices stay unknown.
Use this alongside agent interviews and project outcomes; inspection alone does not show that an
agent acted on advice.

The AnaxiGraph maintainer dashboard's **Evals & Benchmarks** workspace browses this ledger, filters loaded
pages by experiment/arm/task, and downloads its JSON. It also opens reports generated by
`uv run python experiments/feature_drift/report.py --state PATH --json report.json`.
Comparison cards retain reported qualification, consumer recall and missed mutants alongside
CI selection; missing measurements remain unknown. Loading a file starts no model calls and
does not establish its authenticity.

The [scenario catalog](../experiments/feature_drift/tracks/README.md) preserves ChronoWeave
and AetherLoom's initial design, twenty follow-up requests and three inline fault probes each.
These are specifications awaiting complete acceptance checks, not measured campaigns.
Use `uv run python experiments/feature_drift/runner.py --list-tracks` to inspect readiness.
The [dashboard smoke](../experiments/dashboard_evals/README.md) and
[adversarial regressions](../experiments/google_transfer/test_hypotheses.py) run without paid models.

For a controlled comparison, use the [architectural outcome experiment](../experiments/architecture_quality/README.md).
Its discovery track starts from identical coupled code and natural feature requests, freezes
Patterns/Fresh Eyes advice, then gives fresh agents unannounced later changes. Independent checks
verify behavior, persisted-state compatibility and safe CI scope; blind patch review judges the
chosen boundaries and contracts. A separate guided track checks prescribed component isolation.
Ordinary coding and a generic architecture-review control are supported. Tokens, latency and
additional analysis work remain separate from quality.

For longer integration and CI/CD histories, use the
[integration drift benchmark](../experiments/drift/README.md). It carries earlier code and state
into later tasks, separates safety from work avoided, and includes faults that an unsafe selector
must catch. Future coding launches default to **GPT-6.1 Sol / high**. Product analysis profiles and
previously frozen experiment results retain their separately recorded settings.

`prepare_change` needs a structural scan, not a full model mapping. Its three owner candidates
combine source text, paths/symbols and current saved understanding, with matching evidence.
Historical associations show files that changed together before the task baseline; inspect them
for shared obligations or weak boundaries without assuming they must change or widen CI.
Workflow status retains compact failure diagnostics after older progress files rotate away.

## Connections

Use explicit repository paths for stdio MCP. A dashboard service also exposes HTTP MCP at `/mcp`.
Test an actual tool call after configuring client permissions; attaching the server does not prove
the client permits unattended calls.

Default `serve` stays on `127.0.0.1:8766` and needs no authentication setup. Local browser requests
must have a trusted Host and matching Origin. For remote use, prefer an SSH tunnel to that loopback
service, such as `ssh -L 18766:127.0.0.1:8766 user@server`; open `http://127.0.0.1:18766` locally.

For a shared service behind an HTTPS reverse proxy, explicitly trust its public URL and configure
a random token of at least 32 characters:

```bash
export ANAXIGRAPH_HTTP_TOKEN="$(uv run --no-project python -c 'import secrets; print(secrets.token_urlsafe(32))')"
uvx --from anaxigraph==1.3.0 anaxigraph serve --repo /path/to/repo --host 0.0.0.0 \
  --allow-origin https://anaxigraph.example.com
```

Replace the example hostname with the proxy's exact scheme, hostname and port; paths and wildcards
are not origin patterns. The proxy must preserve the public Host and HTTPS scheme. Repeat
`--allow-origin` for additional trusted server URLs. Store the token in the service's protected
environment, outside Git and URLs. Token authentication does not encrypt HTTP; use HTTPS or an
encrypted tunnel for remote traffic.

The browser prompts for HTTP Basic authentication: username **`anaxigraph`**, password **the token**.
API and HTTP MCP clients can instead send `Authorization: Bearer TOKEN` to the public URL, including
`https://anaxigraph.example.com/mcp`. Authentication and Host/Origin checks cover the dashboard,
REST API and MCP; binding to a LAN address without a token and allowed origin is refused.
