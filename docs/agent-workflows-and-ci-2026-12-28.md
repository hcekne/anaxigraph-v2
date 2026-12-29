# Shorter waits for a verified change in AnaxiGraph V2

28 December 2026 · Research for [the V2 roadmap](roadmap.md) · AnaxiGraph 1.1.0 at
[8ebbc96](https://github.com/hcekne/anaxigraph-v2/tree/8ebbc965802534297304cae2ed517a4f28bca9f7)

**Give the developer a useful test to run immediately. Keep measuring until every required
check finishes.** We can improve the first wait while keeping full CI in place. One experiment
below also shows why skipping tests based on today's prediction would be premature.

- [A failure we can reproduce](#experiment-1--a-file-that-nobody-opened) shows what the recorder misses.
- [A small refactor](#experiment-2--why-a-small-change-can-still-need-most-of-the-suite) tests whether better boundaries reduce the work.
- [A replay of 50 changes](#experiment-3--which-test-should-i-run-first) tests a simpler way to find a useful test.
- [Ten builds](#what-people-actually-waited-for) point to a possible 94 seconds of overlap in an eight-minute wait.

A developer rebuilding a feature needs four answers. Where does the behavior live? What must
stay true for callers? What is the quickest way to catch a mistake? What still has to pass before
shipping? People and agents should get the same answers.

## Why V2 is built this way

1. **Find the owner.** One [Application](../src/anaxigraph/application/core.py) serves the
   terminal, agent tools (MCP) and web interface. Static parsing follows the checkout without
   executing project code. The local map keeps the current understanding and a bounded history.
   Preparing a task pins the starting point. Candidate owners are suggestions. For example, the
   [owner-finding trial](test-reach-plan.md) returned three experiment files for a question about a
   production feature.
2. **Choose the smallest safe change.** Inspect the public behavior and users of the code, then
   assess the files in the plan. Patterns can review the current design. [Fresh Eyes](architecture.md#fresh-eyes-isolation)
   sees behavior alone and retains three alternatives. This gives us a way to design a rebuild
   without anchoring it to today's layout. Each proposal still needs testing against real callers.
3. **Estimate the work.** A project's own pytest run records execution, file reads, directory
   listings and subprocess evidence. The [selector](../src/anaxigraph/analysis/test_selection.py)
   combines that with imports and shared setup rules. Before editing, V2 can estimate how much
   testing a function edit or a top-level change would need. After editing it examines the
   combined change against the recording. An unchanged signature can still hide a changed default,
   data format, failure mode or shared state.
4. **Check the result.** The caller runs the checks. V2 can compare the prediction with a full
   run and [attribute supplied results](../src/anaxigraph/application/delivery.py) to a specific
   checkout. A matching report tells us which code was tested. It cannot tell us whether the
   tests checked every important behavior. The [CI review](../src/anaxigraph/indexing/ci_evidence.py)
   reads workflow declarations. Actual waiting time requires run history.

This separation lets other tools run their preferred workflow while AnaxiGraph supplies
repository-specific evidence. A small component can live inside a single program. Splitting it
into a service adds a deployment boundary and pays off only when the component actually needs
one. [Component principles](component-architecture-principles.md)

## Where the three projects overlap

I read the linked source snapshots, including playbooks, scripts, tests and workflow files.
The measurements below come from V2, a small fixture and an existing external trial. I did
not benchmark the other agents.

| Project | What it helps a developer do | What to borrow for V2 |
| --- | --- | --- |
| [Cursor pstack][pguide] | Turn an outcome into a sequence of actions. The [refactor playbook][pref] captures current behavior before moving code. The [impact review][pblast] asks for a real check of the assumption most likely to break. | Give the next agent one observable promise and the cheapest existing check for it. On a rebuild, compare old and new outputs on the same inputs, including a failure case. |
| [Matt Pocock’s skills][mroot] | Find [frequently changed areas][mhot] where a caller needs to understand too much. [Interface design][mdeep] and [TDD][mtdd] keep substantial behavior behind a small public surface. | Start from repeated changes and expensive checks. Find the smallest public operation that exercises the behavior. Retain tests that catch unique faults even if a broader test covers the same lines. |
| [gstack][groot] | [Detect and run project checks][gcheck], select tests with an import graph and [declared dependencies][gpregate], measure [CI delays][gaudit], and distinguish merge, deployment and [live verification][gland]. | Link each prediction to the time and outcome of the real run. Show why a test ran, what evidence is missing and which required job finished last. Leave execution with the project. |

pstack can [generate a project-specific verification skill][pverify] with instructions for
launching the real product, exercising features and collecting evidence. A useful first version
for V2 would point to the repository's existing runnable example and show which behavior it
checks. Give the developer an explicit gap if there is none. Avoid creating a second set of
instructions that drifts from the project's tests.

**Choosing how to migrate callers.** pstack's [internal API rule][pmove] can remove the
old form in one change when every caller can move together. Pocock's [large refactor guidance][mtickets]
adds the new form, moves consumers in batches, then removes the old one. V2 can help decide
between them. For a private helper with known callers, show the coordinated patch and tests.
For a published CLI output, old saved record or independently deployed client, show compatibility
checks for both forms and require evidence that remaining consumers can migrate. An empty list
of imports cannot establish that.

**What already runs in CI.** gstack's own [Free Tests workflow][gfree] balances test files
across runners by duration and checks the combined results. It can also [reuse a verified run][greuse]
for the same source tree under specific conditions. A later failing run can veto reuse, and
reused results cannot form a chain. Its separate [per-test tracing project][gimpact]
computes whether inputs match. At this revision it is experimental. I found no use of that
tracer in its Actions workflows. These solve three different problems — dividing work, avoiding
a duplicate run and deciding which tests a new change needs.

## Experiment 1 — A file that nobody opened

Imagine a help link that only appears when a guide exists. The navigation code calls
`Path.exists()`. It never reads the guide. V2 [documents this blind spot](usage.md#tests-for-a-change).
gstack's [Linux tracer][gtrace] records file checks, including failed lookups, and its
[input comparison][gkey] represents a missing path explicitly.

I made four independent Python 3.11 fixtures with three test files each. One test checked the
link, one read a heading from another file, and one exercised unrelated code. For each fixture
I recorded a passing baseline, predicted the tests for one edit, then ran all three. All four
candidate reports matched their source and included every recorded test file.

| Only change | V2 picked | Full suite failure | With extra baseline evidence |
| --- | --- | --- | --- |
| Edit the heading that code reads | Heading | Heading | Heading |
| Add unrelated prose | None | None | None |
| Add the previously absent guide | None | Link | Link |
| Remove the existing guide | None | Link | Link |

For the last column I ran each baseline test file separately under Linux `strace -f -e trace=%file`
and added tests whose trace mentioned the changed path. One lookup returned “file missing” and
one succeeded. Both mattered. This was a small independent check of the idea. It says nothing
about tracing cost on a large suite, shared fixtures, relative paths across processes or other
platforms. [Minimal reproduction](#reproduce-the-missed-test)

**Recommendation.** Keep full runs. Add presence changes to the planted-fault cases before allowing
skips. Compare an inexpensive fallback for uncertain additions and removals with optional
tracing on a sample. Measure extra time, extra tests selected and missed failures. Keep tracing
outside the service. If observation is incomplete, preserve the broader checks. A blanket
“documentation only” shortcut would fail this example.

## Experiment 2 — Why a small change can still need most of the suite

I downloaded the verified Python 3.12 recording from [V2 CI run 45425590808][vci]. Using
[reach_report.py](../experiments/real_repository/reach_report.py), I replayed the last 70
first-parent commits touching the suite's folders, 9–22 November. Each replay applies the
changed paths to a single recording. It estimates work and cannot discover new failures.

- The median change selected **96.9%** of recorded test time. 47 of 70 selected at least 95%.
- **33 of 73 files accounted for 79.0% of test time and appeared in every prediction.**
  The recorder could not safely limit which inputs they depended on. In particular,
  [providers.py](../src/anaxigraph/workflows/providers.py) both reads worker settings and
  launches processes. It was the only module listed under `process_modules`. The
  [conservative rule](../src/anaxigraph/analysis/test_selection.py#L273-L300) includes all 24
  test files that executed it. Those files overlap other groups. The Python 3.11 recording
  produced a similar result, with the same 33 files accounting for 79.1% of test time.
- Simulating complete visibility into subprocesses brought the **mean** from 92.5% to 71.4%
  and left the **median** at 96.9%. The simulation removes uncertainty without collecting the
  missing evidence. It is an optimistic estimate. Disabling the safeguards would be unsafe.

### Try moving the settings, then break one rule

I made two disposable copies at the same commit. In one I left V2 unchanged. In the other
I moved `configured_model` and `reasoning_effort` unchanged into `workflows/worker_config.py`
and imported them from the engine and provider. The provider still owns launching the CLI.
This adds nine production lines in the prototype. It changes no test or selection rule.

I recorded both full local pytest runs on Python 3.12.15 using the CI recording options.
All 1,134 original cases passed. The split passed 1,135 because the boundary test automatically
adds a case for each new module. Two test files now executed the provider module, down from 24.

| What V2 would select on **every** change | Original | Settings separated |
| --- | ---: | ---: |
| Test files out of 73 | 33 | 13 |
| Share using the same hosted 3.12 durations for both sets | 79.0% | 42.7% |

This is the minimum work selected regardless of the edit. The time weights are fixed so machine
load cannot make the new grouping look cheaper. I replayed the 64 of 70 commits that did not touch the
refactored paths so both layouts received exactly the same edits. Only the 73 recorded test
files have time weights. Other checks still apply.

**25 changes selected less work, 39 stayed the same.** Mean selected time fell from 91.8% to 79.3%.
The median stayed at 96.2%. This would help some changes a lot while barely affecting others.
I would keep this design as a candidate for a real change to the worker code. The numbers
give no reason to split every large module.

In a third copy I deliberately allowed the invalid effort `unlimited`. The focused check below
passed on both good copies and caught the fault on all five trials. Its median time to fail
was **1.41 seconds** (range 1.23–1.58 s, including startup). I reversed the order of the three
copies on alternate rounds. Tests ran under concurrent local load. This measures time to a
useful signal on a known fault, with no estimate of CI time saved.

```bash
uv run pytest -p no:cacheprovider -q tests/test_workflow_limits.py -k unsupported_reasoning --tb=short
```

The full run of the faulty copy failed exactly that case. The prediction from the split
record selected 34 of 73 files, including the failing file. The full comparison was
`source-bound` with zero misses. This single fault checks one guarantee. It cannot establish
safety for other changes. The refactor remains outside the product.

To repeat the historical replay, use a clean checkout of `8ebbc96` with full history and Python
3.12. The download requires the retained GitHub artifact.

```bash
out=$(mktemp -d)
gh run download 45425590808 -n unit-test-record-3.12 -D "$out"
uv run --python 3.12 python -m experiments.real_repository.reach_report . \
  --suite unit --record "$out/unit.json" --history commits --limit 70 \
  --workflow .github/workflows/ci.yml
```

## Experiment 3 — Which test should I run first?

I asked a fresh map to “Reject unsupported reasoning effort in workflow settings before
starting a model worker.” V2 put the workflow engine second but suggested three experiment
tests. A keyword search of paths and test names put `tests/test_workflow_limits.py` first.
It contains the exact check we needed.

I used the same 70 changes to compare that search with the [current task brief](../src/anaxigraph/analysis/guidance.py#L275-L321).
Fifty commits modified at least one existing Python test file under `tests` or `experiments`.
For each, the commit title was the request. Only the parent checkout was available to the
ranking methods. A hit means that a suggestion was among the test files subsequently edited.

| How the test files were ranked | First suggestion hit | Any of first three hit |
| --- | ---: | ---: |
| Current V2 brief, without model reviews | 3/50 | 7/50 |
| Keep V2's first two, fill from test name search | 3/50 | 16/50 |
| Keyword search (BM25) of paths and test function names | 11/50 | 19/50 |

Search alone found 15 changes the brief missed and lost three it found. Both missed 28.
Commit titles are written with hindsight. An edited test might be incidental, and an excellent
regression test may need no edit. This is a lead for **ordering early checks**. It does not
measure what can safely be left out of CI. [Per-change results, scoring and CI timestamps](evidence/agent-workflows-and-ci-2026-12-28.json)

## What people actually waited for

The [V2 workflow](../.github/workflows/ci.yml) runs Python 3.11 and 3.12 in parallel.
I inspected the ten consecutive main pushes ending at `8ebbc96`, 18–24 November. All passed on
the first attempt. Python 3.12 finished last every time. Even the two roadmap-only pushes took
[8m04s][road1] and [7m14s][vci].

| GitHub Actions measurement | Median | Range |
| --- | ---: | ---: |
| Workflow creation to final update | 479 s | 434–509 s |
| Python 3.12 combined behavior, experiment and static checks | 357 s | 318–377 s |
| Sequential drift qualification on 3.12 | 93.5 s | 83–99 s |
| Installed wheel checks on 3.12 | 12 s | 11–13 s |
| Install on 3.12 | 3 s | 2–6 s |

These are workflow and step timestamps from GitHub, rounded to seconds. The combined step
includes several commands. In the last run it took 318 seconds while the recorded unit test
durations summed to 206 seconds. Selecting half of the recorded work cannot be translated into
half of the 434-second wait.

**First CI experiment.** Time the commands separately. Try running the [drift check](../experiments/drift/campaign.py#L106-L139)
as an independent required job. It creates its own fixture and state. Keep the episodes within
that job in order and retain its evidence. The 3.12 job finished 114–246 seconds after 3.11, so
the entire drift step could have overlapped in these runs if a runner were ready. **93.5 seconds
is potential overlap, with no speedup measured yet.** Apply pstack's [benchmark checks][pbench].
Alternate schedules on the same commits and matched runners. Include queue time, total runner
minutes and missing evidence.
Keep the current schedule if the extra setup, queue or cost outweighs the benefit.

Then try the cheapest relevant behavior check first. If the full suite remains the longest wait,
try duration-balanced workers within one recorded pytest invocation. V2 [supports declared
xdist workers](usage.md#tests-for-a-change). Combining independent recordings needs separate
proof of completeness. Preserve both Python versions, all required consumers and package checks.

### What the external trial can tell us

The [earlier replay](test-reach-plan.md#the-plan) on a different repository selected a median **42.8%**
of recorded backend time across 70 historical pull requests. The contrast with V2 is a reason
to measure each project separately.

As of 28 December, the five retained comparison reports from December were all main-branch
pushes. Two picked everything. The other three selected 33–34 of 647 files, 2.4–2.5% of recorded
time. All five compared against the right source. No new test failure occurred in those
comparisons, so they could not demonstrate catching one. Two workflows failed despite no failing
file in this suite. A test result cannot describe the whole delivery pipeline.

In that workflow, the 31 pull-request events after 24 November were revisions of a single
automated pull request. GitHub listed no jobs for them. **Zero new qualifying pull requests.**
Keep the [30 distinct pull-request requirement](test-reach-plan.md#stage-c-prove-and-switch-on). Record
eligibility separately from passes, and distinguish full picks, unverified runs, narrow picks
with no failures, caught failures and misses. A second active trial could help if traffic stays
low and its maintainer agrees.

## The next decisions

These are research recommendations within the existing phase order. No change to release
policy, CI, agent profiles or the product is implied.

1. **While watching CI, measure two clocks.** From the same candidate, record time to the
   first actionable failure and time to all required results. Keep absolute test seconds and
   runner minutes alongside test reach. For delivery, measure the additional wait from accepted
   commit to verified installation or live behavior. Link the exact artifact to that observation.
   V2 already [checks the tagged build](releasing.md) and distinguishes PyPI installation.
   For a service, build once and promote the tested artifact by its digest. Check the deployed
   version and run one user action before declaring success. Record the recovery plan, including
   data changes a code rollback cannot undo. Reuse test results only if the code, dependencies,
   environment and check policy match and the evidence comes from a trusted run.
2. **Try a shorter answer in the existing owner experiment.** Show a human and an agent the
   same information. For example, “Worker settings are checked by `WorkflowRunner.configuration`.
   Invalid effort must be rejected before the provider starts. Run the [invalid-setting
   test](../tests/test_workflow_limits.py#L60-L76) first. A change to accepted settings also
   needs saved configuration and CLI checks.” Compare against the current brief and simple
   text search on fresh tasks. Score whether users find the owner, public entry point and useful
   test, then measure time to the first meaningful check. Keep source locations and reasons available on demand.
3. **For a rebuild, compare before replacing.** Capture real inputs and expected results at
   the public operation. Check successes, errors and side effects. Replay against each candidate
   in isolation. For writes use disposable state so the comparison cannot duplicate a live
   operation. Require the same consumer checks and deliberately break a guarantee to verify
   that the comparison detects it. Prefer the design that makes subsequent changes cheaper.
4. **Measure what the sidekick adds.** In the [earlier trial](chronoweave-exploratory-results-2026-11-11.md),
   the assisted arm edited fewer existing files per late request but needed 46 repair sessions
   versus four for the plain agent. gstack [removed skills][gcut] after comparing them with plain
   requests. In its small QA trial both approaches found 57 of 60 planted bugs and the skill
   cost about twice as much. Use pstack's [paired evaluation][peval] discipline in phase 7. Freeze cases, budget
   and hidden checks first. On the same model and tasks compare plain instructions with the
   same instructions plus V2 evidence. Count retries, missed regressions, time and cost through
   a correct result. Report losses. The spending decision remains with the maintainer.

The practical priority is to fix the demonstrated miss and get earlier feedback with the full
suite still running. A lower percentage by itself cannot tell a developer when it is safe to ship.

## Reproduce the missed test

Run from the V2 checkout after syncing the development environment. This reduced case creates
a temporary project and intentionally fails one test. At the studied revision the final result
shows `nothing_to_run`, `source-bound` and `tests/test_nav.py` in `missed`. The optional Linux
trace shows the unsuccessful lookup before the guide was created.

**29 December follow-up.** Running the same example with the [conservative selection
rule](verification-plan.md#file-presence-trial) still exposes the intentional failure.
The prediction now requests the whole suite and lists no missed tests.

```bash
uv run bash <<'SH'
set -eu
out=$(mktemp -d)
mkdir -p "$out/repo"/{app,tests,docs}
cd "$out/repo"
printf 'from pathlib import Path\ndef visible(): return Path("docs/guide.md").exists()\n' > app/nav.py
printf 'from app.nav import visible\ndef test_hidden(): assert not visible()\n' > tests/test_nav.py
record_suite() {
  anaxigraph record-tests --start --suite demo --scope . >/dev/null
  ANAXIGRAPH_RECORDING="$PWD/.anaxigraph-v2/recordings/demo.json" \
  ANAXIGRAPH_READS="$out/$1.json" COVERAGE_FILE="$out/$1.cov" \
  PYTHONPATH="$(anaxigraph tests --recorder)" python -m pytest -q -p no:cacheprovider \
    -p anaxigraph_reads --cov=app --cov-context=test --cov-report= --junitxml="$out/$1.xml"
}
record_suite before
anaxigraph record-tests --suite demo --scope . --coverage "$out/before.cov" \
  --junit "$out/before.xml" --reads "$out/before.json" >/dev/null
if command -v strace >/dev/null; then
  strace -f -qq -e trace=%file -o "$out/trace" python -m pytest -q -p no:cacheprovider
  grep 'docs/guide.md' "$out/trace"
fi
touch docs/guide.md
rc=0
record_suite after || rc=$?
test "$rc" -eq 1
anaxigraph tests --ran "$out/after.xml" --reads "$out/after.json"
SH
```

[pguide]: https://github.com/cursor/plugins/blob/3f7f415a493a0d5d42c8a178469f0146e8e7f6a1/pstack/docs/guide/README.md
[pref]: https://github.com/cursor/plugins/blob/3f7f415a493a0d5d42c8a178469f0146e8e7f6a1/pstack/skills/poteto-mode/playbooks/refactoring.md
[pblast]: https://github.com/cursor/plugins/blob/3f7f415a493a0d5d42c8a178469f0146e8e7f6a1/pstack/skills/blast-radius/SKILL.md
[pmove]: https://github.com/cursor/plugins/blob/3f7f415a493a0d5d42c8a178469f0146e8e7f6a1/pstack/skills/principle-migrate-callers-then-delete-legacy-apis/SKILL.md
[peval]: https://github.com/cursor/plugins/blob/3f7f415a493a0d5d42c8a178469f0146e8e7f6a1/pstack/skills/poteto-mode/playbooks/eval.md
[mroot]: https://github.com/mattpocock/skills/blob/a4351dd7ce7ab86cc94a183efb05abaccbae2470/README.md
[mhot]: https://github.com/mattpocock/skills/blob/a4351dd7ce7ab86cc94a183efb05abaccbae2470/skills/engineering/improve-codebase-architecture/SKILL.md
[mdeep]: https://github.com/mattpocock/skills/blob/a4351dd7ce7ab86cc94a183efb05abaccbae2470/skills/engineering/codebase-design/SKILL.md
[mtdd]: https://github.com/mattpocock/skills/blob/a4351dd7ce7ab86cc94a183efb05abaccbae2470/skills/engineering/tdd/SKILL.md
[mtickets]: https://github.com/mattpocock/skills/blob/a4351dd7ce7ab86cc94a183efb05abaccbae2470/skills/engineering/to-tickets/SKILL.md#L40
[groot]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/README.md
[gcheck]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/build-check/SKILL.md.tmpl#L51-L70
[gpregate]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/docs/pregate.md#L75-L88
[gaudit]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/docs/ci-audit.md#L54-L70
[gland]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/land-and-deploy/SKILL.md.tmpl#L361-L384
[gfree]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/.github/workflows/free-tests.yml#L1-L32
[greuse]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/test/ci-tree-reuse.test.ts#L55-L159
[gimpact]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/docs/test-impact.md
[gtrace]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/lib/test-impact/trace.ts#L213-L241
[gkey]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/lib/test-impact/key.ts#L225-L264
[gcut]: https://github.com/garrytan/gstack/blob/02281892935757bbb16d7a8b1ab6a279b01f538d/docs/cut-skills.md
[vci]: https://github.com/hcekne/anaxigraph-v2/actions/runs/45425590808
[road1]: https://github.com/hcekne/anaxigraph-v2/actions/runs/45179041629
[pverify]: https://github.com/cursor/plugins/blob/3f7f415a493a0d5d42c8a178469f0146e8e7f6a1/pstack/skills/create-verification-skill/SKILL.md
[pbench]: https://github.com/cursor/plugins/blob/3f7f415a493a0d5d42c8a178469f0146e8e7f6a1/pstack/skills/benchmark-checklist/SKILL.md
