# How we will test the product mission

This is the experiment plan for the [roadmap](roadmap.md). The examples and thresholds below
are proposed trials. Each section names the evidence we already have and the tests to add.
AnaxiGraph reads source and proposes changes. The developer, coding agent or CI runs the
project and supplies results. Keep that boundary even in a generated pipeline.

## Does the design make routine delivery faster?

Evaluate [all four product goals](roadmap.md#how-we-choose-work) on the software the
agent helps build. Record time to deliver the initial feature separately. The following
comparison tests what work the design creates on the next changes.

1. **Find a recurring cost.** Sample common changes from the project's history, including
   unrelated work. Trace a repeated wait from the changed code through its dependencies,
   required tests, builds and deployments. Record what actually ran and why. For a new
   project, use representative tasks and label the expected frequency as an assumption.
2. **Compare designs.** For example, a library imports a private application module to
   read activity. Can the application supply the result through a small public contract
   instead? Record whether AnaxiGraph identifies the dependency, explains the cost and
   proposes a workable alternative. Compare both designs under the same pipeline first.
   Measure any subsequent workflow change separately.
3. **Try unseen changes on both designs.** Rename the application's private helper,
   replace a library implementation, change the shared contract and edit an unrelated
   component. Check which changes force a second repository to change, tests to run,
   packages to rebuild or releases to move together. Exercise supported old and new
   consumers and rollback. Break the shared contract deliberately and verify that the
   required checks catch it. Keep the full reference suite and all delivery safeguards.
4. **Report the recurring effect.** For each change type compare time to first useful
   failure, repairs, elapsed wait for required checks, runner minutes, rebuilds,
   coordinated deployments and time to verified delivery. Report typical and slow
   runs, sample counts and escaped defects. Weight by how often each change occurs
   and show the one-time refactoring cost separately. State when savings would repay it.

If the code is easier to change but CI still rebuilds everything, report that distinction
and identify the remaining cause. Smaller [test reach](roadmap.md#how-we-choose-work)
alone cannot establish shorter waits. Where delivery was never exercised, record it as
unmeasured. See also [rebuild and compatibility checks](#make-a-rebuild-safe-and-the-next-change-cheaper).

## Start with a faster pipeline that runs every check

**First deliverable.** Given a workflow and its run history, produce one proposed edit, the
reason it might shorten the wait, the checks it preserves, the conditions that would make the
edit unsafe and a way to reverse it. Prove the proposal works on a disposable copy. A reviewer
should be able to accept, reject or revise the diff before it touches a working pipeline.

Use [V2 CI](../.github/workflows/ci.yml) as the first case. In the
[ten recorded builds](evidence/agent-workflows-and-ci-2026-12-28.json) the median wait was
479 seconds. Python 3.12 finished last every time. Its sequential change simulation took
93.5 seconds at the median. We tried overlapping that check and
[measured the result](#what-happened-on-runners).

Start with the existing checks for reading a workflow, assessing recommendations and
handling a repository without CI. These provide a baseline for the experiment.

```bash
uv run pytest -q tests/test_ci_evidence.py tests/test_delivery_analysis.py
```

### How long are developers waiting now?

The [ten consecutive main pushes through `be43fd1`](evidence/main-wait.json)
completed on their first attempt. Each ran both Python jobs, retained the
unit records, built and exercised the wheel and retained the simulation
result. Python 3.11 finished last four times. The gap between the two jobs
has changed enough that improving Python 3.12 alone can leave the wait unchanged.

| Median | Original ten | Recent ten |
| --- | ---: | ---: |
| GitHub workflow creation to final update | 479 s | 266.5 s |
| Sum of elapsed time on both runners | 786 s | 431 s |

The measurements use the same definitions as the November sample. The code,
workflow and runner conditions changed. This comparison cannot isolate any
single cause. It measures CI through the package checks. Deployment time
and invoiced cost remain unknown.

The [next push](https://github.com/hcekne/anaxigraph-v2/actions/runs/52645083578)
shows what a median of successful builds misses. A test reported a broken
caller after 129 seconds. I submitted [one repair](https://github.com/hcekne/anaxigraph-v2/actions/runs/52646030264)
383 seconds after the original submission. Reaching the last successful
job took **616 seconds** from the first submission and consumed 855 runner
seconds across both pushes. The [four cases](#how-long-until-the-first-coding-brief)
took just over three seconds to reproduce locally once identified.

### Can pytest report a failure before the full map is ready?

In [14 successful pushes](evidence/recording-start.json) through `b78eb18`,
the median wait from GitHub workflow creation to final update was 239
seconds. On the last job to finish, the unit run including recording was
the last part of testing to finish 11 times. The simulation finished last
on the other three. Failed pushes are outside this comparison.

The unit run used to build the whole graph before starting pytest.
The [recording manifest](usage.md#tests-for-a-change) only needs the source
files and their fingerprints, repository root, revision and a fresh run ID.
We deferred the graph until the record is saved. Looking up the recorder
folder also skips loading the application.

We made the first assertion in [a 20-case suite](../tests/test_package_callers.py)
fail in a disposable copy of V2 at `c32729e`. Both versions captured the
same 596 inputs and named the same failing test. We measured from the
start of recording to the early pytest notice.

| Local Python | Ran first | Original | New | Earlier notice |
| --- | --- | ---: | ---: | ---: |
| 3.11 | Original | 13.54 s | 1.51 s | 12.04 s |
| 3.12 | New | 11.53 s | 2.08 s | 9.45 s |

After restoring the assertion we ran four pairs through the final save,
reversing order on each version. Pytest started **10.35 seconds sooner**
at the median. Saving the result took 8.32 seconds longer. The complete
recording finished **1.93 seconds sooner** at the median, ranging from
1.70 to 2.73 seconds sooner. Each figure uses paired differences. Every
saved record matched its counterpart except for the run ID and durations.

We also [edited a source file during report processing](../tests/test_test_selection.py).
Previously, the old report could replace the last good record before
AnaxiGraph refreshed the map. Now AnaxiGraph checks the source again
before saving and reports the change. The previous record stays intact.

**Keep the change for earlier feedback.** These local runs used fresh
databases and a small suite. Existing maps, the other runner and the
simulation can all affect the full wait. The [first hosted run](https://github.com/hcekne/anaxigraph-v2/actions/runs/52658128690)
took 256 seconds. Both jobs produced verifiable records for all 74 unit
test files. On the slower runner recording finished 202 seconds into
testing and the simulation finished at 207 seconds. Speeding up recording
alone would have left that five-second wait for the simulation.

### First experiment

The [timing reader and proposal experiment](../experiments/real_repository/README.md#can-an-independent-check-finish-sooner)
replay the original runs and generate the two patches below. The overlap estimate describes
the time available in those runs. Use the following procedure to test an actual change.

1. **Reconstruct the wait.** Extend the work in [real_repository](../experiments/real_repository/README.md).
   Start offline with the ten saved summaries. Reproduce both medians and the last job. Collect
   matching job and step times for a fresh comparison. Mark missing dependency, queue or
   required-check information as unknown. Keep workflow identity, revision and run attempt
   together. Never infer waiting time by adding jobs that ran together.
2. **Generate a candidate.** Use the [existing CI review](../src/anaxigraph/analysis/delivery.py)
   and the captured workflow. Separate the combined step's timings. Move the
   [26-episode check](../experiments/drift/README.md) into an independent required Python 3.12
   job with its own setup and evidence upload. Preserve episode order, both Python suites,
   test records, static checks, package builds and installed-wheel checks. Confirm the overall
   result still waits for every required job, including failures.
3. **Exercise the edit.** Apply it in a fresh checkout. Parse the result, run it, repeat the
   proposal and revert it. Expect one coherent change, no duplicate jobs on the second pass
   and the original files after reversal. Make the moved job fail and verify that the pipeline
   fails and retains diagnostic evidence. A missing report must never count as a pass.
4. **Measure on runners.** Try ten pairs of old and proposed schedules, alternating which goes
   first. Match the code under test, runner class, dependencies and cache conditions. Record
   the two workflow revisions separately. Include queueing and new setup. Publish the pairs,
   median difference, range, slowest run and total runner minutes for each schedule. Report
   retries, cancellations, failures and incomplete pairs separately.
5. **Decide.** A useful first target is a minute off the median paired wait with every required
   result preserved. A tie or insufficient evidence warrants no speed claim. If extra runner
   time buys the improvement, show the cost before adoption. Repeat on a second, different
   pipeline with its own baseline. Keep the original schedule available for rollback.

### What happened on runners?

**Keep the simulation in the existing Python 3.12 job.** Across
[ten pairs on 29 December](evidence/ci-trial.json), the schedule with an extra job
finished 15.5 seconds later at the median of the paired differences. It won four times
and lost six, ranging from 113 seconds slower to 213 seconds faster. That misses the target
of one minute saved. The runners spent 7,322 seconds on the new schedule and 6,715 on the
original over ten builds, an extra 10 minutes and 7 seconds.

| Schedule | Median wait | Slowest wait | Total runner minutes |
| --- | ---: | ---: | ---: |
| Simulation on Python 3.12 | 360 s | 499 s | 111.92 |
| Simulation in its own job | 382.5 s | 461 s | 122.03 |

The table summarizes each schedule separately. The decision uses the difference within each
pair. Both ran the same source from `c58e17e`, with separate timing steps and a required
report in both workflows. We alternated dispatch order and included queueing through the
last job. The runners used the same image and tool versions, with no explicit cache restore
in the logs. Machine speed still varied. All 20 first attempts passed, with no cancellations
or retries. Each supplied two verified test records, two tested package builds and an ordered
26-stage report. The [replay](../experiments/real_repository/README.md#compare-the-schedules)
retains the comparison procedure and run IDs.

In a separate [negative control](https://github.com/hcekne/anaxigraph-v2/actions/runs/52560522369),
we omitted the proposed checks in the last stage. Both Python jobs passed, the independent
job failed, the workflow failed and the uploaded report identified the omission. Any future
split must preserve that behavior and the branch's required checks.

### Running two suites on one runner

**Run the unit and experiment suites together after the static checks.** Each of the two
existing Python jobs keeps its own unit recording. The experiment process has a separate
pytest cache and receives no recording settings. Wait for both suites, report both results
and fail the job if either fails.

In the [first run](https://github.com/hcekne/anaxigraph-v2/actions/runs/52573554295)
each machine ran both schedules on the same checkout and installation. A
[second run](https://github.com/hcekne/anaxigraph-v2/actions/runs/52575782760)
reversed the order to check for a warm cache advantage. The clock started with the suites
and stopped when both had finished, including saving the unit record.

| Python | First schedule | One at a time | Together | Time saved |
| --- | --- | ---: | ---: | ---: |
| 3.11 | One at a time | 203.4 s | 145.8 s | 57.6 s |
| 3.11 | Together | 297.4 s | 237.0 s | 60.4 s |
| 3.12 | Together | 291.1 s | 229.1 s | 62.0 s |
| 3.12 | One at a time | 349.8 s | 251.4 s | 98.3 s |

All [four pairs](evidence/suite-overlap.json) finished sooner together. The median saving
was 61.2 seconds. Individual suites could take longer while sharing the machine. All 1,140
unit and 465 experiment test identities matched. Each pair agreed on the 73 recorded test
files, code executed, reads, imports and gaps. An interrupted local trial with an incomplete
record contributed no measurements.

The [clean workflow trial](https://github.com/hcekne/anaxigraph-v2/actions/runs/52576448874)
on newer code retained both verified records, both tested packages and all 26 simulation
stages. In a [failure trial](https://github.com/hcekne/anaxigraph-v2/actions/runs/52576444025)
we broke a unit test on 3.11 and an experiment on 3.12. Both jobs failed before packaging.
Only 3.12 retained a successful unit record. The final shell labels both output streams
because partial lines mixed in the trial logs. [Local tests](../experiments/real_repository/test_suite_overlap.py)
also exercise failures starting and saving the recording.

**Watch the full wait.** The clean dispatch took 365 seconds to the last job and used 628
runner seconds. The preceding serial push took 325 and used 610. These used different
machines and the dispatch included six new tests. We need comparable full runs to judge
the effect on merge time. Revert the scheduling change if recordings diverge, failures
escape or competition for the machine outweighs the gain. The serial workflow is at
`c1bc58b`. Keep the early static checks in either schedule. The
[first main push](https://github.com/hcekne/anaxigraph-v2/actions/runs/52578327340)
with the change took 393 seconds to the last job and used 686 runner seconds.

### Starting drift checks during the unit run

Python 3.12 finished last in [seven main pushes](evidence/drift-overlap.json) with
concurrent suites. The median wait was 365 seconds, with 545 runner seconds across both
jobs. The 26-stage simulation added a median 79 seconds after both suites finished.
The experiment suite typically finished well before the unit recording. Could the
simulation use that time on the same machine?

Two Python 3.12 runners each tried both schedules on one checkout and installation.
One started with the original schedule and the other with the proposed change. We
measured from the start of testing until both suites, the recording and the simulation
finished. The clock excludes setup, uploads, packaging and the other Python job.

The [initial comparison](https://github.com/hcekne/anaxigraph-v2/actions/runs/52591437491)
failed on both runners. We had asked for identical elapsed times at every stage.
The retained reports differed only in those 26 durations per pair. We set those results
aside. The [new comparison](https://github.com/hcekne/anaxigraph-v2/actions/runs/52593271856)
checks that each stage duration is positive and fits within the measured run, then
compares everything else in the drift report.

| First schedule on runner | Wait for both suites | Start after experiments | Time saved |
| --- | ---: | ---: | ---: |
| Wait for both | 356.94 s | 263.91 s | 93.03 s |
| Start after experiments | 283.03 s | 224.57 s | 58.46 s |

Both pairs on `17dc87d` agreed on all 1,163 unit and 564 experiment test identities,
nine fields in each verified unit record and all 26 stages. Sharing the machine added
15.7 seconds to the unit recording on the second runner. It still finished sooner
overall because most of the simulation ran at the same time.

In the [failure trial](https://github.com/hcekne/anaxigraph-v2/actions/runs/52593601440)
we omitted every required check in the final simulation stage. GitHub reported the failure
after 210 seconds. The unit record finished at 260 seconds. Both reports were retained
and packaging was skipped. [Local shell tests](../experiments/real_repository/test_suite_overlap.py)
also cover failing experiments and errors starting, running and saving the unit suite.

**Decision.** Start the sequential simulation on 3.12 once static checks and experiments
pass. Keep the unit recording isolated and wait for every started check. A unit failure
can now coincide with a running simulation. Keep both results for diagnosis. Track full
waits and runner cost on subsequent pushes. Revert to the schedule at `17dc87d` if
checks diverge, a failure escapes or the slower runner outweighs the gain.

On the [first main run](https://github.com/hcekne/anaxigraph-v2/actions/runs/52595379936)
drift finished 231 seconds into testing and the unit record at 290 seconds. This run
took 340 seconds and used 594 runner seconds. The [second](https://github.com/hcekne/anaxigraph-v2/actions/runs/52596649725)
took 274 and used 513. The [third](https://github.com/hcekne/anaxigraph-v2/actions/runs/52598692826)
took 282 and used 483. The [fourth](https://github.com/hcekne/anaxigraph-v2/actions/runs/52600386577)
took 346 and used 550. The [fifth](https://github.com/hcekne/anaxigraph-v2/actions/runs/52601717895)
took 223 and used 397. Python 3.11 finished last on the third and fourth pushes.
Across the five pushes the median wait was 282 seconds and median runner use was 513 seconds.
Machines and changes differed across these pushes.
Use the paired runs above for estimates of the effect on testing time.

Across the [first ten pushes ending at feafc3a](https://github.com/hcekne/anaxigraph-v2/actions/runs/52610676399)
the median wait was 306.5 seconds and median runner use was 519.5 seconds. Python 3.12
finished last eight times. The full wait ranged from 223 to 367 seconds. The next
trial should measure repeated work inside the longest steps on both versions.

### How much would a faster test shorten the build?

The [test cost experiment](../experiments/real_repository/README.md#which-faster-tests-would-shorten-a-build)
uses three kinds of time. First, how much time did a test take? Second, how soon could its
job finish if the test got faster? The job must still wait for other suites on the same
machine. Third, when would the last required job finish? Recalculate that after the change,
since the slowest job can switch.

We replayed [three pushes on each of two workflow versions](evidence/ci-test-cost.json).
On the more recent version, the median observed wait was 251 seconds from submission
through the last required job. The two runners worked for a combined median of 441 seconds.
The following reductions are **scenarios**, holding start times and all other work fixed.

| Change in recorded test time | Less test work | Less runner time | Less waiting |
| --- | ---: | ---: | ---: |
| Cut child recording by 10% | 3.5 s | 3.5 s | 2.0 s |
| Cut each unit test by 10% | 34.9 s | 34.9 s | 19.8 s |
| Cut each unit test by 50% | 174.4 s | 130.6 s | 58.0 s |

Each column gives the median of three differences. Child recording ranked first out of
73 files on both workflow versions. The recent GitHub replay matched the offline results
for every file. The [tests](../experiments/real_repository/test_ci_test_cost.py) include
a faster suite that still waits for another suite, tied jobs and an unaffected last job.
The reader rejects missing reports, mixed revisions and failed or retried runs.

**Decision.** Use the replay to choose small experiments and check expectations. A slow
file can be worth improving for local development even if CI gains only seconds. For
a larger reduction, investigate shared costs across many tests. The three pushes per
version have different code, load and queue times. They cannot establish actual savings.

### Can faster review tests catch more errors?

The [change review tests](../tests/test_change_observations.py) check that a
new problem remains visible among 60 old warnings and that a developer can
expand a preview of 50 new warnings to see all 55. The warning depends on
source length. We kept all 601 lines per file and replaced individual
assignments with a single table. We also check which files appear, their
reported sizes and whether the preview matches the start of the full list.

The [four local pairs](evidence/change-review-cost.json) ran all eight cases
on Python 3.11 and 3.12. Including startup, the new tests finished 3.13 to
3.92 seconds sooner, with a median saving of **3.51 seconds**. Time inside
the cases fell by a median 62%. Both versions detected a missing truncation
notice and a cut-off full list. Only the revised tests detected a repeated
warning replacing another, a wrong line count and a reversed preview.

**Keep the stronger tests.** In the eight pushes through `cc78ab5`, reducing
this file's recorded time by 60% on both jobs would have brought three
builds forward. The estimated median saving is 4.18 runner seconds and zero
seconds of developer wait. In the other five builds, the simulation finished
5 to 11 seconds after the unit recording on the last runner. Investigate
the time to start and run the simulation's checks.

The [first hosted run](https://github.com/hcekne/anaxigraph-v2/actions/runs/52661259989)
recorded 2.22 seconds on Python 3.11 and 1.10 on 3.12 for these eight
cases. The 3.11 job finished last. Both ran all 1,271 unit tests.

### Can mapping ask Git fewer questions?

Every request checks the current checkout. It used to launch Git four times for
each inventory, even for a plain directory. [Git can tag untracked files in the
original listing](https://git-scm.com/docs/git-ls-files). Once an included untracked
file establishes that the checkout has changes, a diff cannot change that answer.
With no listing and no revision, use the existing file walk and diagnostic. Each
request still checks for a newly created repository.

In [four local pairs](evidence/inventory-time.json) we ran the same 95 tests of
indexing, review applicability, screening and workflows. Each run made 1,391
inventories, 1,359 without a revision. Git calls in discovery fell from 5,679 to
2,927. The count includes 115 unchanged worktree lookups.

| Python | Ran first | Before | After | Time saved |
| --- | --- | ---: | ---: | ---: |
| 3.11 | Before | 75.7 s | 41.3 s | 34.4 s |
| 3.12 | After | 62.1 s | 41.9 s | 20.3 s |
| 3.11 | After | 73.9 s | 45.9 s | 28.1 s |
| 3.12 | Before | 69.4 s | 35.6 s | 33.8 s |

The median paired saving was **30.9 seconds**. To check the effect on one edit,
we prepared a billing change, inspected its owner, edited the return value, validated
and restored the source. Over 12 alternating pairs the median saving was 9.6 ms
in Git (9 wins) and 29.4 ms in a plain folder (11 wins). Both versions found the
same owners, test and changed file. Neither allowed completion without check reports.
A warm snapshot of V2's 565 files saved 18.5 ms at the median (9 of 12 wins).

**Keep the simpler Git query.** The two versions agreed on snapshots apart from creation
time, captured sources and diagnostics in 27 states, including a merge conflict and a
failed listing with a readable revision. The [regressions](../tests/test_indexing.py)
cover subdirectories, unusual names, changing Git status and failure handling.
Production grew by 10 lines to 15,167. The sample favors temporary folders. Measure
hosted builds separately and keep the full validation checks.

### Does a plain folder need a Git process?

Many development tools create a temporary directory for a small example.
It can take longer to ask Git about that directory than to read its files.
The [reader](../src/anaxigraph/indexing/discovery.py) now checks for
[repository markers](https://git-scm.com/docs/gitrepository-layout) in
the folder and its parents on every request. A `.git` entry, a possible
bare repository, [explicit Git environment](https://git-scm.com/docs/git)
or uncertain filesystem result still sends the request to Git. This keeps
Git responsible for the actual inventory and ignore rules.

We also found a file called `HEAD` could make a repository with no commits
report the literal word `HEAD` as its revision. We now ask
[Git to verify the revision](https://git-scm.com/docs/git-rev-parse).
The [tests](../tests/test_indexing.py) cover the first commit, ignored
files, inaccessible metadata and a separate Git directory. Both readers
agreed on the earlier 27 checkout states.

We repeated [98 existing tests](evidence/plain-folders.json) on the same
source, comparing the individual case names. For 1,403 inventories per run,
the reader launched Git 128 times instead of 2,957, counting worktree checks.

| Python | Ran first | Before | After | Time saved |
| --- | --- | ---: | ---: | ---: |
| 3.11 | Before | 55.757 s | 28.973 s | 26.784 s |
| 3.12 | After | 51.657 s | 58.505 s | −6.848 s |
| 3.11 | After | 52.673 s | 32.733 s | 19.940 s |
| 3.12 | Before | 66.941 s | 28.969 s | 37.972 s |

The median paired saving was **23.36 seconds**. Time inside Git fell on
all four pairs. Other work varied enough to erase the gain in one pair.

A first trial of 12 edit pairs suggested a slowdown in Git. In a repeat
with 40 pairs and balanced shuffled order, the plain-folder edit finished
sooner in every pair, saving a median 71 ms. The same edit in Git took
3 ms longer at the median, with 19 wins out of 40. A warm snapshot on V2
saved a median 5 ms with 22 wins. The change in median paired CPU time was
under 0.1 ms in both Git comparisons. Both versions found the same billing
owner, test and edit and withheld completion without check reports.

**Keep the shortcut for plain folders.** It added 20 production lines,
bringing the total to 15,230. We have no consistent speed improvement for
normal Git checkouts. Track the effect on the full pipeline separately.

### Can I start drafting during a refresh?

The change form looked ready while the map was loading. In Chromium at
390 and 1,280 pixels, focusing the task field and typing during startup
left the field empty. An existing draft survived a manual refresh. The
page was ignoring keystrokes during loading.

We kept the fields editable and disabled the actions that need the map.
At both widths the browser now accepted a task and path during startup.
We supplied one failed progress response, edited the draft, retried
against the local server and submitted the task. The prepared brief
included the edited text. A second edit during manual refresh survived.
Each browser sent one explicit preparation, one assessment and no
validation. The [loading tests](../tests/dashboard_loading.test.cjs)
also cover an empty map and reconnection. The draft lives in the page.
We measured no change in the time to build the map.

### How long until the first coding brief?

When a developer opens a checkout for the first time, AnaxiGraph reads
the source before it can suggest an owner or test. The [Python reader](../src/anaxigraph/indexing/python.py)
used to walk through every module again to find assignments to `__all__`
and through ordinary function bodies to find `global` or `nonlocal`.
The pass that finds definitions can already tell when those searches
are unnecessary. Keep checking decorators for cached results in every file.

We timed the [same prepare request](evidence/python-walks.json) at `be43fd1`
with a new CLI process and empty database each time. The measurements
include reading the checkout, computing and saving the map, and returning
the brief. We alternated the order on a shared machine.

| Python | Ran first | Before | After | Time saved |
| --- | --- | ---: | ---: | ---: |
| 3.12 | After | 15.766 s | 12.460 s | 3.306 s |
| 3.11 | Before | 16.953 s | 16.478 s | 0.475 s |
| 3.12 | Before | 14.481 s | 14.404 s | 0.077 s |
| 3.11 | After | 16.543 s | 15.035 s | 1.508 s |
| 3.12 | After | 15.719 s | 13.132 s | 2.587 s |
| 3.11 | Before | 18.289 s | 15.879 s | 2.410 s |

Each pair returned the same brief apart from the task ID and stored
identical facts for all 366 source files, including 24,801 nodes and
58,953 links. In a separate count, visits through Python's `ast.walk`
fell from 1,084,480 to 45,760. Other passes still read the syntax tree.

Both readers also agreed on the graphs, diagnostics and saved parts in
the three [other packages](#what-can-we-catch-before-pushing) and through
11 successive states of a supplier and its consumer on each Python version.
The [regression tests](../tests/test_python_dependency_facts.py) include
Unicode names, nested writes and cached functions.

The [first push failed CI](https://github.com/hcekne/anaxigraph-v2/actions/runs/52645083578).
I missed callers outside the indexer. Both history tools compute a fingerprint
directly from the syntax tree, without first collecting definitions. The
experiment suite caught four failures on each Python version. The failed-job
reader supplied three pytest names that reproduced all four cases locally in
3.37 seconds. They passed in 3.06 seconds after restoring the single-argument
form, which always checks for shared state. The tests now compare both paths.

**Keep the optimization with the compatible call.** It saved 1.96 seconds
at the median per pair on the first request. The timing covers the indexer
path. The repair changed the default for other callers. Together these edits
added 23 production lines, bringing the total to 15,210. The original brief
did not name either failing test file in its first three suggestions. Inspecting
the changed function did show both history tools.

### Can the Python reader spend less time on each file?

The reader looks up how to handle each piece of Python syntax twice,
once to find definitions and once to find references. It now remembers the
handler for each kind of syntax during that pass over one file. It skips
literals and operators with no names to resolve. For files without functions,
removing function bodies leaves the same tree, so we reuse its fingerprint.

In [six paired runs](evidence/python-visits.json) on V2 at `ba48ff4`, a
fresh brief arrived **0.93 seconds earlier** at the median. All six improved
by 0.78 to 1.14 seconds. Within each Python version, all 370 stored parts
and the brief apart from its task ID matched. Both readers agreed on
25,182 nodes and 60,140 links. They also agreed on Click, Flask and HTTPX
and over 11 successive states of a supplier and its consumer. Across the
four projects we avoided 56 conversions of whole Python modules to text.

Two [change review tests](../tests/test_change_observations.py) create
115 files with 601 assignments each. They finished a median 1.50 seconds
sooner over four pairs. One pair took 1.79 seconds longer. **Keep the
change for the consistently faster briefs.** It adds 24 production lines,
bringing the total to 15,322. The local test timings alone cannot predict
how much sooner a hosted build will finish.

### Can we read the files with less repeated work?

A local profile of `tests/test_test_selection.py` counted 8,608 reads across
166 captures. The reader checked every folder leading to the file, then resolved
the full path again. It now reuses the file identity gathered for the cache,
checks the open file and its parent folders before reading and verifies the
identity again before caching. The size limit still applies.

We [compared discovery](evidence/capture-cost.json) on the same 619 files at
`75913bc`, alternating the order over 12 pairs per interpreter. All fingerprints,
374 decoded sources, diagnostics and snapshot IDs agreed within each interpreter.
Elapsed time includes Git and excludes parsing and database writes. The last
two columns give the median difference **within pairs**.

| First capture with an empty cache | Previous median | Revised median | Elapsed time saved | Python CPU time saved |
| --- | ---: | ---: | ---: | ---: |
| Python 3.11 | 378 ms | 307 ms | 88 ms | 86 ms |
| Python 3.12 | 404 ms | 281 ms | 102 ms | 96 ms |

Twenty-four more pairs per version reused all 619 files. The median change
in elapsed time ranged from 1 ms faster to 4 ms slower. Calls without caching
also gave mixed results. Keep the improvement for first captures.

We rejected an earlier version that opened files relative to directory
descriptors. The [reads recorder](../tests/test_boundaries.py) saw `settings.py`
when the code read `app/settings.py`. Keep the full path in Python's open
event. The [tests](../tests/test_indexing.py) also replace a file during
capture and check that the cache stays empty.

All 89 selection tests passed in eight more local runs, alternating the order
on each interpreter. The revised reader finished sooner in all four pairs.
It saved a median 1.17 seconds including pytest startup and 1.10 seconds of
CPU time including child processes. We have no paired CI result. Production
fell by two lines to 15,475.

### Can I reopen the map with another Python version?

**Rebuild it on the first read after switching.** We saved a small project
under Python 3.11, opened it under 3.12 and repeated the trial in reverse.
Only 3.12 could read its generic function. Previously the saved map kept
the wrong answer on [all six switches](evidence/parser-switch.json), even
after editing the caller or adding documentation. A separate trial exposed
a crash on the 3.12 declaration `type Price = int`. The reader expected
the name of the alias to be a string.

The reader now includes public type aliases in its interface comparisons.
It also checks parser compatibility before reusing a map or a saved file.
All six switches with the generic function and six more with an alias
matched a fresh read. Unsupported syntax still leaves a visible parse error.
Reopening with the same interpreter parsed no files.

On V2 at `ef67fab`, the 3.11 map reopened under 3.12 disagreed with 77 of
the 89 module fingerprints from the matching 3.12 unit record. It overstated
the cost of a function edit in 38 files. For example, editing the provider
implementation appeared to need 94% of test time. A fresh map gave 49.3%.
The rebuilt map matched all 89 fingerprints and all estimates. On one local
run, rebuilding 371 modules after switching took 11.45 seconds. Reopening
took 1.62 seconds. Use the same Python version for the map and the recording
when comparing costs. This trial kept all CI checks.

### Can the map move with the project?

Profiling the 89 test-selection cases exposed 5,346 calls to the Python
parser. Many tests copy a project into a fresh folder. Its local database
still names the old path. The first call at the new path used to parse
every module again.

We [moved V2 at `f9c5885`](evidence/copy-map.json) after mapping it with
the previous version. Each pair started from the same copy at the same
new path. The second task renamed a function and deleted a test file.
These times include command startup and `prepare`. They exclude the first
scan and the folder copy.

| Python | Contents | Previous seconds | Reuse seconds | Matching saved file identities |
| --- | --- | ---: | ---: | ---: |
| 3.11 | Unchanged | 10.84 | 4.24 | 374 |
| 3.11 | Edited | 10.48 | 3.47 | 373 |
| 3.12 | Unchanged | 8.98 | 3.08 | 374 |
| 3.12 | Edited | 8.91 | 3.01 | 373 |

**Keep the change.** The median saving per pair was 6.25 seconds.
Each pair gave the same brief apart from the task ID. The old and new
paths together occupied about 7.64 MB after the move, up from 3.85 MB for
one path in either version. Reuse needs a local database with a single
previous checkout. A separate shared database stays outside this shortcut.
The [usage guide](usage.md#moving-a-project) describes what carries over.

We also removed one saved entry from a three-file example and then deleted
the corresponding source file. Three links to deleted code survived.
Validation accepted a supplied passing check. We now check the stored
file list before reuse. Incomplete facts from another folder trigger
a fresh read. An incomplete current map or retained baseline stops
validation. The [regressions](../tests/test_incremental_map.py) cover
missing entries, damaged compressed data and comparison after reopening.
We also reopened a real V2 schema 7 database from `a89ea3a`. Its single
converted graph retained all four nodes, five edges, a pinned baseline
and an annotation.

### How much could a faster test-selection file save in CI?

On the local machine, we ran all 89 cases in four pairs, reversing
the order on each Python version. All eight runs passed. Reuse
saved a median 3.91 seconds of waiting and 2.07 seconds of CPU time
including child processes. Individual pairs ranged from 1.50 seconds
slower to 8.30 seconds faster.

In [12 successful pushes](evidence/copy-map.json) before the change, the
unit suite determined the wait six times. The simulation finished last on
the other six. The [test cost replay](../experiments/real_repository/ci_test_cost.py)
estimated that shortening `tests/test_test_selection.py` by 10% on both
jobs would cut the median wait by 0.7 seconds. Shortening the entire unit
suite by 10% would save 1.5 seconds of waiting and 14.39 runner seconds.
Both scenarios hold the simulation and other jobs fixed.

### Which checks stand between us and a shorter wait?

We [worked back from four targets](evidence/ci-wait-target.json) on the
same 12 successful pushes. We kept job starts, setup and work after testing
fixed. For each job finishing after the new deadline, we checked which
suite results would arrive too late. A second job can become the limit
even if the slowest job gets faster.

| Seconds earlier | Unit alone | Simulation alone | Both results needed sooner |
| ---: | ---: | ---: | ---: |
| 5 | 5 | 5 | 2 |
| 10 | 5 | 4 | 3 |
| 20 | 3 | 0 | 9 |
| 30 | 0 | 0 | 12 |

For [one 248-second build](https://github.com/hcekne/anaxigraph-v2/actions/runs/52685933300),
the [command](../experiments/real_repository/README.md#which-checks-have-to-finish-earlier)
gave the same answer using GitHub and the saved reports. On Python 3.12
the unit result came 14 seconds before the simulation. To finish in 218
seconds the simulation had to finish 30 seconds earlier and the unit result
16 seconds earlier. The other runner already met the deadline.

In all 48 replays the proposed finish times met the goal. We delayed each
required result individually by one second. All 83 such replays missed the
goal. This checks the arithmetic. No workflow changed.

The [next push](https://github.com/hcekne/anaxigraph-v2/actions/runs/52689018800)
took 170 seconds. Only Python 3.11 unit tests needed to finish earlier to
reach 160 seconds. Reaching 140 seconds would also need the Python 3.12
simulation 11 seconds earlier and its unit tests three seconds earlier.
For the larger target, look for work shared by both suites or test a
change to each. Measure the actual wait and runner time with all checks retained.

### Could a delivery check approve the wrong files?

Yes. We gave the [simulation](../experiments/drift/README.md) a test
receipt for an edited provider. Verification read the previous version
when deciding what to deploy. We switched to the edited version before
it checked the receipt. The old verifier accepted an empty deployment.

Now the list of changed components, their imports and the receipt come
from the same bytes. Verification reads the project again before accepting
the result. We also changed a provider for the duration of the selected
checks and restored it afterwards. Previously this passed on both the
working copy and the copy with a planted fault. The evaluator now compares
the full and selected source identities for each copy. These checks can
still miss an edit made and undone between observations.

In [four local pairs](evidence/delivery-reads.json) on Python 3.11 and
3.12, all 338 component results across 26 stages matched with the same
runtime labels. Preparing and verifying those results needed 104 project
reads instead of 156 and 4,896 import analyses instead of 9,264.
This part alone took a median 7.20 seconds less. We deliberately supplied
no recovery result here and checked that rollout stages rejected it.

We separately timed the first three stages through the command line,
including the control runs and isolated workers. The reading change saved
a median 3.81 seconds. All 498 check results per run matched, including
failures. This trial preceded the extra comparison of the two source
identities. The times overlap with the work measured above.

The two local test files went from 35 to 41 cases. They took 0.21 to
3.56 seconds longer across four pairs, a median increase of 1.67 seconds.
Keep the extra cases for the false passes they catch. We have no evidence
yet of a shorter end-to-end CI wait. Use the new review inputs in
`delivery-reads.json` for later builds. The previous recording fails that
comparison because the delivery code changed.

### Can a caller point to an earlier failure?

The [first-check experiment](../experiments/real_repository/README.md#which-tests-use-the-function-i-plan-to-change)
can now take the IDs of Python functions someone plans to edit. We repeated
the [original request](evidence/caller-checks.json) on `be43fd1`, before the edit.
We supplied the IDs of two functions we knew would change. This is an advantage
over working from the task alone. The map showed three other files calling them.

The old tests changed Python's import path at runtime. Matching filenames
suggested two tests, with no resolved test links. We repeated the trial after
switching four tests to relative imports. This time the map showed links to
both test files. The remaining caller, `replay_tests.py`, had neither a
matching test filename nor a linked test.

| How we chose files | Before | Broken revision | Repaired |
| --- | --- | --- | --- |
| First three in the original brief | — | 36 passed in 29.60 s | — |
| Two matching caller filenames | 7 passed in 4.59 s | 4 failed in 4.39 s | 7 passed in 4.54 s |
| Two linked files after the import edit | 7 passed in 2.81 s | 4 failed in 3.14 s | 7 passed in 2.89 s |

These are individual local runs. Producing the suggestions from an empty
database took another 12.24 and 12.54 seconds respectively. We discarded
a run that imported a different checkout and one missing a required CLI.
We then installed each checkout separately and verified the Python source
path before running pytest. Do not infer a speed effect from the import edit.

We also ran all three commands against a recorded package with two merged
changes. **All three broke**, including the caller without a test. All three
wrote reports before the edit and after the repair. Keep the caller list
in experiments, add a check for the uncovered command and try the advice
on fresh changes. One replay cannot show how often it would prevent a
repair push. Keep all CI and consumer checks.

### Can we catch the broken replay command directly?

We recorded a real three-file pytest suite and built three local merge
commits ending at the same source. The [command test](../experiments/real_repository/test_replay_tests.py)
runs the script and reads back its JSON. A change inside one function
picked one test file. Changing a shared setting picked two. Changing a
setting and a test together picked all three. Reintroducing the original
required argument in a disposable copy broke this test in 2.24 seconds.
Restoring the compatible call made it pass in 2.38 seconds.

The replay now shares its history reader, import comparison and selection
with the reach report. On the earlier two-merge example, invoking the
script directly and as a Python module both produced the same text and JSON
as before, byte for byte. Three additional cases failed on the old code.

| Input | Previous result | Required result |
| --- | --- | --- |
| No matching merges | Crashed while calculating a median | Write an empty list and report zero changes |
| No durations or verified reads | Division by zero | Mark time unknown and show the reason for keeping every test |
| Both historical versions fail to parse | Treated as unchanged at import | Keep the wider check |

An additional test covers the whole checkout as the scope and rejects a
source change after recording. These fixtures check the [replay tool](../experiments/real_repository/README.md#what-happens-when-there-is-no-history-to-measure).
They do not count as pull requests in the evaluation of narrower test selection.

### Would an earlier type check have caught the broken call?

The [failed push](https://github.com/hcekne/anaxigraph-v2/actions/runs/52645083578)
passed its type check. Our [configuration](../pyproject.toml) named the package and
the quality script. The tools that called the changed function lived outside
both paths. We repeated the check on clean copies of the broken revision
and its repair using the locked mypy 1.20.2.

Adding the three history commands to the [files setting](https://mypy.readthedocs.io/en/stable/config_file.html#confval-files)
exposed two calls missing the new argument. Both diagnostics disappeared
on the repair. Seven unrelated diagnostics remained on both old revisions.
The current commands now use explicit types for the before and after source
pair, check syntax node kinds before reading their fields and share the same
module when imported. We kept the original type rules and added no ignores.

We then [tested one mistake per tool](evidence/history-types.json) on Python
3.11 and 3.12. The original configuration passed all six broken examples.
The expanded check caught all six, identifying the correct call in each
case. Each repair passed. Script and module invocation produced identical
standard output and JSON on each Python version.

| Six local pairs on the same candidate | Median extra time | Range |
| --- | ---: | ---: |
| Fresh cache | 0.53 s | −0.51 to +1.55 s |
| Repeat with the same cache | −0.009 s | −0.060 to +0.095 s |

**Keep the wider check.** The normal `uv run mypy` now checks 72 files
instead of 69. A local run with a fresh cache took about 18 seconds.
The original CI failure appeared after 129 seconds. These measurements
do not predict an exact saving on GitHub. Keep exercising the commands
as well. The type checker cannot tell whether a report is correct.

### Can we find a gap in a fast check?

We gave the [caller experiment](../experiments/real_repository/README.md#does-mypy-check-these-callers)
the [same source edit](#can-we-find-the-caller-without-naming-the-function).
It found four Python files calling the changed functions outside the two
configured paths. It suggested adding the three history commands first,
leaving one test file for review. The proposed arguments repeat both
original paths because [mypy uses command-line paths in place of the configured list](https://mypy.readthedocs.io/en/stable/config_file.html#confval-files).

We [ran the commands locally](evidence/caller-types.json) with a fresh cache
per version. The expanded command reused that version's cache. These single
runs measure the cost of doing the extra check after the usual one.

| Source | Original check | Additional check | Errors unique to this version |
| --- | ---: | ---: | ---: |
| Original | Passed in 17.89 s | 7 errors in 1.04 s | 0 |
| Broken | Passed in 16.80 s | 9 errors in 1.17 s | 2 |
| Repaired | Passed in 16.73 s | 7 errors in 1.12 s | 0 |

Preparing the suggestion itself took 11.83 seconds on the broken tree.
Only `reach_report.py` and `replay_tests.py` gained errors. Both named the
missing argument. Counting any failure as a catch would have given credit
for seven unrelated errors. On clean V2 at `c9c4c7f` the two original
functions had just one caller outside the wider check, a test. Checking
the usual 72 files or adding that test both passed.

For the [three package examples](#what-if-callers-use-the-public-package-name),
22 of 34 Click callers and nine of ten Flask callers fell outside the
listed paths. Of these, 13 and five respectively had test paths. All six
proposed additions came from example applications. HTTPX supplied no
literal file list. We did not execute the external projects. An import
can already bring a caller into the check and a workflow can use different
arguments.

**Keep this as an optional comparison.** Establish what the existing
pipeline actually runs before proposing an edit. We also tried
[identifying the incompatible calls directly](#can-we-spot-the-broken-call-before-running-a-check).

### What if callers use the public package name?

The first-check experiment found no callers for `httpx.get`, although three
test files call it. The old map followed a function imported by name but
could stop at the package for `import httpx` followed by `httpx.get(url)`.
The Python reader now follows the name from the package to its definition.
The caller still depends on the package that exposed it.

We repeated [three requests](evidence/package-callers.json) on the same
checkouts as the [workflow trial](#what-can-we-catch-before-pushing).
Each request supplied one known function ID. Only the final column counts
new call links across the whole project, including calls to classes.

| Example | Files calling it before → after | Candidate test files before → after | New calls resolved in project |
| --- | ---: | ---: | ---: |
| Click `echo` | 6 → 34 | 8 → 18 | 1,084 |
| Flask `render_template` | 7 → 10 | 0 → 3 | 291 |
| HTTPX `get` | 0 → 3 | 0 → 3 | 879 |

An independent syntax check matched the call location, spelling and
definition for all 2,254 new links. No external project code ran. This
does not measure runtime dispatch or whether the suggested tests would
catch a mistake. The first attempt treated type overloads as competing
definitions. After accounting for those signatures, 11 existing Click
links became uncertain. All point to platform-dependent definitions.
The V2 comparison found eight more resolved calls and two possible calls.

The [regression tests](../tests/test_package_callers.py) cover aliases,
wildcard imports, conflicts, changes in import order, cycles and reuse of
saved facts. A CLI check opened a database made by the previous reader,
found the previously missing test and tracked removal and restoration of
the export. The per-file cache state grew by 3.1% on V2. The change
added 64 production lines, bringing the total to 15,294.

**Keep the map correction.** Treat uncertain results as a reason to inspect
the caller. Keep the ranking experiment separate and retain all required
checks. The [paired replay](#did-the-extra-links-help-choose-a-test) measures
how often these links help a developer choose a test.

### Can we find the caller without naming the function?

In the [first replay](#can-a-caller-point-to-an-earlier-failure) we already
knew which two functions to ask about. This time we gave the experiment
the original task and two directories. In one copy of `be43fd1` we replaced
only `src/anaxigraph/indexing/python.py` with the version from the failed
push. We used the same procedure for the repair. All tests stayed unchanged.

The [comparison](../experiments/real_repository/README.md#which-tests-use-the-function-i-plan-to-change)
found five changed functions and flagged other edits in the module for
review. Two functions had no resolved caller in another file. Four files
called the remaining three functions. Only one caller was itself a test.
Two other callers had nearby tests with matching names. The last caller,
`replay_tests.py`, still needed separate attention.

| Version of the one file | Time to suggest files | Separate run of the same three test files |
| --- | ---: | --- |
| Original | Used the suggested list | 27 passed in 11.35 s |
| Broken | 11.55 s | 23 passed and 4 failed in 13.06 s |
| Repaired | 11.90 s | 27 passed in 11.58 s |

All four failures matched the earlier CI failure. The direct test passed
on the broken version. The filename hints found the failures. Checking all
three files cost more than checking the two handpicked files. The
[local runs](evidence/edited-callers.json) include a fresh database for each
recommendation and exclude setup, review and repair time. This is one known
fault. Try the same approach on unseen edits and compare the time to a
useful failure with a fast type check. Keep required CI and consumer checks.

### Can we spot the broken call before running a check?

The [argument comparison](../experiments/real_repository/README.md#which-calls-need-different-arguments)
identified both calls missing `check_shared` in **11.34 seconds** on the
[source-only replay](#can-we-find-the-caller-without-naming-the-function).
It pointed to line 218 in `reach_report.py` and line 104 in `replay_tests.py`.
The repair cleared both warnings in 10.74 seconds. Each time includes
one fresh local CLI process and map. Neither run invoked the project.

The experiment uses [Python's argument binding rules](https://docs.python.org/3.11/library/inspect.html#inspect.Signature.bind)
with placeholders for actual values. On six local example functions,
all 768 combinations of positional count and keyword names agreed with
real calls on each of Python 3.11 and 3.12. A positional-only name can
also occur in extra keyword arguments. The comparison handles that case
explicitly.

We then [changed one function per project](evidence/call-arguments.json)
in disposable copies. We added a new required keyword-only argument,
then tried the same edit with a default. Each location counts once per
function, caller file and line.

| Function | Resolved locations | Flagged when required | Flagged with default | Ambiguous lines |
| --- | ---: | ---: | ---: | ---: |
| Click `echo` | 279 | 250 | 0 | 29 |
| Flask `render_template` | 41 | 41 | 0 | 0 |
| HTTPX `get` | 6 | 5 | 0 | 1 |

How often would this apply? In the [180 historical edits](#does-a-direct-link-pick-a-better-test),
76 changed a recognized top-level function. Nine changed the accepted
arguments of at least one comparable function. Only **six** provided
resolved calls we could compare. We found no mismatch among 269 locations,
209 from one Click edit. Another 46 had multiple call forms on one line,
four used unpacking and four already failed against the earlier declaration.
We did not run the external projects or establish which edits contained bugs.

**Keep the check optional for interface changes.** The known failure and
controlled edits show what it can detect. The historical sample gives
little evidence about how often it will save a repair. Keep the same
suggested tests, type checks and required CI.

### Can the simulation run faster and still catch bad checks?

The simulation deliberately breaks working code, then asks whether the selected
checks caught the fault. At `275d83f` the evaluator awarded full credit in five
cases with faulty evidence. A lost result could count as detecting the bug.
One failing check could hide a second check that had incorrectly passed.

In the [local trials](evidence/drift-workers.json) the revised evaluator rejected
all five cases. They covered missing output, a contradictory exit code, a false
pass and two unexpected writes. One write happened during a check against the
broken file. Restoring that file used to erase the evidence of the write. The
other occurred during an independent adapter test. Clean work still passed.
Restoring a file with Windows line endings now preserved its original bytes.

The generated application uses the Python standard library. We stopped loading
installed packages during worker startup and removed unused imports from the
independent probe. Both versions still launched a new interpreter for every
declared command. We timed the complete evaluation of two individual stages
with 12 and 25 selected checks. Each pair used one Python version on one machine.
We reversed the order for the second pair for each stage and version.

| Python | Selected checks | Processes per evaluation | Seconds saved in each pair |
| --- | ---: | ---: | ---: |
| 3.11 | 12 | 36 | 2.027, 0.643 |
| 3.11 | 25 | 62 | 0.814, 1.342 |
| 3.12 | 12 | 36 | 0.368, 1.737 |
| 3.12 | 25 | 62 | 0.500, 1.074 |

**Decision.** Keep separate workers with the stricter evidence checks. All eight
pairs agreed on behavior, saved state and source digests. The median local saving
was 0.944 seconds per evaluation. These samples exclude the other 24 stages,
delivery checks, queue time and competition with the unit suite. Only a full
workflow comparison can establish a change in the wait for CI.

### What does each simulation check need at startup?

Every command starts a fresh interpreter. The code for checking one
provider was loading tools for launching other processes, setting up
temporary directories, reading command-line options, computing digests
and generating names. Moving those imports to the functions that use
them kept all five modules out of the provider check on both interpreters.
The [regression test](../tests/test_drift_adversarial.py) checks what the
provider sees when the declared command actually runs.

In [eight more pairs](evidence/drift-imports.json), each stage still
started 36 or 62 processes. All eight comparisons matched the original
results for both working and deliberately broken code. They also matched
the saved state and source identities from the earlier trial. The median
saving was **0.88 seconds** per evaluation, ranging from 0.22 to 1.47
seconds. **Keep the change.** Two stages cannot represent the full set
of 26. Measure the simulation separately from the preceding experiment
suite and from the time to the last required result.

The [first hosted run](https://github.com/hcekne/anaxigraph-v2/actions/runs/52661984462)
passed all 26 stages. On Python 3.12, experiments finished at 106 seconds,
the simulation at 160 and unit recording at 182. The simulation took 54
seconds. The earlier eight builds had different runner loads and code.

### Can a broken provider pass the rollback check?

Yes. We changed a provider to ignore its input and left the previous compiled
Python file in place. The new file had the same size and modification time.
The simulation ran the old code, approved the broken source and credited eight
checks saved out of 17. A separate recovery run approved that tree too.
Preventing Python from writing cache files still let it read existing ones.

In the [local replay](evidence/drift-current-source.json) we also tried a provider
cache configured to ignore source changes, a broken caller and a provider with
only compiled code remaining. On Python 3.11 and 3.12 the original simulation
approved all eight faulty examples. The [revised workers](../experiments/drift/oracle.py)
look outside the candidate cache when importing code. A required check rejects
standalone compiled modules, which Python can still load without source.
All eight failed both qualification and the separate recovery check. The two
working controls passed. Every original cache file kept its contents.

The [regressions](../tests/test_drift_adversarial.py) cover a rapid edit and
missing source. In eight more pairs with fresh candidate folders, stages 0
and 1 agreed on working behavior, detections of the planted faults, retained
state and source identities. Each required gate performed one extra check.
Seven pairs took longer, with a median increase of 0.45 seconds across all
eight, ranging from a 0.56 second saving to 1.62 seconds extra. Keep the
correction. These are individual local evaluations on a busy machine.
Measure the overall wait separately. No hosted deployment or rollback ran.

### How quickly do developers see mistakes?

The [100-push review and trials](evidence/early-feedback-2026-12-29.json) found 89 first
passes and 11 first failures. All 11 appeared in the same step, which ran several commands.
Reading the logs and replaying Ruff and the source budget check on each revision explained
six of them. One was formatting. Five consecutive pushes shared the same size and complexity
violations. Those six failing steps ended after a median 180 seconds. The three local commands
took a median 1.56 seconds across all 100 revisions and flagged none of the 89 first passes.
They missed the other five failures, which involved tests or coverage.

We planted the same whitespace error on `931cf7a` with each workflow. The
[old order](https://github.com/hcekne/anaxigraph-v2/actions/runs/52568255223) first
showed failure after 294 seconds. The [new order](https://github.com/hcekne/anaxigraph-v2/actions/runs/52566877103)
showed it after 26 seconds. These were single runs. Their last jobs finished after 312
and 253 seconds respectively. The 268-second difference applies to the first failed
step in this example. We have no estimate yet of the typical change in delivery time.

**Decision.** Run the existing static checks immediately after installation. Keep both Python
jobs running the tests after a static failure. In the first trial one job cancelled its sibling
before the second record could upload. With matrix cancellation disabled, both jobs retained
their test evidence and the workflow still failed. A clean control retained both records,
both builds and all 26 simulation results. Require every expected upload to exist.

Someone watching the workflow can now inspect a failed step while tests continue. Finishing
both jobs can consume extra runner time after a failure. Track errors from the tests separately
because moving static checks earlier can delay those results. Measure the first useful
failure, all required results, edits to repair and delivery independently. The
[feedback reader](../experiments/real_repository/README.md#how-early-could-a-developer-see-a-failure)
keeps retries visible. It cannot infer repairs or delivery from a rerun.

### How long until the build passed again?

We followed each failure in [the earlier 100 pushes](evidence/early-feedback-2026-12-29.json)
through the next successful build. Eleven failed attempts formed seven groups.
Both Python jobs had to pass. The [recovery report](../experiments/real_repository/README.md#how-long-until-the-build-passed-again)
checks each revision and uses the recorded finish of the first failed step.
The [edit reviews](evidence/ci-recovery.json) compare the job logs with the
intervening diffs. They identify an attempted fix separately from a passing result.

| First failure | Failed attempts | Repair pushes | Other pushes | Reruns | In CI | Between runs | Submission to pass |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Scenario fixture | 1 | 1 | 0 | 0 | 390 s | 128 s | 518 s |
| Formatting | 1 | 1 | 0 | 0 | 423 s | 271 s | 694 s |
| Refresh test | 1 | 1 | 0 | 0 | 401 s | 223 s | 624 s |
| Source limits | 5 | 1 | 4 | 0 | 1,171 s | 236,914 s | 238,085 s |
| Process memory test | 1 | 0 | 0 | 1 | 423 s | 102 s | 525 s |
| Coverage database | 1 | 1 | 0 | 0 | 503 s | 310 s | 813 s |
| Component dependency | 1 | 1 | 0 | 0 | 452 s | 63 s | 515 s |

The medians were **131 seconds to the first failed step**, **521 seconds
from that step to a pass** and **624 seconds from submission to a pass**.
Each median uses the seven groups separately. The 18 attempts consumed
6,528 runner seconds. CI wait includes queueing and counts overlapping
intervals once. Gaps may include unrelated work or time away.

All five source limit failures reported the same three violations. Four pushes
changed other behavior. The [repair](https://github.com/hcekne/anaxigraph-v2/commit/21035f9e41f250454333c1d21c40078d72b2e742)
simplified the worker and increased the approved total line allowance, keeping
file and function limits fixed. The coverage repair changed the workflow itself.
The memory check passed on the same revision without an edit.

**Decision.** Keep the failure, the reviewed repair and the next passing build
separate. When a check fails repeatedly, show the failing condition and which
edits addressed it. Validate that advice against a repeated failure and a new
failure in the same step. A green build still needs independent delivery evidence.

### How many mistakes can one push reveal?

At `463e936` the first static error stopped eight later commands. We gave
each command a named step under the same two Python jobs. A
[shared condition](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations#yaml-anchors-and-aliases)
requires a successful installation and permits later checks after a failure
unless the run was cancelled. The simulation still requires a
[successful job so far](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)
and passing experiments on Python 3.12. Every check remains required.

We planted the same five faults in two temporary branches. They broke lint,
formatting, type checking, the source line budget and a JavaScript assertion.
Times below start when GitHub created the workflow run.

| Trial | Failures shown per job | First failure | Last failure | Full wait | Runner seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| [One step](https://github.com/hcekne/anaxigraph-v2/actions/runs/52619655577) | 1 | 15–18 s | 15–18 s | 285 s | 525 |
| [Separate steps](https://github.com/hcekne/anaxigraph-v2/actions/runs/52619660496) | 5 | 16 s | 24–25 s | 289 s | 530 |
| [Separate steps on clean code](https://github.com/hcekne/anaxigraph-v2/actions/runs/52619731959) | 0 | — | — | 299 s | 549 |

Both failure runs finished both suites and retained two verified unit records.
Neither started the simulation or built a package. The clean run retained both
tested builds, both records and all 26 simulation stages. The new workflow also
lets AnaxiGraph read all nine static commands within the existing capture limits.
Previously it could read six in full. Other long steps still have partial evidence.

In [two local pairs](evidence/static-feedback.json) we fixed only the reported
problems after each run. The one-step version needed five edits in succession
and executed 28 commands through the final pass. The new version needed one
round of edits and 18 commands. Reversing the order gave the same result.
The repairs were scripted. A developer could spot several issues independently.

**Decision.** Keep separate results for these cheap independent checks. A single
fault can cost more runner time because later checks still run. One hosted
trial on each configuration cannot establish typical costs or speed. For a
dependent step such as testing a wheel, require its build to succeed first.

### Can we use the time before the job ends?

The [step reader](../experiments/real_repository/README.md#which-static-checks-failed)
looks for a failed check that a developer can repeat locally. It matches the
workflow and source revision against the run attempt, checkout log, step
positions and command recorded by the runner. It proposes arguments from a
recognized declaration. It never executes them. The [tests](../experiments/real_repository/test_failed_steps.py)
include a shifted step, an ambiguous job, output that resembles a command
and an unsupported shell.

We replayed both versions of the five-error trial above. With all checks in one
shell step, the reader left the command blank. With separate steps it located
the five checks on both Python versions. Each suggestion failed for the expected
reason in the broken checkout and passed in the repaired one.

We [ran the same broken revision again](https://github.com/hcekne/anaxigraph-v2/actions/runs/52641142288)
and queried the running jobs, Python 3.12 first. The [timings](evidence/failed-steps.json)
include the GitHub requests and source comparison. We had already prepared
both local checkouts and reviewed the expected commands.

| Job | Fetch suggestions | Reproduce five failures | Check known repairs | Job time still remaining |
| --- | ---: | ---: | ---: | ---: |
| Python 3.12 | 7.43 s | 2.74 s | 2.28 s | 230 s |
| Python 3.11 | 7.30 s | 2.48 s | 2.38 s | 176 s |

Both jobs were still testing after the local checks. Each job eventually failed
on all five checks, kept a verified unit record and blocked packaging.
The trial measures how early someone could start a repair. It excludes time
to diagnose or implement one.

**Run cheap local checks first when the developer already knows them.** Across
eight local pairs on the same prepared checkouts, the five reported checks took
a median 2.57 seconds. All nine took 3.67 seconds. Saving 1.11 seconds at the
median per pair cannot cover the lookup time. Keep the GitHub option for
understanding a reported problem. Try finding the local checks directly in
the workflow before pushing, without adding a mandatory hook.

### What can we catch before pushing?

We gave the [local reader](../experiments/real_repository/README.md#which-checks-could-i-run-before-pushing)
only the checkout and workflow path. We compared its suggestions with the
nine commands reviewed for the five-error trial and ran the reviewed commands
in order, continuing after failures. The earlier grouped workflow yielded
zero suggestions. The separate steps yielded nine on both revisions. The
reader flagged partial evidence in both workflows because some scripts
exceeded the capture limits.

Across [eight local runs](evidence/local-checks.json) we repeated both
revisions on Python 3.11 and 3.12, reversing order on the second pass. The
four broken runs showed the same five diagnostics. The four repaired runs
passed every check.

| Local measurement | Median |
| --- | ---: |
| Start the tool and find the commands | 0.60 s |
| Find the commands and see the first error, broken runs only | 0.68 s |
| Run the nine commands alone | 3.50 s |
| Find and run all nine | 4.03 s |

Each median uses individual runs. The first check happened to fail. These
times include command startup on warm checkouts with locked dependencies
and Node 18, while Actions used Node 22. They exclude installation, review
and repair. The reader cannot predict the cost or order of future failures.

In the invoice starter project, an unused import passed pytest and failed
the suggested Ruff check. Removing the import made both pass. We also
generated a fresh starter workflow, applied it, repeated the checks and
reversed the patch. The checkout was clean again. Replaying four recorded
GitHub jobs returned the same answers after sharing the reader.

We inspected three other projects without executing them. In
[Click](https://github.com/pallets/click/blob/934813e4d421071a1b3db3973c02fe2721359a6e/.github/workflows/tests.yaml#L51) and
[Flask](https://github.com/pallets/flask/blob/ab8149664182b662453a563161aa89013c806dc9/.github/workflows/tests.yaml#L51), the reader pointed to
`tox.ini` for the typing environment and left the matrix command unresolved.
In [HTTPX](https://github.com/encode/httpx/blob/26d48e0634e6ee9cdc0533996db289ce4b430177/.github/workflows/test-suite.yml#L27-L34) it pointed to the check,
test and coverage scripts. It offered no command in any of the three projects.

**Decision.** Keep this optional. For a developer who already knows the
commands it adds a lookup. For a new contributor the next trial should
compare time to a correct check against simply opening the workflow. Include
projects that delegate to other files and measure the time spent reviewing
the suggestions.

### When can someone name the failing test?

In the normal pytest log, a developer can see an `F` beside a filename and
still have to wait for the function name. We added a [small pytest hook](../scripts/ci/early_failure.py)
to print the phase, file and function while the rest of the suite continues.
It leaves parameter values and captured output for the final report.

We [planted two failures](evidence/early-test-feedback.json) on temporary branches.
One test failed in the unit suite on Python 3.11. A different test failed in the
experiments on Python 3.12. The table uses runner log timestamps from workflow
creation. The final column measures the time between the name and the detailed
`FAILED` line in the same job.

| Run | Suite | File and F | First function name | Lead over final report |
| --- | --- | ---: | ---: | ---: |
| [Ordinary output](https://github.com/hcekne/anaxigraph-v2/actions/runs/52633928558) | Unit | 37.3 s | 228.7 s | <0.1 s |
| Ordinary output | Experiments | 26.4 s | 124.2 s | <0.1 s |
| [Exception notice](https://github.com/hcekne/anaxigraph-v2/actions/runs/52633919482) | Unit | 36.2 s | 36.2 s | 190.5 s |
| Exception notice | Experiments | 25.0 s | 25.0 s | 93.7 s |

Both runs collected 1,227 unit cases and 684 experiment cases on each job.
Both blocked packaging and kept the verified unit record from the passing unit
suite. The waits were 230 and 229 seconds with 430 and 417 runner seconds.
One pair cannot establish a speed improvement. The measurements tell us when
the runner printed a name. Browser display, time to start a repair and time to a
passing build need separate measurement.

**Keep the exception notice.** A local passing example printed 583 bytes with
or without it. Verbose output took 757 bytes and also showed a passing case's
parameter ID. An earlier hook ran for every passing case and
[distorted test selection](#can-reporting-a-failure-hide-another-test).
The [regression tests](../experiments/real_repository/test_suite_overlap.py)
inspect the log from a later test while pytest is still running. They cover
setup, test calls, teardown, expected failures and collection errors. Unusual
names get a generic message. Outcomes without an exception can lack a notice.
Always check the final pytest result and the workflow status.

### Time to a verified package

Our second pipeline links the release build to publication and an installation check.
We [replayed two releases](evidence/release-feedback.json) from source CI creation through
the end of the public check. The release notes supplied the run IDs. We checked each
tagged commit against both source runs and the release manifest, then compared the two
distribution hashes with the notes and the GitHub release assets.

| Version | Source CI | Gap before build | Build | Gap before publisher | Publisher through install | Total elapsed | Total runner time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [1.0.0](releases/1.0.0.md) | 212 s | 93 s | 32 s | 263 s | 74 s | 674 s | 457 s |
| [1.1.0](releases/1.1.0.md) | 471 s | 15 s | 24 s | 53 s | 121 s | 684 s | 779 s |

The [1.1.0 publisher](https://github.com/hcekne/anaxigraph/actions/runs/45083476596)
uploaded once. Public file hashes matched. Installation failed after 45 seconds and that
job ended after 47. The release notes record a stale package listing. After a 55-second gap,
verification ran again and succeeded in 19 seconds. GitHub listed successful validation
and upload again under new job IDs, with their original runners, timestamps and steps.
The [timing reader](../experiments/real_repository/README.md#what-ran-again-after-a-failed-installation)
now checks the prior results before counting just the new work.

**Keep validation, upload and verification in that order.** These jobs depend on each
other. The intervals between workflows may include human review. Two releases cannot
tell us which waits are avoidable. This replay measures historical package availability.
It does not measure a service rollout or the time to implement a change.

### Retrying only the package listing

**Keep the check in experiments.** In a [local rehearsal](evidence/package-check.json)
each run copied one build to a temporary directory. A caller read the listing, checked the
downloaded bytes, installed the wheel offline, checked its version and scanned a one-function
project. The [adviser](../experiments/real_repository/README.md#which-package-check-comes-next)
could suggest up to five more reads. It had no way to repeat an upload.

We compared setting up a fresh verification environment after a stale listing with keeping
the first environment. Both waited two seconds for the next read. Keeping the environment
won four of five pairs, saving 0.143 seconds at the median. Results ranged from 0.252 seconds
slower to 0.381 seconds faster. In five more pairs the files appeared immediately. Even with
identical steps the differences ranged from 0.500 seconds slower to 0.252 seconds faster.
Local variation can explain the apparent gain. We cannot claim any of the earlier 55-second
gap as a saving.

The wheel built from `1ab51be` and the published release both identify as 1.1.0. Using
the published hashes for this local build stopped verification before installation. So did
changing a downloaded wheel or exhausting the listing retries. A stale installation report
and an installed scan that missed the expected symbol both stopped after one install.
All five cases kept the upload count at one. A future trial should measure queueing and
registry visibility against a disposable hosted destination. No publisher changed.

### Did an existing installation get the new command?

When we followed our guide with 1.0.0 pinned, the upgrade exited
successfully but the installed command still rejected `tests`.
We [tried both published wheels](evidence/tool-upgrade.json)
in separate tool directories on Python 3.11 and 3.12 using uv 0.13.5.
The wheel digests matched the [1.0.0](releases/1.0.0.md) and
[1.1.0](releases/1.1.0.md) release records.

| Command starting from the old pin | Exit | Installed version | `anaxigraph tests` in a new project |
| --- | ---: | --- | --- |
| `uv tool upgrade anaxigraph` | 0 | 1.0.0 | Unknown command |
| `uv tool upgrade 'anaxigraph>=1.1.0'` | 1 | 1.0.0 | Unknown command |
| `uv tool install 'anaxigraph>=1.1.0'` | 0 | 1.1.0 | Correctly reports no recorded suite |

All 73 package files matched the new wheel after reinstalling.
**Keep the [revised instructions](usage.md#upgrading-from-100) and test the
installed command.** The [offline regression](../experiments/real_repository/test_tool_upgrade.py)
also checks a subsequent upgrade using a sample tool. It failed with the
original instructions. We have exercised the 1.0.0 migration only. The
older 0.9.x service and its data remain outside this trial.

### Could a broken package pass before release?

Yes. We [removed a dashboard script](evidence/wheel-gate.json) from a
local wheel. The installed command printed 1.1.0, passed all ten recorder
cases and completed a scan and both review requests. The dashboard would
still request the missing `workspace.js`. The [release checker](../scripts/release_artifacts.py)
rejected the same wheel in 0.32 seconds.

We now run that check on both distributions during [ordinary CI](../.github/workflows/ci.yml).
It compares packaged files with the checkout. CI also checks the installed
version, compares files at the recorder's installed location and verifies
both archive digests again before upload. Substituting the published
1.1.0 wheel for a different local build of 1.1.0 stopped the trial on
both interpreters before the recorder tests. The published wheel was
correct for its own revision.

**Keep the checks.** Both clean builds passed. Running the added comparisons
alone took a median 0.43 seconds across ten local runs, excluding the cost
of the [new regression tests](../tests/test_release_artifacts.py). Those tests
use controlled tool responses to exercise seven failures, including a
recorder lookup that printed a path but failed, an extra archive and an
archive changed during testing. Publication remains a separate operation.

The [first hosted build](https://github.com/hcekne/anaxigraph-v2/actions/runs/52663044134)
passed the new checks on both Python versions. We also verified the digests
of all five uploaded artifacts and the contents of the two unit test records.

### Can CI find a broken wheel while the tests run?

**Start the package checks alongside the suites on each existing runner.**
On the job that finished last in [ten successful pushes](evidence/package-overlap.json),
the suites took a median 176.5 seconds. Only then did packaging start.
Building took another 1.5 seconds at the median and testing the installation
took 11. A packaging failure could stay hidden until both suites finished.

We tried both orders locally on Python 3.11 and 3.12, reversing which ran
first. All four pairs finished sooner with overlap, saving a median 34.3
seconds. The unit suite itself finished 3.5 seconds later at the median.
Long workflow steps had also put the package command beyond the CI reader's
preview. We moved the commands into [one script](../scripts/ci/run_suites.sh),
checked that the review could read it and ran the comparison again.

| Final rehearsal | Successful run, previous order | Successful run, overlap | Broken wheel detected, previous order | Broken wheel detected, overlap |
| --- | ---: | ---: | ---: | ---: |
| Python 3.11 | 83.4 s | 43.6 s | 55.0 s | 6.4 s |
| Python 3.12 | 65.6 s | 40.1 s | 39.5 s | 6.5 s |

Each local comparison used 89 unit cases, 47 experiments and the ten
installed recorder cases. The same four unit files recorded identical
execution links on matching inputs. Removing `workspace.js` from the wheel
stopped the package check before installation. The other suites finished
and kept their successful evidence. The failing job blocked the package.
Only the unit suite inherits the recording settings. A separate final
step checks the tested bytes immediately before upload.

These timings exclude setup, drift simulation and uploads. GitHub previously
spent much less time than the local machine testing the installation.
Compare the full wait, unit completion and runner seconds on subsequent
pushes. Restore the earlier order from `92998e4` if contention outweighs
the gain. Keep all suites, the drift check and both package checks.

### Can a package build invalidate the test run?

Yes. In [one push](https://github.com/hcekne/anaxigraph-v2/actions/runs/52701882326)
all 1,362 Python 3.12 unit tests passed. Saving the recording failed 116
seconds into the suite because the checkout differed from the starting
manifest. GitHub logged that manifest while setuptools was building a tarball
inside the checkout. The temporary folder disappeared 35 milliseconds later.
The failed manifest was unavailable, so we cannot identify its exact paths.

We paused the real package build at that point in [two local replays](evidence/build-isolation.json).
Both Python 3.11 and 3.12 saw the same 631 files before and after packaging.
Midway through the build they counted **791**. All 160 extra files were
under `anaxigraph-1.1.0/`. The ten installed recorder tests and 20 unit tests
passed each time. Both saves failed.

The [CI script](../scripts/ci/run_suites.sh) now builds a copy of the Git
revision in the runner's temporary directory and checks both distributions
against the checkout. Repeating the pause found 631 files throughout and
both saves verified. The same guard still rejects a changed source file.
Replaying the failed save now names the first of 160 removed inputs,
`anaxigraph-1.1.0/LICENSE`. We kept the parallel schedule. Measure subsequent
pushes separately because the build command changed.

### Are we timing the same commands?

Two pushes, `67b113d` and `6eba998`, used identical workflow files. The second
changed two simulation helpers. A workflow-only comparison ranked tests across
both runs. [Checking the helpers](evidence/timing-inputs.json) against the
recordings rejected the second run and named `experiments/drift/oracle.py`.
Use separate groups when the reviewed inputs change. This also matters when
the commands move into a shell script.

We [replayed](../experiments/real_repository/README.md#which-faster-tests-would-shorten-a-build)
the first overlapping package run from GitHub and local records. Both gave the
same ranking. The preceding six pushes used the previous workflow. The table
compares their medians with the first result under the new schedule.

| Measure | Previous six | First with overlap |
| --- | ---: | ---: |
| Workflow creation to last job | 217 s | 197 s |
| Sum of both job durations | 398.5 s | 369 s |
| Python 3.11 unit recording finished | 163.5 s | 171 s |
| Python 3.11 wheel checked | 176 s | 17 s |
| Python 3.12 unit recording finished | 175.5 s | 160 s |
| Python 3.12 wheel checked | 190 s | 14 s |

The last four rows start when the suites start. Package completion used the old
step end or the new script report. Both packages finished before either unit
suite on the new run. Python 3.11 took longer to finish its recording. Repeat
before attributing any change in overall wait or cost to the schedule. These
pushes changed code and ran on different hosts. Matching the reviewed files
leaves other inputs and available CPU uncontrolled.

### How soon do both package checks finish?

We [replayed six successful pushes](../experiments/real_repository/README.md#which-faster-tests-would-shorten-a-build)
with the new schedule. Downloading the logs and artifacts again produced the
same result as the saved records. [Compare them with the previous six](evidence/suite-feedback.json).
The clock now starts at workflow creation, so it includes the queue and setup.
Each row takes the median after combining the two Python jobs within each run.

| Seconds | Wheel checked after tests | Wheel checked alongside tests |
| --- | ---: | ---: |
| First wheel result | 192 | 35 |
| Both wheel results | 214 | 40.5 |
| First unit result | 178.5 | 157 |
| Both unit results | 201 | 194.5 |
| Both experiment results | 137.5 | 133.5 |
| Drift simulation on Python 3.12 | 188 | 173.5 |
| Last required job finished | 217 | 197.5 |
| Sum of runner seconds | 398.5 | 352 |

Keep checking the package alongside the tests. The old wheel step ended late
in the job. Its replacement reported early on all six runs. Changes in code,
runner speed and the measurement method limit what we can attribute to the edit.
The unit recording finished last among concurrent checks on the final job five
times. Drift finished last once. Cutting every recorded unit test by 10% would
save an estimated 12.9 seconds of waiting under the model. Look for repeated
work across tests and check that the same failures still surface.

The six passing runs include [one repair](https://github.com/hcekne/anaxigraph-v2/actions/runs/52675303408).
The [failed push](https://github.com/hcekne/anaxigraph-v2/actions/runs/52674645704)
named the failing test after 93.6 seconds. The step failed after 137 seconds.
It took **516 seconds** from workflow creation to a passing build, including
117 seconds between runs. The test changed a digit in a Python fixture, then
started a second process that could still read the previous compiled file.
The repair disabled bytecode writes before the fixture's first run. Check
whether an existing cache can also hide a real edit during local recording.
Neither CI run establishes that a package reached users.

### Can a verified recording miss an edit?

Yes. After the [failed push](#how-soon-do-both-package-checks-finish), we
[replayed the problem](../experiments/real_repository/README.md#can-a-recorded-run-use-old-python-code)
with an application import, a changed pytest assertion and an import in a
child process. Each changed one digit at the same file size and timestamp.
A fourth test stayed correct. On both Python versions the old cache hid every
failure. Every recording matched the source fingerprints and finished reports.

| [One local run per setting](evidence/recording-cache.json) | Faults found on each version | Python 3.11 | Python 3.12 |
| --- | ---: | ---: | ---: |
| Existing cache | 0 of 3 | 1.18 s | 1.64 s |
| Disable writes after editing | 0 of 3 | 1.48 s | 1.38 s |
| New cache, writes enabled | 3 of 3 | 3.58 s | 2.96 s |
| New prefix and disabled writes | 3 of 3 | 3.68 s | 4.02 s |
| Same edits with a later timestamp | 3 of 3 | 1.57 s | 1.20 s |

Offer [fresh settings](usage.md#recording-after-a-quick-edit) to people and
agents recording on reused checkouts. Keep them optional. This tiny project
spent extra time importing code. The trial says little about that cost on
a large suite, custom loaders or processes that ignore the environment.
Exercise the fault experiment itself on a checkout with an existing cache.

### Could the fault experiment miss a real failure?

Yes. We lowered a shop's item limit from three to two, preserving the second
on the file clock. The selection picked the right two of three test files.
Old compiled code let both pass. With a fresh cache per suite, both tests
failed and the third still passed. The local trial took 8.35 seconds for
the two runs together, up from 2.41 seconds for the misleading pass.

The [same experiment](evidence/planted-reports.json) accepted four invalid
inputs. It read old XML after a command wrote nothing, accepted an interrupted
run that left a report, accepted one of three recorded files and reused
previous results after the command changed. The [revised command](../experiments/real_repository/README.md#does-a-planted-fault-produce-a-new-report)
rejected all four. The [tests](../experiments/real_repository/test_plant_faults.py)
also introduce errors after an edit and compare the restored bytes.

Three additional pairs used a fresh cache location with and without writes.
All six runs detected both faults. Allowing writes was slower twice. Keep
writes disabled for this experiment. Recheck on a larger project with
many Python workers.

We then added an existing failure to the third test file, `test_labels.py`.
The shell read the limit and set an environment variable outside the recorded
project. When the limit fell, a second case in that file failed. Discounting
the whole file reported zero missed failures. Comparing individual JUnit
names correctly exposed `test_limit_label`. The prediction still left out
the file. Keep the full run for external inputs the map cannot see. Changes
in parameter names or intermittent failures can also produce new case names.

### Can an unfinished fault check make a pipeline win?

Yes. On a [small Python project](evidence/fault-evidence.json) we planted
two faults. Pytest caught one and returned the timeout code for the other.
The live runner withheld approval. The saved report dropped the unfinished
trial, so a second reader accepted the one remaining result. The
[collector](../experiments/feature_drift/collect_evidence.py) now keeps the
raw evidence and leaves the previous report untouched. The reader marked
that report stale because the test had changed.

We also ran both reporting commands against ten synthetic histories. Each
compared three matched pairs of 20 requests and three later changes. One
side edited fewer files and selected fewer tests by design. We varied one
checkpoint without a separate saved approval decision.

| Evidence | Histories | Earlier wins | Revised decisions |
| --- | ---: | ---: | --- |
| Complete counts or complete individual trials | 2 | 2 | 2 wins |
| Missing, impossible or unverified measurements | 6 | 5 | 6 incomplete |
| Confirmed miss, including one hidden by a zero total | 2 | 1 | 2 failures |

The live decision, saved comparison and audit agreed in all ten cases.
The 240 input files stayed byte-identical. These tests establish how we
score the evidence. They say nothing about which coding approach wins
on real development work.

### Can full coverage hide a missed test?

In a [synthetic comparison](evidence/exact-coverage.json), 100 of 200 tests
exercised each of 201 files. A selector left out one of those tests for one
file. It covered 20,099 of 20,100 observed pairs. The saved percentage
rounded to 100% and the comparison picked a winner. The exact count was
already in the history.

We changed one checkpoint in one of six histories and ran both readers.
The original comparison picked a winner for all five inputs. The new one
gave the same decisions on the original files and on fresh measurements.

| Input | Individual files | Two files changed together | Comparison |
| --- | --- | --- | --- |
| Complete baseline and selection | Complete | Passed | Eligible |
| One omitted test for one file | Gap | Passed | Failed |
| Omission only when both files changed | Complete | Failed | Failed |
| 199 of 200 tests passed with exit code zero | Unknown | Passed | Incomplete |
| Incomplete collection | Unknown | Passed | Incomplete |

The [summary](../experiments/feature_drift/report.py) now retains the measured
fraction and shows omitted pairs alongside the combined result. Historical
records with only a rounded fraction cannot recover an exact count. A
failed selection establishes a missed obligation. It does not tell us
whether a customer would have encountered a bug.

### Test what the tool recommends

Use [CI capture](../tests/test_ci_evidence.py) and [review tests](../tests/test_delivery_analysis.py)
as starting points. Add small workflow examples with known answers.

| Input | Expected result |
| --- | --- |
| Two independent 4- and 6-minute jobs start together, followed by a 1-minute check | Report 7 minutes elapsed and 11 runner minutes, assuming no setup or queue. |
| An independent check is queued behind a build in the workflow | Propose overlap. If it consumes the build's artifact, preserve the dependency. |
| A second required workflow finishes later than the proposed improvement | Show that it still determines when the developer can merge. |
| A matrix job fails, a retry succeeds or a run is cancelled | Keep all attempts and the first failure. Distinguish eventual success from first-pass success. |
| A dynamic command, missing history or unknown permission prevents verification | Identify the missing evidence. Give no invented savings or permission to remove checks. |
| A workflow already runs independent jobs together | Leave the working design alone. Do not add jobs to satisfy a recommendation quota. |

### Can a current CI review still be incomplete?

Yes. We replayed ten small workflows through the application before and after the change.
Both versions captured a plain command with and without an ordinary root package script.
Of the other eight examples, six previously appeared complete and two stopped the review.

| Input | Earlier result | Required result |
| --- | --- | --- |
| A command with an assignment or credential-related text, or a missing local action | All three appeared complete | Identify the calling declaration as incomplete. Keep the redaction. |
| An assignment in a package script, invalid JSON or a sensitive script name | All three appeared complete. A separate manifest reader also exposed the synthetic script name. | Mark the package scripts partial. Omit the synthetic value from the whole request. |
| A list as an action reference or deeply nested JSON | Both raised exceptions | Continue the review with partial evidence. |

The [capture tests](../tests/test_ci_evidence.py) exercise these limits, including nested
local actions. The [application tests](../tests/test_delivery_application.py) cover filtered
reviews and transfer between checkouts. With matching inputs, removing or changing the
coverage in the portable record must leave the proposal and its origin intact. The next
export must repair the coverage and a second export must leave the file unchanged.
These are deterministic tests with synthetic review answers. They measure evidence handling.

**Where does the developer see the gap?** We reviewed one of two workflows in a temporary
checkout. Its fourth line called a missing local action. The command line, MCP and dashboard
gave the same caution and location, `.github/workflows/ci.yml:4`. In Chrome at 390 and
1,280 pixels wide, the text fit the workflow card and the saved review heading before and
after expansion. The proposed change remained visible. The
[dashboard tests](../tests/dashboard_loading.test.cjs) also change the checkout status
between listing and opening a review. The heading must then show the stale status.
With no recognized workflow, a project assessment counts as zero pipelines.

The capture and transfer fixes added 41 production lines. Surfacing the limits and
locating the first affected step added 68, bringing the package to 15,157 lines.
These checks establish that the message reaches the developer. A faster repair still
needs a timed comparison with a developer or agent who has not seen the fault.

### Which files did the CI review leave out?

We created two projects with one command per file and a broken assertion in
the last file. Each review used a synthetic answer. The earlier warning said
to check referenced scripts. The new warning reported the first file beyond
the eight-file limit and the number of distinct paths still waiting. Exporting
each review and importing it in a second folder preserved the warning.

| Scripts | First omitted | Running that check | Running all checks | After repair |
| ---: | --- | --- | --- | --- |
| 9 | `jobs/check_8.py` | Failed | Failed on check nine | All passed |
| 10 | `jobs/check_8.py` | Passed | Failed on check ten | All passed |

Naming only the first path could hide the need to inspect the tenth check.
Keep the count and all required checks. The reader never ran the commands.
We ran them separately. This trial measures which fault the hint led to.
It cannot establish how much time another developer would save.

On V2 at `5399c88`, the review of CI alone and the review including release
both flagged two omitted files starting with `tests/test_child_recording.py`.
The warning retained the workflow location at `.github/workflows/ci.yml:83`.
In a separate fixture, a hidden shell assignment and a hidden Python import
previously brought file contents back into the review. The
[request test](../tests/test_delivery_application.py) checks that neither
private marker reaches the request and that a visible import still does.
These changes added 21 production lines, bringing the total to 15,384.

### Can a CI review find a Python module command?

We [compared seven small projects](evidence/ci-module-commands.json)
with `3789f28`. Four contained a broken tax calculation. We ran each
declared command separately and verified that it failed on the planted
assertion and passed after repair.

| How the check starts | What the earlier reviewer could see | What the new reviewer can see |
| --- | --- | --- |
| `python -m task.check` from the invoice folder | No script | The check and the assertion in its helper |
| A shell script launching the same command | Shell script only | The script, check and helper |
| `python -m cases.invoice` | No script | Package entry point and the assertion imported from the parent package |
| Shell script running eight scripts before `python -m totals` | First omitted script | Both omitted paths, including `totals.py`. The assertion stays outside the eight-file limit. |

With no local file, `python -m installed` now prompts a check of the CI
environment. That tells us nothing about whether the runner has the package.
On V2 itself the same eight files were selected. The list of remaining
paths grew from two to four, including `experiments/drift/campaign.py`.

We saved a synthetic assessment for each example and imported it into
a fresh folder. All seven transferred within each version. A first attempt
changed the input identity of all seven. Omitting empty fields from the
request kept both unchanged reviews reusable. The five changed requests
need a new review. The [application tests](../tests/test_delivery_application.py)
also check that editing a helper makes its saved review stale.

This change added 55 production lines, bringing V2 to 15,563. The trial
shows which files reach the reviewer. It does not measure time to repair.

## Shorten the development cycle

### How much time passes before the first push?

We followed [15 consecutive V2 tasks](evidence/task-cycle.json) from the
timestamp on the clean starting snapshot to the last required CI job.
We used a fresh database per task. Any work before that snapshot falls
outside this measurement. The [timing experiment](../experiments/real_repository/README.md#how-long-did-a-coding-task-take-through-ci)
checks the base and final commits and preserves incomplete results.

| Tasks | Before CI | First push through passing CI | Start through passing CI |
| --- | ---: | ---: | ---: |
| All 15, median | 437 s | 225 s | 667 s |
| 13 first passes, median | 437 s | 223 s | 662 s |
| Python reader, one repair | 530 s | 616 s | 1,146 s |
| History command, one repair | 302 s | 627 s | 929 s |

Each median uses the individual task intervals. On all 13 first passes,
more time elapsed before CI than during it. The two repairs reversed
that pattern. The history command's CI failure came from a separate test
whose child process could exit during cleanup. We count the repair it
required without attributing the fault to the command.

All 14 subsequent tasks started while the previous build was running.
The clocks include experiments and time spent on other work. Adding the
times would double-count shared time. **Measure both parts of a change.**
Track local repairs and verified delivery separately. These observations cover one agent and
do not compare assisted with unaided work.

### Did the logs name a failing test earlier?

The [three failed job logs](evidence/first-case-time.json) identified a
test in the corresponding revision. The [task report](../experiments/real_repository/README.md#when-did-the-log-first-name-a-test-in-that-revision)
checks the name against Git even after a repair. It uses the earliest
matching timestamp from all failed jobs. A file name alone is insufficient.

| Task | Task start to test name | First push to test name | First push to failed step | Earlier by |
| --- | ---: | ---: | ---: | ---: |
| Python reader | 658 s | 129 s | 231 s | 102 s |
| History command | 405 s | 103 s | 190 s | 87 s |

These times come from completed logs. We cannot infer when a developer
could read them or how much time a repair saved. **Keep the hint separate
from check results.** Supplying the logs left every repair count and pass
time unchanged. Measure the first useful local result on future tasks.

### Choosing which tests to try first

The [50-change replay](agent-workflows-and-ci-2026-12-28.md#experiment-3--which-test-should-i-run-first)
found an edited test among the top three suggestions 7 times for the current brief, 16 for a
combined answer and 19 for name search. An edited file is only a clue to usefulness.

- Extend [navigation replay](../experiments/real_repository/replay_navigation.py) and
  [change guidance tests](../tests/test_change_guidance.py). Reserve fresh tasks before tuning.
  At each parent revision compare the current brief, search alone and a brief with evidence
  from observed tests. Include tasks with no existing test and similarly named unrelated files.
- Ask a person and an agent independently to locate the owner, name the public operation and
  run the first useful check. Give them the original request, hiding the fix and expected
  answer. Rotate equivalent tasks to limit learning. Record incorrect leads and unnecessary
  tool calls. Check that the terminal, agent and web views agree on the underlying evidence.
- A useful bug check fails for the intended reason before the fix and passes after it.
  For a refactor it passes on both good versions and fails on a deliberately broken one.
  If no such test exists, say what behavior needs one. Time the whole path from task start.
  Keep a more complex ranking only if it beats simple search on fresh tasks without more
  incorrect answers. Ordering local checks leaves the full CI obligations intact.

### Can an owner have a test filename?

The application imports `test_selection.py` to decide which tests a change needs.
The brief usually leaves it out of the suggested owners because its name looks
like a test. An explicit filename or symbol can still bring it back.

We [replayed 60 changes](evidence/owner-candidates.json) through `be313d8`.
Each search saw the parent checkout and the next commit's subject. A hit meant
an existing Python file in the shipped package that the commit then edited.
We counted all such edits, including files with test names. The
[experiment](../experiments/real_repository/README.md#can-an-owner-have-a-test-filename)
also reranked 20 tasks recorded before editing. Sixteen changed an existing
Python or script file, including experiments and tests. The other four had
no eligible answer. All 20 original briefs agreed with the replay on the
first file and the set of three. The last two suggestions traded places once.

| Candidate rule | First of 60 | Within three of 60 | First of 16 tasks | Within three of 16 tasks |
| --- | ---: | ---: | ---: | ---: |
| Current brief | 5 | 17 | 3 | 6 |
| Also allow any test file imported by ordinary code | 14 | 28 | 3 | 7 |
| Limit that exception to likely libraries | 14 | 30 | 4 | 8 |
| Keyword search | 6 | 20 | 4 | 6 |
| Keyword search with the same likely libraries | 13 | 29 | 5 | 8 |

An experiment imports a real test file for its sample answers. Allowing every
import lost two previous top-three hits. Excluding test directories and files
with recognised pytest definitions recovered both. The narrower rule gained
13 hits on the 21 edits involving test-prefixed modules. Eleven gains came from
`test_selection.py` and two from `test_record.py`. On the other 39 edits it
matched the brief's 14 hits. Both gains on the earlier task requests came from
`test_selection.py` and overlap the title replay.

**Decision.** Keep this in experiments. With the same extra files, the brief
beat keyword search on eight titles and lost on seven. Search put a useful
file first on one more of the 16 requests. We developed the narrower rule on
these examples. Try it next on other packages with different responsibilities,
and check whether an agent reaches a useful failing test sooner. Keep potential
test obligations, explicit requests and review scopes intact.

### Does a direct link pick a better test?

For the Git inventory change, the brief identified the right source file and
suggested three unrelated experiment tests. Searching test names put
`tests/test_indexing.py` first. We tried promoting a name match with a direct
reference to the leading owner, then tried allowing a link to any likely owner.

The [replay](../experiments/real_repository/README.md#which-test-would-i-edit-first)
used 60 changes each through [Click 8.1.8](https://github.com/pallets/click/releases/tag/8.1.8),
[HTTPX 0.28.1](https://github.com/encode/httpx/releases/tag/0.28.1) and
[Flask 3.1.0](https://github.com/pallets/flask/tree/3.1.0). Only the parent checkout
and commit subject were available for ranking. Of 180 changes, 71 modified an existing
`test_*.py` file with a recognized test definition. The other 109 had no such target.
Each cell gives hits **first / within three** on the eligible changes.

| Input | Eligible | Brief | Names | Leading owner | Any owner |
| --- | ---: | ---: | ---: | ---: | ---: |
| Click | 19 | 5 / 9 | 7 / 10 | 8 / 11 | 8 / 10 |
| HTTPX | 31 | 5 / 10 | 16 / 20 | 16 / 21 | 15 / 21 |
| Flask | 21 | 0 / 0 | 7 / 12 | 3 / 13 | 3 / 13 |
| All three | 71 | 10 / 19 | 30 / 42 | 27 / 45 | 26 / 44 |
| V2 tasks, separate | 20 | 4 / 5 | 8 / 12 | 5 / 11 | 8 / 13 |

In the [recorded results](evidence/first-linked.json), the leading owner's link
gained four first hits and lost seven against search on the public projects.
On Flask the brief led with a sample application under `tests/test_apps/` seven times.
None of those files defined a test function. Across all 180 changes the brief found
a modified package file first 73 times, versus 60 for source search. No imported
library matched the proposed test filename exception, leaving that question open.

V2 used 29 agent requests saved before editing with a matching clean parent map.
One more preparation lacked that map. The V2 example prompted the experiment.
Scoring edits favors familiar test names and tells us nothing about faults caught.
We did not run the external projects' code.

**Decision.** Keep both link rules in experiments. Try showing a plausible test
separately from supporting fixtures. Investigate the ten public cases where search
returned nothing. Compare with simple search on fresh tasks. Test that the first
command collects a check and catches the intended fault. Preserve wider obligations.

### What if we know which file will change?

After locating the code, try [naming the source files](../experiments/real_repository/README.md#can-earlier-commits-suggest-a-test).
Promote the first test name match that directly references one of them.
If none does, keep the name search order.

We [replayed 59 V2 plans](evidence/first-planned.json) against their clean
starting maps. One further plan was assessed after the checkout changed and
was excluded. We hid the planned test files. Of 38 plans with a recognized
source module, 32 went on to modify an existing test file. The searches
used the task text visible in the saved brief, shortened in 40 of 59 tasks.
The original brief could use the full description. The public replay used
the same 180 changes as above with the current map reader. It used commit
titles and the eventual package paths as a substitute for a plan.

| First match on an edited test | V2, 32 tasks | Click, 19 | Flask, 21 | HTTPX, 31 |
| --- | ---: | ---: | ---: | ---: |
| Saved or replayed brief | 5 | 4 | 0 | 5 |
| Name search | 17 | 7 | 7 | 16 |
| Known source with name fallback | 26 | 7 | 9 | 16 |

The source rule gained ten first matches and lost one on V2. Across the
public projects it gained three and lost one. On the next V2 task, `96b7eea`,
it suggested a CI starter test that imported the reader. None of its three
suggestions pointed to the edited review tests.

In the [eight earlier package reversions](#can-earlier-edits-point-to-a-useful-first-test)
this rule picked files that caught four faults, compared with two for name
search. One of those four came from the name fallback. We checked 18 saved
runs against the package and test versions and ran six more locally. Both
clean versions passed. On the old package, the median test command took
4.72 seconds. Three detections depended entirely on cases with new names.
Keep this as a way to find a place to write a check. Try the edited examples
first when available. Keep the full suite.

The [first hosted run](https://github.com/hcekne/anaxigraph-v2/actions/runs/52674645704)
exposed a problem in the new test itself. Changing a return value from 3 to 5
left the same file size. Python 3.12 ran the earlier code and the broken
example passed. We reproduced that false pass on both 3.11 and 3.12 by
holding the timestamp fixed. Disabling bytecode writes only after the
first run also missed it. In a fresh temporary project, disabling writes
before either run or using separate cache directories gave the expected
pass, failure and pass after repair. The regression test now holds the
timestamp fixed and disables writes from the start of the trial.

### Can the plan point to a regression test?

**Offer a place to inspect when there is a clear connection.** In a
[plan assessment](usage.md#everyday-agent-loop) look for a file named
`test_<module>.py` that directly references the planned module. Require a
visible `test_` function or method under a `Test` class. Skip apparent fixtures,
unsafe command paths and ambiguous decorator previews. Show up to three
examples. These are static leads. A reference does not establish coverage.

The [replay](evidence/planned-tests.json) used the 59 saved V2 plans above
plus the CI reader change that prompted the trial. We repeated the public
replay on the same parent maps, supplying eventual package paths as an
approximation of a plan. Each group includes 60 changes. The last two
columns count matches only where we have both a suggestion and an edit
to an existing recognized test.

| Project | Suggested a file | Edited a test | Both | First match | Within three |
| --- | ---: | ---: | ---: | ---: | ---: |
| V2 | 23 | 46 | 18 | 17 | 18 |
| Click | 29 | 19 | 8 | 7 | 8 |
| Flask | 34 | 21 | 12 | 7 | 8 |
| HTTPX | 6 | 31 | 3 | 2 | 3 |

The rule is often silent, particularly for HTTPX. Keep wider test search
available. We did not run any external project. In a disposable copy of
V2 at `5399c88`, we gave `assess` the two CI reader source paths. It named
`tests/test_ci_evidence.py`. The 40 original cases passed. Adding the two
regression tests from `96b7eea` exposed both errors in 1.79 seconds locally.
Restoring the implementation from the same commit let all 42 pass.

In a separate billing example, the CLI and dashboard supplied the same
command. It passed, caught a wrong price and passed after repair. At 390 and
1,280 pixels the dashboard opened the test module and removed the example
on a new assessment. The long baseline ID now wraps on mobile. The
[interface tests](../tests/test_plan_batches.py) check that examples leave
mandatory decisions and their resumption intact. The feature added 65
production lines, bringing the total to 15,449.

### Can a test name include the package?

The CI reader change in `02c5715` touched both `indexing/ci_evidence.py`
and `analysis/delivery.py`. The plan suggested `test_ci_evidence.py`.
It missed `test_delivery_analysis.py` even though that file refers directly
to the second module. Restoring the earlier warning code in a disposable
copy left the first file passing. The second caught the missing module
name. A wider check in `test_delivery_application.py` also failed.
All three passed before the change and after repair.

We [replayed the plan examples](evidence/package-test-examples.json),
keeping every earlier suggestion in place. The new rule fills remaining
slots using a single leading underscore on a source module or the containing
folder as part of the test name. We still require a direct reference and
a recognizable test. A looser rule accepting any additional word suggested
eight more files on the original Click sample with no matching edit.

| Group | Changes | Existing test edited | First match before → after | Match within three before → after |
| --- | ---: | ---: | ---: | ---: |
| Original V2, Click, Flask and HTTPX sample | 240 | 117 | 33 → 38 | 37 → 45 |
| Older changes in the same four projects | 240 | 135 | 29 → 40 | 35 → 50 |
| Later V2 plans including the CI reader | 13 | 11 | 6 → 6 | 6 → 6 |

The gains came from V2 and HTTPX. On Click and Flask we gained no
matches. Of 112 extra file suggestions, 32 named an edited file. A
developer might inspect or run a test without changing it. In the older
sample, eventual package edits stood in for planned paths.

**Could a suggestion catch a fault?** On all 18 HTTPX changes where the
rule added `tests/test_utils.py`, we ran that file on the parent, on the
new checkout with the parent package restored, and on the complete change.
We used local connections only. All parents and complete changes passed.
The restored package failed on two changes to proxy handling and one to
logging. All three detections came from the six changes that edited the
test file. None of the twelve unchanged files caught a reversion.
Keep the examples as leads for writing or inspecting tests. A useful
place to add a test may pass on the broken code today.

The [interface tests](../tests/test_plan_batches.py) check both commands
and preserve all 13 review decisions. In a small order project the CLI
suggested two commands. Changing addition to subtraction broke the totals
check while the discount check passed. Both passed after repair.
The change added 21 production lines, bringing V2 to 15,584.

### Where in the suggested file should I look?

AnaxiGraph offered no filename match for a change to `discovery.py`.
`test_indexing.py` had five tests calling that module directly. We tried
favoring the file with the most distinct calling tests whenever the filename
rule was silent. We left ties undecided. In a [replay](evidence/test-callers.json)
of the same 240 changes, this suggested 32 files. Eighteen changes also
edited an existing recognized test. The new rule matched seven of those
edits. The original first suggestion matched eleven, including cases where
both rules picked the same file. We dropped the ranking change.

Instead, the [first-check experiment](../experiments/real_repository/README.md#can-earlier-commits-suggest-a-test)
points to a call inside the file it already suggested. The file order stayed
the same on all 240 changes. The table counts matches only when we have both
a call example and an edit to an existing recognized test. A file match does
not tell us whether that particular case would have helped.

| Group | Plans | Call example | Comparable | Suggested file edited |
| --- | ---: | ---: | ---: | ---: |
| V2 | 60 | 31 | 26 | 22 |
| Click | 60 | 12 | 5 | 2 |
| Flask | 60 | 6 | 3 | 3 |
| HTTPX | 60 | 7 | 4 | 1 |
| Further V2 plans that informed this trial | 7 | 3 | 3 | 3 |

In a separate checkout at `75913bc`, asking about the file reader took
10.50 seconds including the map and history. The suggested call at line
351 caught an off-by-one size limit in 2.21 seconds. The whole file caught
two failures in 2.64 seconds. With a second fault that assumed UTF-8 for
all source, the example passed in 2.01 seconds while the file found three
failures in 3.12 seconds. Both passed before editing and after restoration.
We ran only V2 code. Use the line to find an example. Keep the file and
consumer checks.

### Does an existing map get me a test result sooner?

At `081fc00` we [repeated the file-reader task](evidence/first-check-time.json)
on clean code and with each fault above. Each pair compared the full first-check
experiment with [requesting just the planned test from a saved map](../experiments/real_repository/README.md#can-i-use-a-map-i-already-have).
We reversed the order on the second pass and ran the recommended file after
each request. The figures are medians of six local runs per column.

| Wait in seconds | Fresh comparison | Planned test with existing map |
| --- | ---: | ---: |
| Ask for a suggestion | 14.17 | 2.35 |
| Run the suggested file | 4.63 | 4.82 |
| Both commands together | 18.96 | 7.27 |

All six pairs agreed on the entire suggestion, including the call example,
and every failing case. Both caught two failures for the size bug and three
for the encoding bug. The faster command read the current files and parsed
one module after each edit. It skipped owner ranking and Git history as
well as repeated parsing. The saved database stayed byte-for-byte identical.

Creating the map with `prepare` took 14.53 seconds. Including that step,
the first request cost 21.33 seconds against 17.71. Across the first two,
the totals were 28.94 and 36.62. **Reuse an existing map** for this task.
Keep the full comparison when you need the other suggestions. This was
one repeated task on one checkout. Measure whether a developer finds a
useful check sooner on a new task before promoting this option.

The worktree regression also exposed a path bug. With `#` in a directory
name, SQLite opened a shorter path and created an empty file. Encoding the
path as a file URI kept the lookup read-only and restored reuse for a
directory containing `#`, `%20` and `?`.

### Should I run the fastest observed test first?

Keep the time visible and start with the closest relevant test. In a
[replay at e5f465f](evidence/timed-first-check.json) we supplied both the
request and the planned source path. An observed match means a test file
ran that source or read it directly in a matching full run. We froze each
first choice before reintroducing the [ten earlier faults](#first-check-results).

| First file | Faults detected | Median local command | Slowest command |
| --- | ---: | ---: | ---: |
| Existing plan from names and direct references | 8/10 | 2.87 s | 35.00 s |
| Closest name among observed files | 10/10 | 2.87 s | 35.00 s |
| Quickest observed file in the original three | 9/10 | 2.65 s | 35.00 s |
| Quickest of the first three observed name matches | 7/10 | 2.35 s | 5.41 s |

The last rule led to a useful failure in 4.98 seconds for retry counting,
down from 20.86. For a cached input it led to a pass in 5.41 seconds
while a file taking 35 seconds caught the mistake. It also missed a
signature change and duplicate designs. A quick pass can leave the
developer looking in the wrong place.

All 437 cases in the 15 candidate files passed before editing. We ran 17
distinct first commands across the faults, checking case identities against
that control. A hit means a previously passing case failed. These are familiar
tasks, and three gained specific regression tests after the original trial.
The request now includes the source path. The results cannot establish a
gain for an unfamiliar task.

The [saved-map command](../experiments/real_repository/README.md#can-i-use-a-map-i-already-have)
keeps the original suggestion. It can also show up to three observed matches
and the time each took in a supplied run. Across ten local pairs the median
lookup took 2.46 seconds without a recording and 2.36 with one. The database
stayed identical. Both Python recordings from [the same GitHub run](https://github.com/hcekne/anaxigraph-v2/actions/runs/52714511425)
gave the same ten lists. In a separate sample, both commands failed to
import the package from the checkout root and passed from the recorded
folder. A source edit invalidated the old report. Keep this comparison in
experiments and test on fresh requests before changing the default.

### Did the extra links help choose a test?

We [repeated the same 180 requests](evidence/edited-callers.json) immediately
before and after [following calls through packages](#what-if-callers-use-the-public-package-name).
Each pair used the same parent, task, edited paths and test targets. The two
versions read the external projects without running them. We could score
71 changes against an existing test file the developer later edited.

| Method | First choice changed among all 180 | First hits before → after | Hits within three before → after |
| --- | ---: | ---: | ---: |
| Test names | 0 | 30 → 30 | 42 → 42 |
| Current brief | 13 | 10 → 9 | 19 → 19 |
| Link to leading owner | 34 | 27 → 29 | 45 → 45 |
| Link to any likely owner | 46 | 26 → 30 | 44 → 42 |

The leading owner rule gained six first hits and lost four. Flask improved
from three to seven. HTTPX fell from 16 to 14. Click stayed at eight, with
one gain and one loss. A change to Click dependencies illustrates the cost
in the current brief. The edited test, `test_termui.py`, slipped to second
place behind `test_custom_classes.py`.

**Keep the link rules experimental.** Neither improved on name search for
the first pick across these projects. Matching an edited file also leaves
open whether it would catch a mistake. Compare on actual failures before
changing what developers see first.

### First check results

We [planted ten faults](../experiments/real_repository/first-check-cases.json) at `cab7960`.
The unmodified checkout passed all 1,605 tests. We froze the three rankings before planting
the faults and ran all 23 distinct first suggestions separately. A hit means a test failed
on the faulty code. A direct hit means it checked the requested behavior, judged by reading
the failures afterwards.

| First file suggested by | Hits | Direct hits | Hits within three files | Median time to run first file |
| --- | ---: | ---: | ---: | ---: |
| Current brief | 0/10 | 0/10 | 1/10 | 2.2 s |
| Test name search | 3/10 | 3/10 | 6/10 | 3.1 s |
| Search with observed test execution and reads | 5/10 | 4/10 | 6/10 | 8.9 s |

For a retry-counting bug, search led to a snow-ranking test. Observations moved the
workflow test from third to first. Four checks in that file failed for the expected reason.
For a missing pipeline, the first combined result reported only that a worker failed.
None of the shortlists found the test that detected incorrect token accounting.

Three faults escaped every file we tried. We then added tests for duplicate design descriptions,
a JavaScript call through a renamed import and the separate limit on a single file. Each
failed with its fault and passed after restoration. We checked duplicate design names
independently too. These new tests never contributed to the table.

**Decision.** Keep the [comparison in experiments](../experiments/real_repository/README.md#which-check-would-actually-catch-a-bug).
The recorded evidence helped choose a first file but the useful checks often took longer.
A follow-up that ran just the closest matching function in that file took a median 1.7 seconds
and caught only two faults. Drop that shortcut. Try showing a single behavior-specific check
alongside the wider file, and measure time to a correct diagnosis on new tasks.

The [per-case results](evidence/first-check.json) include the commands' local elapsed times
on a busy machine. We tested all suggested files and additional controls for each fault.
Other tests could also catch a fault. These authored examples do not establish human or
agent repair times, general ranking quality or permission to skip checks.

### Does knowing the line help?

A developer planning an edit often knows the exact line. We picked
[15 single-line reversions](../experiments/real_repository/line-check-cases.json) from
V2 history and recorded 1,144 passing unit tests at `944a783`. For each commit title,
we searched test names among functions that ran the file and then among functions that
ran that line. We froze both choices before changing any source. A hit means a previously
passing test failed when we restored just the earlier line.

| Candidate tests | Median functions to search | Hits | Median time to run first command |
| --- | ---: | ---: | ---: |
| Ran the file | 163 | 3/15 | 4.27 s |
| Ran the line | 39 | 4/15 | 3.73 s |

Both methods picked the same function eleven times. Of the four differences, one helped.
The line led to a test that caught an edit to one finding corrupting later results.
The file led to a passing test of how validation uses recorded consumers.

Separately, we ran groups of tests edited alongside the original changes. Fourteen
commits had such tests still present and twelve groups caught the reversion. We knew the
original commit and allowed multiple tests. This gives us examples to study. A developer
starting a new task lacks that information. The remaining three edits have no observed
failure here. One only changes whether an unchanged node is copied.

The [19 distinct first commands](evidence/line-check.json) include all parameter cases
and pytest startup on a busy local machine. Identical choices share a measurement.
Loading the reports with source fingerprints and worker checks took a median 0.48 seconds
versus 15.31 seconds including full graph construction. All three paired runs reproduced
the frozen suggestions. Timing excludes the initial recording and interpreting failures.

**Decision.** Keep the [line query](../experiments/real_repository/README.md#which-test-reached-the-line-i-plan-to-edit)
in experiments. One extra failure gives little reason to change the default. On fresh
work, use earlier changes to find tests written for the same behavior. Only use history
available before the request. Retain the wider file and every consumer obligation.

We investigated the three unexplained passes separately, keeping the scores above frozen.

- A [new indexing test](../tests/test_indexing.py) replaces JavaScript with binary data
  containing the same function text. It caught the original reversion. The file must
  retain a fingerprint, lose its symbols and incoming calls, and recover them when restored.
- [Pattern tests](../tests/test_pattern_decisions.py) caught deliberate changes accepting
  negative, oversized or non-integer ratings. A rating of four also slipped through a
  portable import when we relaxed the upper bound. Restoring only the historical rule
  for listing opportunities still passed because validation rejects the rating first.
- Recreating an unchanged node gave the same visible result. Leave the implementation
  free to reuse it or make a copy.

### What if the developer has already edited a test?

**Try the edited examples first, then keep checking.** Of the 29 saved V2 tasks
above, eight changed the package itself. Each also changed tests. We froze four
commands per change. The first two used the task and its starting checkout.
The [other two](../experiments/real_repository/README.md#what-should-i-run-after-editing-a-test)
could see the new test code. We ran the updated tests with the revised package
and again with the previous package in place. Each command had to collect the
same cases on both and pass with the revised package.

Seven paired replays met those rules. The table shows the [local results](evidence/edited-checks.json)
for those seven, including every parameter case. A hit means at least one
case failed against the earlier code.

| Information available | First command | Cases | Hits | Failing cases | Median with previous package | Median with revised package |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Before editing | First file in the brief | 41 | 0/7 | 0 | 5.2 s | 5.5 s |
| Before editing | First name match | 200 | 1/7 | 2 | 12.3 s | 12.5 s |
| After editing | All edited examples | 63 | 7/7 | 48 | 9.9 s | 10.2 s |
| After editing | Their full files | 273 | 7/7 | 48 | 22.3 s | 21.8 s |

The edited examples found exactly the same failures in these files. They finished
sooner on all seven changes, saving a median 11.4 seconds with the previous package
and 11.3 seconds with the revised one. The paired savings use individual comparisons.
Generating both commands took a median 1.3 seconds over eight changes. Cloning and
installation are separate costs. One campaign test needed an installed runtime in
each checkout. We repeated both sides with that setup and kept the initial errors
in the record.

The eighth change moved a helper. Importing it from the new location stopped
collection against the previous package. That is a compatibility problem. It gives
no evidence about which assertions catch a fault. In a separate diagnostic run we
changed that import to use the former helper. Both commands then caught 24 failures.

The [regression fixture](../experiments/real_repository/test_edited_checks.py) also
demonstrates a miss. The shorter command caught a changed parameter, while an
untouched consumer in the same file failed only in the wider run. Keep the proposal
in experiments. Try it during actual edits, measure time to the first useful failure
and through repair, and keep the full CI obligations.

### Do I need a second checkout to try the edited tests?

**One working folder was enough in all 15 replays.** The
[experiment](../experiments/real_repository/README.md#what-should-i-run-after-editing-a-test)
can read original test files from Git. For the [15 timed tasks](evidence/task-cycle.json)
we recreated each change on disk, alternating staged and unstaged changes.
Both methods proposed [the same commands](evidence/head-checks.json) for 57
edited definitions and 25 file selections. Neither changed Git status.
The median local time to suggest a command was 0.82 seconds with one folder
and 1.11 with two ready. The paired saving was 0.22 seconds, or 0.52 seconds
including creation of the extra local clone. The main benefit is simpler setup.

We then tried two more changes. We applied only the test edits first and
froze the suggestions. Times include the search and one pytest run through
exit. Both commands found the same failures on the previous code. All the
cases passed when repeated with the implementation in place.

| Change | Edited cases | Cases in their files | Failures | Edited tests first | Files first |
| --- | ---: | ---: | ---: | ---: | ---: |
| Time from task start | 13 | 24 | 13 | 4.46 s | 6.38 s |
| Identify the first failing case | 17 | 64 | 17 | 4.18 s | 13.92 s |

These tests directly exercised missing features. They tell us little about
unrelated breakage or time to repair. During development of the comparison
itself the suggested command exposed an incorrect assumption about a plain
folder in 3.02 seconds, including the search. The corrected test compared
two Git checkouts and passed on the next try. Keep measuring fresh changes.

### Can we reproduce the failure locally?

We used [the first failed job](evidence/failed-checks.json) from each of the
11 failed first attempts in the 100-push review. The [experiment](../experiments/real_repository/README.md#can-i-reproduce-a-failed-pytest-job-locally)
matched four pytest functions to their definitions at the failing commit.
It offered no pytest command for the five source budget failures, one formatting
failure or one coverage database error. Reading the jobs from GitHub gave the
same answers as the saved logs, including the run and attempt numbers.

We ran each function and its whole file twice, reversing order, in local clones
with Python 3.11 and the locked development dependencies. We repeated both
commands after each reviewed repair. The table counts cases per run on the
original commit. The last column compares local times for the two orders.

| Reported failure | Function cases | File cases | Same failing cases | Seconds saved by function |
| --- | ---: | ---: | ---: | ---: |
| Missing resource policy in a saved scenario | 4 | 27 | 4 | 4.62, 4.46 |
| Missing directory argument | 1 | 7 | 1 | 4.78, 4.27 |
| Dependency across a component boundary | 67 | 72 | 1 | 1.26, 2.58 |
| Process memory limit | 1 | 11 | 0 | 3.43, 2.56 |

The first three reproduced the CI failure names and reasons. Both commands
passed after each repair. The fourth job passed on retry in CI and passed
locally on unchanged source. The 28 local runs include that unresolved case.
They exclude CI instrumentation and environment setup.

For the three reproduced problems the shorter checks saved a median 4.36 seconds
before repair and 4.03 seconds afterwards. Generating both commands across all
11 jobs took a median 0.55 seconds locally or 2.28 seconds including GitHub.
If the developer already knew the file, adding the measured GitHub lookup cost
to the function run still came out ahead on five of six comparisons before repair.

We also cut the [eight trial logs](#when-can-someone-name-the-failing-test)
at the first recognized name. Each prefix produced the same command as the
complete log. This was an offline replay. We have yet to measure arrival during
a live job or how quickly a developer can fix the problem.

**Keep the command in experiments.** A [separate fixture](../experiments/real_repository/test_failed_checks.py)
fails in a second function unseen in the supplied report. Run the wider checks
even when the reported example passes. A local pass alone cannot explain a retry.

### When can an agent read the error?

GitHub has separate endpoints for [job and step logs](https://docs.github.com/en/rest/actions/workflow-jobs#download-step-logs-for-a-workflow-run-job).
In [one passing V2 build](https://github.com/hcekne/anaxigraph-v2/actions/runs/52638622656)
we requested the whole job log 15 times while the jobs were running.
All 15 requests returned 404. Both logs were available after completion.
One request that crossed the end of a job is excluded.

In a [separate manual trial](https://github.com/hcekne/anaxigraph-v2/actions/runs/52639291529)
we printed a [GitHub error annotation](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#setting-an-error-message),
made a pytest assertion fail immediately and let a second test run for 43 seconds.
An independent step then waited 55 seconds. We sampled both logs and the
[annotation list](https://docs.github.com/en/rest/checks/runs#list-check-run-annotations).

| When we checked | Standard job log | Failed step log | Annotation |
| --- | --- | --- | --- |
| Test step running, five samples | Missing | Missing | Missing |
| Next step running, six samples | Missing | Available | Missing |
| After the job, one sample | Available | Available | Available |

We [recorded the responses](evidence/live-job-feedback.json) and ran the command
from the preview in a ready local environment. The reader took 2.95 seconds
to suggest the test. The local failure took 0.91 seconds and matched the
runner assertion. The job finished about 45 seconds later. Looking up the
entire log after the failure gave the same command.

**Use the preview when substantial work follows a failed step.** The 55-second
wait was deliberate. Replaying the earlier 11 failed jobs and eight planted
failures produced the same commands as their complete logs, including seven
without a pytest suggestion. In those 19 jobs the remaining time after the
step was only one to five seconds. V2's test suites share one step, so this
API cannot yet reproduce the early feedback of someone watching that step.
Check static failures separately because those steps finish before testing.
These observations apply to the sampled jobs and API. They give no timing
guarantee for other workflows.

### Can earlier edits point to a useful first test?

**History helped find where to add a regression test. We have little evidence it would
have found the problem before anyone wrote that test.** For example, earlier edits
pointed to `tests/test_test_selection.py` for a file appearing or disappearing. Its
two failing checks for the old behavior were both new.

We took [40 changes](evidence/test-history.json) through `82b20b1` in first-parent
order, excluding merges and the 15 line examples. Each changed an existing Python
file under `src/anaxigraph`. At each parent revision, we gave the brief and name
search the eventual commit title. The [history experiment](../experiments/real_repository/README.md#can-earlier-commits-suggest-a-test)
also knew which existing source files would change. That is extra information a
developer may have after finding the owner. We saved all rankings before scoring.

Of those changes, 32 modified existing test files, three only added tests and five
did neither. We counted a match if a suggestion named any existing test file the
developer then modified. We also reran the comparison excluding the 12 changes to
`tests/test_test_selection.py` after noticing it accounted for 11 of 14 first
matches from history.

| Ordering | First match out of 32 | Within three out of 32 | First match in the other 20 |
| --- | ---: | ---: | ---: |
| Current brief | 1 | 5 | 1 |
| Test name search | 9 | 14 | 6 |
| Most earlier edits together | 14 | 22 | 3 |
| Same three name matches ordered by earlier edits | 10 | 14 | 5 |

For the eight most recent changes with modified tests, we ran each distinct first
suggestion and every modified test file separately. For each we ran the original
checkout, the updated checkout and then the updated tests with the entire previous
`src/anaxigraph` package restored. Across 90 local runs, both clean versions passed.
The latter two runs per file had identical test names, 758 cases each in total.

| First file | Changes where the updated file failed on the old package | Median local run on old package |
| --- | ---: | ---: |
| Current brief | 0/8 | 4.98 s for seven suggestions, one absent |
| Test name search | 2/8 | 4.50 s |
| Most earlier edits together | 4/8 | 51.27 s |
| Name matches reordered | 3/8 | 4.72 s |

Eight of 15 modified files failed on the old package across six changes. All 15
unchanged suggestions passed. Of 55 failing cases, 25 had new names. The others
could have new assertions or fixtures. Times include pytest startup on a busy machine
and exclude ranking, diagnosis and repair.

**Decision.** Keep history optional in experiments. All four failures it found first
came from the same slow file. Reordering search gained three first matches and lost
two across the 32 changes. First reduce the cost of that file while preserving all
its checks. Then compare on fresh tasks with tests available before the edit.

### Can we make that file faster?

The [selection tests](../tests/test_test_selection.py) run a sample shop once. They
used to process the same coverage and file-read reports again for each copy of the
shop. We prepared one copy with both reports and one with coverage alone. Each test
gets its own writable copy of whichever it needs. Tests of recording itself still
process their inputs afresh.

| Python | Ran first | Original | Shared setup | Time saved |
| --- | --- | ---: | ---: | ---: |
| 3.11 | Original | 46.50 s | 31.59 s | 14.91 s |
| 3.12 | Shared setup | 39.71 s | 33.74 s | 5.97 s |
| 3.11 | Shared setup | 43.67 s | 31.80 s | 11.87 s |
| 3.12 | Original | 53.04 s | 45.47 s | 7.57 s |

The [four local pairs](evidence/selection-setup.json) saved **9.7 seconds at the
median**. All 86 cases passed in every run, including two more with the order of
tests reversed. In those two runs we counted calls to process the original reports.
They fell from 79 to three, including a test that directly exercises recording.
Both setups also made 19 calls with separately supplied reports. We checked the
copies had separate records, databases and sample source and test files. The two
templates retained their original contents.

Disabling the safeguard for newly appearing files caused the same two failures
under both setups. Ignoring cached reads lost the cash fees test in both. Restoring
the selector made the five checks in each trial pass again.

**Decision.** Keep the faster setup. When a suggested test takes too long, inspect
repeated preparation before dropping checks. Try sharing only the unchanged inputs,
then rerun in a different order and with known failures. These local timings cannot
tell us how much sooner CI finishes.

### Can portable review tests share their setup?

The [portable review tests](../tests/test_portable_context.py) change one input
at a time to see which saved reviews are still valid. Eighteen cases started
from the same two projects. Prepare each once, copy the source and exported
record for each case, then run the import in a fresh database. The Git clone
and custom evidence tests still build their own projects.

| Python | Ran first | Original | Shared setup | Time saved |
| --- | --- | ---: | ---: | ---: |
| 3.11 | Original | 60.44 s | 36.35 s | 24.09 s |
| 3.12 | Shared setup | 61.47 s | 33.46 s | 28.01 s |
| 3.11 | Shared setup | 61.83 s | 31.98 s | 29.85 s |
| 3.12 | Original | 61.33 s | 33.70 s | 27.63 s |

All 23 cases passed in the [four local pairs](evidence/portable-setup.json),
saving **27.8 seconds at the median**. Both setups also passed with the order
reversed. Initial builds fell from 23 to seven, reducing simulated provider
calls during setup from 108 to 33. The 21 ordinary copies had
distinct source files, records and databases. Two other cases used Git clones.
Clearing the analyses in one copy made only that case fail. Both shared
projects kept their original contents. Repeating a compatible Python review
now checks the exact reuse count and fails on any new provider call.

**Decision.** Keep this setup. Track the file on GitHub separately. On ten
earlier pushes its recorded time was a median 9.8 seconds on Python 3.11
and 12.4 seconds on 3.12. Those times exclude pytest startup. The local
speedup cannot predict how much sooner the entire pipeline will finish.
The [first hosted run](https://github.com/hcekne/anaxigraph-v2/actions/runs/52615815058)
recorded 3.9 and 7.3 seconds respectively, with 1,186 unit tests on each version.

### Can repeated test launches cost less?

On five consecutive pushes through `c581295`, [child recording](../tests/test_child_recording.py)
was the slowest of 73 unit test files in all ten jobs. Its median recorded time was 20.9
seconds. These tests start pytest in sample projects to verify that a process reading a
setting can affect multiple callers, even if one uses a cached answer.

We kept each process and each test. For the nested pytest commands only, we disabled
automatic discovery of third-party plugins and explicitly loaded the coverage and read
recorders for the observations. The parallel case also loads xdist and runs two workers.
The suite that tests AnaxiGraph keeps its usual plugins.

| Python | Ran first | Original | Explicit plugins | Time saved |
| --- | --- | ---: | ---: | ---: |
| 3.11 | Original | 58.54 s | 52.57 s | 5.98 s |
| 3.12 | Explicit plugins | 69.13 s | 54.26 s | 14.88 s |
| 3.11 | Explicit plugins | 64.37 s | 54.65 s | 9.72 s |
| 3.12 | Original | 63.16 s | 53.05 s | 10.11 s |

All [four local pairs](evidence/child-recording.json) finished sooner, saving **9.9 seconds
at the median** including startup. The same 35 tests passed in every run. The 22 recordings
and seven runs against deliberately broken projects produced identical outcomes,
including 16 expected failures. All 32 saved test records matched within each pair after
excluding elapsed times, run IDs and interpreter paths. Removing each required plugin
in turn broke the relevant test. Restoring it made that test pass.

**Decision.** Keep the change in this fixture. Other projects may rely on plugins they
load implicitly. Require matching observations and a working failure case before applying
the same idea elsewhere. Check the hosted file time and last required job separately.

On the [next push](https://github.com/hcekne/anaxigraph-v2/actions/runs/52626371817)
the file took 16.7 and 20.6 seconds. It was still the slowest file, accounting for
8.3% of recorded test time in both jobs. On the three preceding pushes its share
ranged from 9.2% to 10.8%. The full wait was 308 seconds. This single follow-up
cannot distinguish the effect of the change from variation between runners.

### Do fewer plugins help every sample project?

In [six later pushes](evidence/nested-pytest.json), the median wait for all
required jobs was 218 seconds. The unit suite was last in four. Replaying the
finish times with a 15-second target required earlier unit results in all six
and an earlier simulation result in two. We tried the same plugin change on
three files that start pytest inside sample applications.

Each local run exercised 21 outer tests including the serial and parallel
recordings, documentation checks and delivery to 202 consumers. The 14 nested
commands reported the same 285 cases and seven intended failures. All 20
saved record copies matched within each pair after excluding run IDs, times
and interpreter paths. Only the nested commands changed.

| Python | First run | Automatic discovery | Explicit plugins | Earlier first failure |
| --- | --- | ---: | ---: | ---: |
| 3.11 | Automatic | 30.69 s | 31.05 s | −2.76 s |
| 3.12 | Explicit | 27.58 s | 28.50 s | −1.52 s |
| 3.11 | Explicit | 26.06 s | 21.95 s | 0.99 s |
| 3.12 | Automatic | 25.76 s | 24.45 s | 0.80 s |

The nested commands finished sooner in every pair, saving a median 2.61
seconds. The outer process saved a median 0.48 seconds. The first intended
failure returned 0.36 seconds later at the median. Both measures reversed
direction between pairs. The final trial overlapped another local check.

**Decision.** Keep explicit plugins for isolation. An unrelated plugin that
raised an error on import interrupted the original sample. The revised sample
passed. Removing coverage, the reads recorder or xdist still broke the
relevant check. The measurements do not establish a shorter wait in CI.

### When tests may be skipped

First reproduce the [missing guide failure](agent-workflows-and-ci-2026-12-28.md#reproduce-the-missed-test).
Extend [documentation consumers](../tests/test_documentation_consumers.py),
[test selection](../tests/test_test_selection.py) and [child recording](../tests/test_child_recording.py).

| Fault or control | Required observation |
| --- | --- |
| Add or remove a guide whose existence controls a link, without opening the file | The prediction includes the failing navigation test, even if this requires a full run. |
| Edit a file read as data, list a directory, or launch a helper that reads a setting | Retain direct readers, consumers of shared results and affected subprocess tests. |
| Add unrelated prose | No false claim of a new failure. Report any extra work caused by a conservative fallback. |
| Change authorization, shared fixtures, lockfiles, schemas, build inputs or the test workflow | Include affected consumers. Use full verification when scope cannot be established. |
| Supply a stale record, interrupted run, mismatched results or a missing worker | Reject unsupported evidence or widen the checks. Never award a verified comparison. |

Compare conservative fallback with optional file tracing in the caller's test environment.
Measure its overhead and include a platform with no tracer. Test additions and removals
separately. Preserve existing checks wherever observations are incomplete.

Before enabling a narrower run, require all three sources of evidence.

1. Historical replay retains every known required test, including consumers.
2. [Planted faults](../experiments/real_repository/plant_faults.py) fail under the full suite
   and leave no newly failing file outside the prediction. Count faults that fail to trigger
   a test separately as coverage gaps.
3. At least **30 distinct pull requests** with predictions narrower than the full suite have
   [complete, source-bound comparisons](usage.md#compare-a-prediction-with-a-full-pull-request-test-run)
   and zero misses under the rule being evaluated. Count each request once. Exclude pushes,
   reruns as extra samples, incomplete reports and full picks. Separate runs with no new
   failures from those where the prediction actually caught a failure.

Keep full main and nightly runs. On a miss, revert to full verification, retain the failing
case, fix the cause and requalify the rule. A green comparison never cancels another required
job, deployment check or consumer obligation.

### Can all files appear while the failing test is missing?

Yes. In the [four-case CLI replay](evidence/suite-completeness.json),
`test_b.py` checked two calculations. After we broke one calculation,
pytest could still report a pass in every file by running only the other
case in `test_b.py`. The whole suite failed.

| Follow-up invocation | Exit | Comparison at `840bc54` | With case fingerprints and filter reports |
| --- | --- | --- | --- |
| Exclude the failing case with `-k` | 0 | Source-bound | Incomplete |
| Name just the passing case in that file | 0 | Source-bound | Incomplete |
| Skip the failing case at runtime | 0 | Source-bound | Incomplete |
| Deselect the passing case and keep the failure | 1 | Source-bound | Incomplete, failure visible |
| Run the whole suite | 1 | Source-bound | Source-bound, failure visible |

Python 3.11 and 3.12 gave the same result with one process and with two
xdist workers. The partial reports all named the same three files. The new
comparison identified `test_b.py` in all 16 partial runs. The serial selection
caught the failure whenever it ran. The parallel prediction already required
every file, so it earned no credit for catching the failure.

We also tried to replace the passing record before breaking the calculation.
Using `-k`, naming one case, skipping that case or leaving the file off the
command all produced a verified record that missed the failure in serial
pytest. On each Python version all four replacement attempts now preserve the
previous record, which picks the failing file. A clean runner has no previous
inventory to check for omitted directories. Review the suite command too.

Keep [failure and replacement checks](../tests/test_test_selection.py)
for both missing and substituted cases. A genuinely additional passing case
must still allow a complete comparison. Keep the full suite for older
recordings and for skipped cases. These repetitions of one defect add no
qualifying pull requests.

### Did we read the coverage file we verified?

At `bd34177`, `record-tests` checked the contents of `report#2` and then
read coverage from `report`. SQLite treated part of the filename as
instructions. The older file linked `increment` to `test_a.py`. The new
one linked it to `test_b.py`. Breaking `increment` failed only `test_b.py`.

The [CLI replay](evidence/coverage-paths.json) on Python 3.11 and 3.12
missed that failure for three of four filenames on each version. A space
worked. A hash, a question mark and a literal `%20` each redirected the read.
Using the full path with those characters escaped picked the failing test
in all four cases. Substituting the old contents still failed verification
and preserved the saved record. Both database files remained intact.

An affected record can already say `verified`. If the coverage path contained
one of those characters, regenerate the record from the original checkout
and reports with the fixed command, or record a fresh full run. Keep the
[filename tests](../tests/test_test_selection.py) and the full CI suite.
These local examples add no pull request samples.

### Can a workflow call hide a failing test?

Yes. A quoted `'uses'` key in `ci.yml` hid a call to `shared.yml`, which called
`unit.yml`. The old text search also treated a comment about `deploy.yml` as
a real call. This reversed the recommendation in both directions.

In a [local replay](evidence/reusable-workflows.json) on Python 3.11 and 3.12,
two pytest files checked a greeting and a separate calculation. The driver
supplied `GREETING` from the unit job. Each version started with a passing,
verified recording. We kept that record unchanged and compared both selectors
with fresh full runs tied to the edited files.

| Only change from the recording | Prediction at `825710b` | Reading YAML jobs | Full run |
| --- | --- | --- | --- |
| Set `GREETING` to `oops` in `unit.yml` | Neither file | Both files | Greeting failed |
| Change the command in `deploy.yml` mentioned in a comment | Both files | Neither file | Both passed |

Restoring `hello` fixed the failure in one edit. The plan and the test command
agreed in both cases. This simulated the job environment locally. It provides
no pull request sample or estimate of time saved on a hosted runner.

Keep the [recorded suite cases](../tests/test_test_selection.py) for plain,
quoted, spaced and folded calls. Read every job even past the CI review display
limit. [Incomplete chains](../tests/test_ci_evidence.py) leave every workflow
in scope. Keep required CI checks and full runs.

### File presence trial

On 29 December the [navigation regression test](../tests/test_documentation_consumers.py)
reproduced two misses. Adding a draft or removing a published guide broke navigation without
the test opening either file. Both comparisons now request the full suite. Adding unrelated
prose also requests the full suite and reports zero failures. Editing existing unread prose
remains local. A child process checking for a flag file also keeps both clients of its cached result.

The [70-change replay](evidence/presence-selection-2026-12-29.json) used Python 3.12 and the same verified
73-file record on both versions. Full selections rose from 14 to 31. Mean estimated test
time rose from 91.7% to 93.6% of the suite and the median from 97.15% to 97.9%. These
are predictions using a single recorded checkout. The replay cannot detect an unobserved
lookup or substitute for the 30 pull requests.

Linux file tracing saw both the existing and missing guide. On this six-test fixture it added
0.73 seconds at the median over six paired runs. The raw trace does not say which pytest
test made each lookup. Keep the portable fallback. Before narrowing it, test whether a
cheaper observation can attribute missing paths to tests, cached readers and child processes.
The same regression tests must pass on machines without a tracer.

### When a test file also serves other tests

A production module called `test_selection.py` can look like a pytest file. A real test
module can also supply a helper to another test. The original selector treated the filename
as enough evidence to stop looking for tests that executed it.

The [recorded examples](../tests/test_test_roles.py) changed a shared limit and then
compared the prediction with failures in a full run. In the first example both callers
failed, yet the old prediction listed only the library. In two further examples a direct
edit to a helper missed a caller that loaded it dynamically. One helper lived in a file
that pytest had collected. The other had a name ending in `_test.py`.

**Keep recorded callers alongside the filename candidate.** The first six examples retain
the failing tests, including the three that failed the old rule. The independent test
stays out of the prediction. A candidate file can still appear even if pytest would
collect nothing from it. That conservative choice also keeps newly added tests.

Using the [verified Python 3.12 record](https://github.com/hcekne/anaxigraph-v2/actions/runs/52596649725)
at `0868980`, we replayed the same 70 recent changes in both selectors. Every selected
file list matched. Both versions requested all tests for 46 changes. The median share
of recorded time was 100%. Simulated edits to V2's own `test_selection.py`,
`test_record.py` and `test_run.py` also produced identical lists. Other rules already
kept those callers. The historical replay alone would have missed all three regressions.

We then tested a helper in a `tests` directory, a setting it reads and keeps at import,
and a value imported by a `conftest.py` file. In the first two cases the selector missed
a dynamic caller. In the third it recommended running nothing while two tests failed.
Follow static imports and keep the tests that executed each helper along the way.
A fixture's directory gives us a starting set of tests. Recorded callers outside the
directory still count.

We used one verified recording of the healthy project and a separate copy for every
fault. Each copy ran the full fixture suite and we compared the failing files with the
prediction. The original selector missed callers in six of nine examples. The filename
fix at `cef594c` missed three. The combined fix kept every failing file and left the
unrelated tests out. The same 70 historical selections and three V2 examples were
unchanged. Sharing the initial recording cut local setup and test time from about 26 to
15 seconds in one trial. Each fault still gets its own full run.

### Can reporting a failure hide another test?

We tried printing the name of a failing test during CI. With a pytest hook that ran
for every test, coverage credited every test with running the reporter. A test that
checked a file's size without opening it used to run on every change. Now it looked
as though its only input was the reporter. Editing the file broke the test and the
prediction missed it. A shared fixture produced the same mistake.

The [five small projects](../tests/test_test_roles.py) each run all three tests before
and after one edit. The old rule missed four failing files. The revised rule kept all
five. In the four file-size examples it still left out an unrelated billing test.
In the fifth example one test read a Python file as text while another imported it
dynamically. Coverage missed the import. A change to loaded but unmeasured code
now requires the whole suite, including the unrelated billing test.

We [replayed four verified unit recordings](evidence/test-hook-inputs.json) from CI.
Each had 74 test files, including a passing test with no visible project input.
For each of 350 Python files we simulated a body edit and a change at import.

| Plugin enabled compared with disabled | Earlier selection | Revised selection |
| --- | --- | --- |
| Hook that runs for every test | Dropped the passing test on 692 of 700 edits | Kept it on all 700 |
| Hook that runs on exceptions | Editing the reporter selected 16 files | Editing it selected all 74 |

Across all 2,800 predictions the revision only added tests. Within each pair the
revised lists matched except on the two edits to the plugin itself. These are
predictions on a fixed graph. We also edited the reporter message and refreshed
the checkout to check the result. The local projects demonstrate actual failures.

**Keep the wider checks.** Counting a module with a recognized hook or fixture as
setup can include extra tests when ordinary helpers share that module. Unrecognized
aliases and indirect calls can still hide an input. Continue running every test in CI.

### How much of the test suite does this checkout need?

**Look at the accumulated changes as well as the next edit.** On V2 at
`ef67fab` we [compared five recordings](evidence/reach-state.json) against
the same checkout. The new `current_checkout` summary in
[preparation and plan assessment](usage.md#tests-for-a-change) agreed with
the full selector on each. A verified recording can still be old.

| Unit recording | Inputs that differed | Share common to any edit | Selection for this checkout |
| --- | ---: | ---: | --- |
| November, Python 3.11 | 187 | 78.1% | All, including a change to CI setup |
| Previous commit, Python 3.11 | 6 | 50.1% | All, including a new file whose existence a test could check |
| Previous commit, Python 3.12 | 6 | 45.4% | All for the same reason |
| Same commit, Python 3.11 | 0 | 48.6% | No changed inputs |
| Same commit, Python 3.12 | 0 | 48.3% | No changed inputs |

We also changed the checkout itself and compared the CLI plan, brief and test
selection using the matching 3.11 record. Editing the body of a function in
`application/selection.py` selected 38 files and 68.5% of measured time.
Adding a module name instead selected 73 files and 96.4%. Adding a workflow
edit required all 88 files. The wider selection included 14 additional test
paths without timings in the 74-file record. Shares cannot price those paths.
The summary added a median 16 ms per comparison of five files on an existing map.

We found a separate underestimate. A shop test reads a price table built by
a function during import. With equal file costs the plan predicted six of
29 test files for an edit to that function. A real edit selected seven.
The estimate now includes the consumer. Across 26 simulated changes to
modules whose bodies ran outside tests, six estimates increased. All 26
matched the unchanged selector using a map built with the recording's
Python minor version. Reading the same source with a different Python
version can affect this comparison. The [parser switch trial](#can-i-reopen-the-map-with-another-python-version)
checked saved maps in both directions.

An unverified record can no longer promise a narrower plan, and missing time
gives an unknown share. These are predictions. Keep the full CI runs.

## Make a rebuild safe and the next change cheaper

Use the [architecture discovery exercises](../experiments/architecture_quality/README.md)
and [boundary checks](../experiments/real_repository/walls.py). Revisit the
[worker settings experiment](agent-workflows-and-ci-2026-12-28.md#try-moving-the-settings-then-break-one-rule).
Separating settings from process launch reduced the files selected on every change from 33
to 13. On 64 comparable edits the median estimated share stayed at 96.2%. Look for where the
design helps in practice.

1. Record examples through the public operation before moving code. Preserve values, error
   behavior, writes and retry effects. For worker settings, invalid effort must fail before
   any provider launches. Use the [existing test](../tests/test_workflow_limits.py).
2. Compare the current design with a smaller alternative. For a substantial rebuild, keep
   Fresh Eyes blind to source and retain all three alternatives. Evaluate feasible alternatives
   separately against actual consumers. Feed identical inputs to old and new implementations
   using isolated data. Never repeat a production write for comparison.
3. Change a private implementation, then change a shared contract. The first should stay local
   where evidence supports it. The second must reach consumers, including old clients and
   persisted records. Test both forms during a staged migration. Deliberately break an error
   path and duplicate a write to prove the checks notice.
4. Give the next developer an unseen follow-up request. Compare time, repairs, files and
   components touched, private dependencies added and verification work against the unchanged
   design. Reject a simpler-looking structure if it loses behavior or moves complexity into
   every caller. Report the up-front migration cost alongside later gains.

### Can one settings change stay local?

A malformed provider choice such as `{"provider": []}` produced a traceback in the CLI
and HTTP 500 on the dashboard. Passing `false` or `[]` to the Python configuration method
replaced saved settings with defaults. The [new checks](../tests/test_workflow_limits.py)
require invalid choices to leave settings intact, including fallback and reviewer choices.
The CLI now reports an input error and the dashboard returns HTTP 400. We exercised both
against the same settings file and checked the bytes after each rejection.

We first moved the settings code without changing its decisions. On two disposable
checkouts at `14bb9e1`, we recorded the same 1,144 passing tests on Python 3.12.15.
The new module also passed the automatically generated dependency check. We replayed
the latest 70 first-parent changes touching the recorded folders, excluding six that
changed the files we moved code between. We used the same [hosted durations](https://github.com/hcekne/anaxigraph-v2/actions/runs/52585208724)
for both sets of 73 files.

| What the recording shows | Original layout | Settings separated |
| --- | ---: | ---: |
| Test files executing code in the process launcher | 24 | 2 |
| Test files selected on every edit | 33 | 13 |
| Their share of recorded test time | 78.8% | 41.4% |
| Mean predicted share across 64 edits | 96.9% | 92.0% |
| Median predicted share | 100% | 100% |

[Eleven edits](evidence/worker-settings.json) selected less work, 53 were unchanged
and none selected more. Both layouts kept every observed reader or caller checked in
the replay. The full suite was still required for 40 edits. A smaller set of tests
that always run leaves many other reasons to run everything.

We then applied the input fixes to both layouts. One kept the rules with the process
launcher. The other placed them in [worker_config.py](../src/anaxigraph/workflows/worker_config.py).
Both retained the same answers to 17 earlier examples covering saved settings, model
selection, rejected inputs and recovery. We checked the seven malformed cases separately.
An explicit model still bypasses local profile lookup. No live provider was used.

Each layout wrote settings once for one accepted change. Reads and four rejected edits
added no writes. In the separate layout we deliberately repeated a write and detected the
second file replacement. We also doubled a simulated provider call. The
[recovery test](../tests/test_workflows.py) saw two and three attempts where it expected
one and two. Allowing unsupported effort failed the existing pre-launch check.
Each check passed after restoration.

**Decision.** Keep settings separate. The comparison cost nine additional lines for
the separate module. The final implementation adds 11 production lines to V2, including
the input fixes. It lets the scheduler and launcher use the same rules without making
a settings check execute code in the process launcher. These estimates concern unit
test selection. CI still runs every check. The trial used one developer, and gives no
measure of an independent developer’s time to implement a new requirement.

We rechecked the [final hosted recording](https://github.com/hcekne/anaxigraph-v2/actions/runs/52590519204)
against the [earlier hosted recording](https://github.com/hcekne/anaxigraph-v2/actions/runs/52585208724)
using the same 64 edits and time weights. The final code includes additional regression
tests. The dashboard test now reads worker settings too. Nine edits selected less work,
55 stayed the same and none selected more. The mean fell from 97.0% to 92.6%. The
median was still 100%, with the same 13 files selected on every edit in the new layout.

### Can the architecture experiment accept broken code?

Yes. At `6d3c9c8` replacing multiplication with addition in a generated
application still qualified. A failing smoke test and unsafe selection rules
on both tracks also qualified. All four edits kept the file size and
timestamp. Removing the cached Python files exposed every failure.

We [replayed those edits](evidence/evaluator-cache.json) on Python 3.11 and
3.12. Each check still starts a separate interpreter. The generated projects
use the standard library, so workers skip installed packages and ignore
inherited Python settings such as `PYTHONOPTIMIZE` that can disable assertions.
Workers disable automatic bytecode writes. If a cache directory or symlink
exists, the interpreter reads from a separate cache prepared with standard
libraries alone. All four failures surfaced with the old cache still present.

Always preparing the private cache added a median 0.89 seconds in eight local
comparisons. Checking only for local cache directories saved 0.60 seconds in
another eight but missed a stale policy imported through a linked directory.
The [linked policy test](../experiments/architecture_quality/test_discovery.py)
rejects that shortcut.

The final eight pairs agreed across 128 task results, 416 candidate test
commands and 1,476 selector cases per version, including the failures expected
from deliberately coupled code. The generated patches and carried state
matched. Five pairs finished sooner, with a median saving of 0.19 seconds
and a range from 1.53 seconds slower to 1.93 seconds faster. CPU time fell
in all eight by a median 0.56 seconds. These overlapping local runs used
fresh synthetic projects on a shared machine. Keep the change for the
failures it catches. We have no evidence yet of shorter hosted builds.

### Can a check approve the previous version?

Yes. The feature-drift collector [approved a broken function](evidence/candidate-checks.json)
on Python 3.11 and 3.12. We compiled a working version, replaced `+ 1`
with `+ 2` and preserved the timestamp. A hidden acceptance test also
passed. Changing a selection policy from all tests to none still selected
every test. Renaming a test and breaking its assertion still ran the
old passing test.

The [revised checks](../experiments/feature_drift/metrics.py) read the
current code in all five cases on both versions. They reported the failing
suite and withheld the report before attempting to plant further faults.
The old cache files stayed byte-identical. Replays with cached code
present took 18.7 and 21.1 seconds, up from 10.3 and 10.2 seconds for the
misleading results. These are single local trials with different outcomes.

Fresh sample projects can still use cached interpreter dependencies.
Loading just the coverage plugin in these fixtures saved a median 0.79
seconds across six paired runs of collection, coverage and a deliberately
broken assertion. We then ran the Git-backed repair test and the CLI
report test together in both orders of the comparison on each Python.
All four pairs finished sooner, saving 6.04 to 10.68 seconds, with a
median of 7.68. Each replay caught the consumer gap, qualified its repair
and checked the saved report. Real candidates keep their usual plugins.
We have no estimate of the overall hosted saving.

## Design CI/CD for new projects and verify delivery

Start with a repository that has tests and a build but no workflow. Then try a project with
separate components that share a schema. Use the project's declared commands. If a release
target or test command is missing, surface the decision and leave that action unconfigured.

| Capability to exercise | Positive case | Failure the experiment must catch |
| --- | --- | --- |
| Generate a first pipeline | A fresh checkout installs locked dependencies, runs fast checks and all required tests, builds and exercises the artifact. A second generation preserves local edits. | A missing command, zero tests collected or a failing required job produces no success claim. Untrusted changes get no publishing credentials. |
| Divide work across runners | Balance by historical duration and reconcile every expected test and worker result. Measure the last finisher and total cost. | A missing, duplicated or cancelled group prevents a complete result. Do not cancel a deployment in progress as if it were an obsolete test run. |
| Avoid duplicate builds and tests | Reuse evidence only from a trusted successful run matching all relevant inputs. Keep the original result traceable. | Change the source, test list, build recipe, dependencies, runtime, configuration or policy independently. An unknown input, later failure or untrusted result forces fresh work. |
| Deliver the tested build | Promote the exact tested bytes. Check the installed version or live deployment and exercise one visible behavior. | A wrong artifact, an old healthy instance or a stale package listing cannot confirm delivery. Retry verification without repeating a successful upload. |
| Recover from a failed rollout | In a disposable environment restore the previous verified version, replay pending work and check data consistency. | A changed schema, lost event or irreversible write prevents a claim that reverting code alone restored service. |

Build on the [artifact tests](../tests/test_release_artifacts.py), [delivery simulations](../tests/test_drift_benchmark.py)
and [failure cases](../tests/test_drift_adversarial.py). Exercise generated files end to end.
Test publication with a temporary destination. A simulated deployment qualifies the test
harness. Report real publication and live behavior separately.

### First pipeline trial

The [starter](../experiments/real_repository/README.md#how-can-i-add-a-first-pipeline)
takes a Python version and an installed command to exercise. It reads package, test and
workflow declarations and returns a proposed patch. If the project lacks a build, a
declared pytest suite or the selected command, it asks for the missing input.
An existing workflow stays untouched. A new job uses read-only repository permissions,
turns off checkout credential persistence and has no publishing step.

We tried the patch in fresh local clones of a small invoice CLI. On Linux with Python
3.12.15 and uv 0.13.5, all five shell steps passed. The last step installed the wheel in
a separate environment, checked its distribution and command from outside the repository
and checked that its bytes stayed the same. Applying the patch again after a local edit
failed without overwriting the edit. Reversing the unchanged patch removed the file.

| Step that stopped the job | What we deliberately broke |
| --- | --- |
| Install | The lockfile was stale. |
| Lint | A Python file had an unused import. |
| Test | One assertion failed, no tests were collected, the test file was missing, or the only test was skipped. |
| Build | The backend refused to build the wheel. |
| Install and exercise the wheel | Two wheels were present, the package lacked the selected command, the command printed an old version, or the wheel changed during that check. |

All [eleven failure cases](evidence/first-pipeline.json) stopped before the artifact
upload. Two initial attempts stopped at lint because of fixture formatting. After
correcting those fixtures, we verified the intended packaging and version failures.

The identical workflow then ran on a temporary branch containing only the invoice
project. The [passing push](https://github.com/hcekne/anaxigraph-v2/actions/runs/52592407344)
took 19 seconds from run creation to job completion. The downloaded archive matched
GitHub's digest and contained one wheel. Its SHA-256 matched the runner's value before
and after the installed command ran. Changing only the expected invoice total from 5 to 6
[failed the job](https://github.com/hcekne/anaxigraph-v2/actions/runs/52592534489) in
20 seconds. GitHub skipped the build, installation and upload. No artifact was retained.

**Decision.** Keep this in experiments. The hosted trial covers a push to one tiny
project. Required branch checks, pull requests and deployment remain untested.
Confirm runtime versions and triggers before adoption.

### Did both components run?

A store and a receipt generator shared an invoice amount field in one Python distribution.
Each had a test directory in `testpaths`. In the original workflow, skipping all the
receipt tests still let the store test turn the build green.

The [revised proposal](../experiments/real_repository/ci_starter.py) runs pytest once and
requests file paths in its JUnit report. Each declared path needs a passing test. It
also compares the current list with the one reviewed in the workflow. A developer who
removes a suite from the configuration has to review the workflow too.

| What we changed in a fresh clone | Original workflow | Revised workflow |
| --- | --- | --- |
| Both tests passed | Built and checked the wheel | Built and checked the wheel |
| Deleted or emptied the receipt test, or skipped every test in either directory | Passed all four cases | Named the directory with no passing test in all four |
| Removed, added or renamed a test directory in the configuration | Passed all three cases | Required review in all three |
| Expected the wrong receipt total | Receipt test failed | Receipt test failed |
| Renamed the shared field | Both tests failed | Both tests failed |

All [nine faults](evidence/consumer-pipeline.json) stopped before packaging. All twelve
single-directory cases retained their original outcomes. On GitHub the
[healthy pair](https://github.com/hcekne/anaxigraph-v2/actions/runs/52594663793) produced
one wheel with the tested digest. With [only the receipt test skipped](https://github.com/hcekne/anaxigraph-v2/actions/runs/52594742438),
pytest reported one pass and one skip. The workflow failed at the test step and retained
no package. Each push took 16 seconds from run creation to job completion.

**Decision.** Keep the per-directory check in the experiment. A directory with one passing
test can still lose a different test. Separately packaged consumers, changing schemas across
versions and safe reuse of a previous build need their own trials.

### Did the critical test itself pass?

The [invoice replay](evidence/required-cases.json) printed `8.0` where the
receipt promised `8.00`. One test checked the word `Subtotal` and passed.
Filtering out the other test left two passing directories and a broken wheel.
Running the excluded test directly reproduced the failure.

The [first workflow experiment](../experiments/real_repository/README.md#does-the-receipt-still-show-two-decimal-places)
now accepts `--require-test` for each essential case. It checks the JUnit
report already produced by the full command. Omitting the option generated
the same patch as `2a5217b` in this example.

| Local replay | Directory checks | Also require the discount and total cases |
| --- | --- | --- |
| Correct receipt | Wheel passed | Wheel passed |
| Wrong precision, all tests run | Assertion failed | Assertion failed |
| Filter, skip or remove the total check | All three wheels passed | Stopped before building all three |
| Substitute the same name in a different file or class | Both wheels passed | Stopped before building both |

We then installed a wheel with two versions of a receipt app. One required
`amount` and the other required `cents`. We omitted one field and deselected
only the test that needed it. A check that the app exposed a callable still
passed. The default workflow accepted both incompatible changes. Requiring
the case for each consumer stopped both changes, one at the current app and
one at the pinned revision. The wheel with both fields passed both installs.

**Decision.** Keep this optional. Review a small set of public promises and
check that their tests fail when those promises break. Keep all other tests.
These local runs used disposable clones in place of hosted checkout actions.
They establish no improvement in hosted time and uploaded no packages.

### Can an old test report pass a new run?

Yes. In the [local step replay](evidence/fresh-junit.json), we saved a passing
report, broke receipt formatting and repeated the test step in the same
temporary directory with `PYTEST_ADDOPTS=--version`. Pytest printed its
version and exited successfully. At `42d6b95` the generated step accepted
the previous report and the job built the broken wheel. This happened both
with and without named tests. The receipt assertion failed when run directly.

Each invocation now gets a fresh report folder. Both repeats stopped before
packaging. A genuine rerun produced a second report, preserved the original
and caught the failing assertion. The healthy application still passed.

We also installed a compatible wheel for two receipt versions. After the
successful job we repeated the package, current app and pinned app test
steps individually with the same version option. All three previously
accepted stale results. All three now stopped with the missing report name.
The wheel and original reports stayed intact.

In four more pairs, we removed the required receipt test file and left
another passing test in the same directory. Checking for that file before
installation reported the problem in 5–14 milliseconds instead of
4.63–6.57 seconds. The median improvement was 5.44 seconds of local shell
time. This excludes checkout, runner setup and queue time.

**Decision.** Keep the early file check and require a fresh report on every
run. File presence cannot prove execution. Review changes to the test
command and keep the checks on the contents of the new report.

### Will the installed wheel work for a separate consumer?

An invoice package can calculate a total correctly while returning it under a new
field name. A separately installed receipt app still expects `cents`. We added
[an optional consumer](../experiments/real_repository/README.md#will-another-package-work-with-this-wheel)
to check the built wheel against that app before retaining it.

We started with the previous workflow from the invoice project, then added the
receipt app with its own package and lockfile. That existing workflow kept passing
on 15 of [16 broken examples](evidence/packaged-consumer.json). Only a failed
invoice test stopped it. The previous generator already declined to create a fresh
proposal for a project with two packages.

| What failed | How the revised workflow caught it |
| --- | --- |
| A package moved or changed its name | Checked tracked manifests and names before installing dependencies |
| The original invoice test failed | Kept the original suite before building the wheel |
| Receipt dependencies changed | Rejected a stale lock or a package missing its declared dependency on invoices |
| Receipt tests were missing, empty, skipped or reconfigured | Checked the result and required a passing test per declared path |
| The app failed to import, expected another total or used a missing field | Ran the receipt suite against both installed packages |
| A file was present only in the source of either package | Exercised installed code, including when pytest pointed at local source |
| The receipt test rewrote the wheel | Detected changed bytes after both suites passed |

The first attempt missed one packaging fault. Pytest added `../src` from the app's
configuration, so the test found a file the wheel lacked. Clearing that setting
for the installed test exposed the failure. We also moved a package name check
from the last step to the first. In one local replay the error appeared after 0.23
seconds instead of a traceback after 10.48. The healthy consumer step took 4.37
seconds locally. All 22 examples with one distribution retained their earlier outcomes.

On GitHub the [working pair](https://github.com/hcekne/anaxigraph-v2/actions/runs/52604700173)
took 21 seconds. We checked the downloaded archive and matched the wheel digest
to the one recorded on the runner. We then changed just the name of the returned
field from `cents` to `amount`. The invoice tests, build and installed version check
passed. The [installed receipt failed](https://github.com/hcekne/anaxigraph-v2/actions/runs/52604835532)
on the missing field. The job ended after 19 seconds with no uploaded artifact.

**Decision.** Keep the explicit consumer option in experiments. Both pushes used the
receipt code from the same checkout. A team that updates both packages together can
still break a customer running an earlier version. Next, exercise that version during
an upgrade and a rollback. Neither push published a release.

### Can the packages change in either order?

**Check both directions.** Changing the invoice and receipt together made the new
pair pass. The old app still expected `cents`, and after a rollback the new one
expected `amount`. We tried four ways of managing the change. Both the original
pair and each matching new pair passed.

| Invoice writes | New receipt reads | Old receipt with new invoice | New receipt after invoice rollback |
| --- | --- | --- | --- |
| Only `amount` | Only `amount` | Failed | Failed |
| Both fields | Only `amount` | Passed | Failed |
| Only `amount` | Either field | Failed | Passed |
| Both fields | Either field | Passed | Passed |

The [proposed check](../experiments/real_repository/README.md#will-an-earlier-consumer-still-work)
tests the third column. We pinned the receipt version at `5d3a9a2` in a temporary
invoice project. A different checkout or occupied destination stopped the local
trial before the earlier tests. On GitHub the [direct rename](https://github.com/hcekne/anaxigraph-v2/actions/runs/52606760130)
passed both current suites, then failed the earlier receipt check on `cents`.
No wheel was retained. With [both fields supported](https://github.com/hcekne/anaxigraph-v2/actions/runs/52606933826)
the three suites passed and the tested wheel was retained. The waits were 37
and 24 seconds respectively. Checking out and testing the earlier receipt took
about three seconds on the passing run.

We [rehearsed rollback locally](evidence/consumer-upgrade.json) for the fourth column.
We reinstalled the original GitHub-built wheel in each disposable receipt environment.
The newer app that only understood `amount` failed even when the upgrade had passed.
For the compatible pair we also used the exact two wheels downloaded from GitHub.
We installed the old version, upgraded, rolled back and upgraded again in each
receipt environment. All eight installations passed dependency, installed version
and receipt checks. Each displayed `5 cents`.

**Decision.** Offer the earlier consumer check when a team can identify the version
it supports. Keep rollback as a separate obligation. A successful package switch
leaves open whether stored orders or pending work can survive it. Test interruption,
replay and duplicate handling before making a recovery claim. These trials used
isolated installations and made no deployment.

### Would reusing a pass have hidden a failure?

**Keep running the checks.** We compared each of [100 consecutive pushes](evidence/ci-reuse.json)
after the first with its predecessor. All 101 attempts counted toward the history.
An earlier pass needed matching workflow bytes, job names and runner labels. It had
to finish before the next push and have no retries. We tried four rules for which
Git entries also had to match.

| Inputs compared | Matches in 99 pairs | Later first attempts that failed | Runner seconds on those matching pushes |
| --- | ---: | ---: | ---: |
| Every tracked file | 0 | 0 | 0 |
| Only `pyproject.toml` and `uv.lock` | 75 | 6 | 41,048 |
| Only `src` | 32 | 3 | 17,831 |
| All except `docs` | 8 | 0 | 5,151 |

These rows overlap. Runner seconds describe work performed. They give no estimate
of time saved. Identical dependency files might help with installing packages.
They cannot justify carrying a test result forward. In [one failed push](https://github.com/hcekne/anaxigraph-v2/actions/runs/42615536075)
only the experiments changed. Reusing the previous pass based on `src` would have
hidden the failure reported after 131 seconds.

The eight documentation matches all passed, with a median wait of 447 seconds.
Two more documentation pushes arrived before the previous result was available.
We then tried ignoring `docs` in a [six-test project](../tests/test_documentation_consumers.py)
where documentation includes Python, configuration and pages used by navigation.
With one change at a time, actual local tests failed in five of seven cases.
All seven would have matched the old pass. These trials used synthetic workflow
timings. V2's recorded test selection retained every failing file. It also ran all
six checks on one harmless page addition because the application queried file presence.

**Decision.** Keep the [replay](../experiments/real_repository/README.md#would-reusing-a-passing-run-hide-a-failure)
as a way to reject unsafe rules. Even equal tracked files leave tool versions,
external data, trust and the actual collected tests unresolved. Look for repeated
setup inside a run before sharing test results between commits.

### What survives an interrupted mapping run?

**Saved analyses survived every switch.** Two builds gave misleading answers about
which results were ready to share. A failed write could report success from an earlier
attempt. A successful retry could still display the old error.

We [tested seven combinations](evidence/workflow-recovery.json) of the installed
1.1.0 release, a [wheel built on main](https://github.com/hcekne/anaxigraph-v2/actions/runs/52605356553)
and a local wheel with the fix. All three report the same version, so we compared
their installed package files to source. Each trial used a disposable three-file
project, one worker and a synthetic provider. Every step ran in a fresh process.

| Interruption or failure | Total provider calls including retries | What happened on resume |
| --- | ---: | --- |
| Exit after saving the second analysis, before saving progress | 3 | Progress showed one completed batch. The database held two results. Only the third file needed a call. |
| Exit during the second call | 4 | No saved result for the second file. That call ran again. |
| Exit after replacing the portable file, before saving final status | 3 | The run finished without further calls. |
| Fail the second call, then fail to replace the partial file on retry | 4 | Two results stayed on disk in the shared file while all three were saved locally. A further retry exported all three. |
| Fail the first export with no existing file | 3 | Retrying created the file without further calls. |

Across 35 trials we saw no repeat calls for saved results. We copied each final
record with the source into a fresh directory, leaving the local database behind.
The starting build read three current annotations and no local run history each time.

**Decision.** Reset both export fields when starting a new attempt. In all three
combinations that resumed with the fix, the status matched the file. In the other
four, including rollback to the release, the older code still gave stale answers.
Keep [the restart and export cases](../tests/test_workflow_recovery.py) in CI.
This covers a local worker on unchanged source. Check what happens if the worker
cannot save its own progress or another worker tries to resume at the same time.
Remote queues, schema migrations and live provider charges remain untested here.

### Can two clients resume the same job?

We paused a local worker at two points, just before its thread started and during
a synthetic provider call. In each case two other Python processes tried to resume
the same run and start a new one, in that order. We repeated each case twice,
letting the owner finish once and terminating it once. We compared the progress
file byte for byte before and after both requests.

| Owner paused | Requests refused at `a4a511a` | Requests refused with earlier lock | Progress unchanged with earlier lock |
| --- | ---: | ---: | ---: |
| Queued | 0 of 4 | 4 of 4 | 2 of 2 |
| In the provider | 4 of 4 | 4 of 4 | 2 of 2 |

In the original queued cases a second process completed the job before the owner
could start. With the fix the owner finished both uninterrupted runs. Both terminated
runs showed `interrupted` and resumed successfully. Terminating an in-flight call
still required a fresh call.

The [local regression tests](../tests/test_workflow_recovery.py) also cover a failed
thread start, a retry of an older failed job while another is running, and a failed
final progress write. That last fault used to make the service report a dead worker
as running indefinitely. Retrying now reused the saved analysis with no extra call.

**Decision.** Hold the checkout lock from before saving the queue entry through the
last progress write. Release it on failure. This protects cooperating local clients
using the updated code. It does not coordinate different clones or remote workers.

### Can a rejected batch change the map?

At `febfcfc`, a second worker changed the last module of a two-module request.
AnaxiGraph correctly rejected the older answer, yet the first module from that
answer appeared in the map. A portable import also saved the first module when
SQLite rejected the second. Both problems came from committing each row separately.

We [stopped a worker](evidence/annotation-save.json) after it wrote the eighth
module and before SQLite committed. On Python 3.11 and 3.12, the previous code
left seven modules in the database and the next portable export. Saving a batch
in one transaction left zero. In all four trials, retrying the original request
saved and exported all eight modules. SQLite integrity checks passed.

The [conflicting submission](../tests/test_mapping_reliability.py) now preserves
the other worker's result. The [import test](../tests/test_portable_context.py)
retries after a real SQLite error. The [storage tests](../tests/test_storage.py)
check what an independent reader sees during a write, failed replacements, stale
source and identical retries.

We timed six local pairs, three on each interpreter, with synthetic answers and
fresh SQLite files. Timings exclude building the initial map, creating the
request and exporting the portable file. Each operation used a single batch.

| Operation | Modules | Earlier median | New median | Faster pairs |
| --- | ---: | ---: | ---: | ---: |
| Save a submission | 96 | 845 ms | 82 ms | 6 of 6 |
| Retry the same answer | 96 | 183 ms | 83 ms | 6 of 6 |
| Import compatible summaries | 96 | 893 ms | 194 ms | 6 of 6 |
| Save a submission | 1 | 13 ms | 13 ms | 1 of 6 |
| Retry the same answer | 1 | 9 ms | 11 ms | 3 of 6 |
| Import a compatible summary | 1 | 38 ms | 52 ms | 3 of 6 |

Keep the transaction boundary. A 96-module save took one write transaction,
down from 96. The default one-module submission still takes one. These
measurements give no reason to increase the number of modules per model call.
They exclude model time, competition between writers and hosted CI.

## Decide whether the sidekick helps

Use the [previous comparison](chronoweave-exploratory-results-2026-11-11.md) as a warning.
The assisted runs needed 46 repair sessions against four for the plain agent. Include the
time spent fixing a bad suggestion in every comparison.

For the planned phase 7 trial, start with about ten real tasks including a bug, a new feature,
a replacement, a shared change and a pipeline edit. Fix the tasks, starting revisions, hidden
tests, success criteria and cost limit in advance. Compare the same model and effort on the
same tasks with and without V2. Use separate clean checkouts, alternate order and hide later
requirements. Record the actual model settings and any overrides. Run the paid comparison
only after the boundary work and maintainer's spending decision. Report human trials separately.

Keep one small result per task and variant.

| Record | Count or measure |
| --- | --- |
| Identity | Task, starting revision, candidate, workflow, environment, attempts and evidence links. Keep private code and credentials out of shared results. |
| Correctness | Hidden behavior checks, required consumer results, planted faults caught and missed, unresolved evidence and later regressions. |
| Feedback and repairs | Time from task start to the first useful result and to the first actionable failure, when present. Count a repair when a failed check requires an edit and another attempt. List retries without edits separately. |
| Delivery | Task start to all required checks passing. Also report CI queue to last required result and accepted commit to verified installation or live behavior. Include all attempts. Never add overlapping intervals. |
| Effort and cost | Test reach, absolute test seconds, total runner minutes, model cost and time spent by the developer. Mark unavailable data explicitly. |
| Next change | Repeat the measurements for the hidden follow-up. Ask what the person or agent used, ignored or had to correct. |

Publish wins, ties, losses and incomplete tasks with the denominator for each comparison.
Report median and range for completed pairs. Keep failed tasks visible. Adopt an improvement
only when it preserves required behavior and improves the outcome it set out to change at an
acceptable cost. Otherwise simplify it, defer it with a reason or drop it.
