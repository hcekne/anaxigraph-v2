# AnaxiGraph product roadmap

## Mission

**AnaxiGraph helps AI agents and humans build better software, build it faster, and make every subsequent change easier, safer and cheaper to deliver.**

The maintainer adopted this mission on 29 December 2026. It guides both what we build in
AnaxiGraph and what AnaxiGraph encourages teams to build in their own repositories.

A developer should be able to ask, “Can I replace this payment provider safely, and how soon
will I know if I broke anything?” The answer should identify the public behavior to preserve,
the fastest useful check, the known callers at risk and any gaps in the evidence. If a small
change routinely takes an hour to ship, help the team fix the code or pipeline causing the wait.

## How we choose work

These four goals apply together. **Design the software for fast, safe CI/CD throughout
its life.** For an existing project, find which design decisions make ordinary changes
expensive today. For a new project, plan how each component will be tested, built and
released as it evolves.

| Product goal | What a person or agent should be able to do | How we judge progress |
| --- | --- | --- |
| Better architecture | Give one capability a clear owner and a small public contract. Keep private changes local and trace shared effects. | Make a second, previously unseen change. Count affected components, new uses of private code and required checks. |
| Faster development | Find the owner, reproduce a problem, run a useful test early and fix it in fewer attempts. | Time to first actionable feedback, first-attempt success, repair attempts and time to a correct result. |
| Better CI/CD | Trace recurring waits to code, tests, builds or release dependencies. Refactor the software or redesign the pipeline so routine changes require less work. | Across representative changes, compare required checks, rebuilds, coordinated releases, time to verified delivery, runner cost and escaped defects. |
| Safer refactoring and rebuilding | Replace an implementation while keeping behavior, stored data and callers working. | Old and new behavior agree where required, planted faults are detected, recovery works and subsequent changes are easier. |

Report evidence for each goal separately. Mark gaps **unmeasured**. Finishing one feature
sooner measures development speed. To claim faster CI/CD, [compare later changes](verification-plan.md#does-the-design-make-routine-delivery-faster)
across the project. A refactor can take longer up front and repay that cost many times.

For each proposal, name the developer's problem, the current baseline, the smallest change
worth trying and what would make us discard it. Keep improvements that demonstrate a useful
gain while preserving correctness, consumer checks and delivery safeguards. Make tradeoffs
visible. A faster build that costs twice as much needs an explicit cost decision.

**Test reach** estimates the fraction of recorded test time a change would select. It helps
find expensive dependencies. Running independent jobs together can cut the wait with identical
reach. A lower fraction can also hide a growing suite. Compare absolute work and elapsed time
as well. Measure from the request to a correct result, then through delivery when applicable.
A passing build alone tells us nothing about whether the new version reached a user.

Compare each file's estimate with [the checks already needed](verification-plan.md#how-much-of-the-test-suite-does-this-checkout-need).
A recording may predate changes to CI setup, shared code or the tests themselves.

Bring that advice into daily work. Before an edit, show which design keeps a change local.
After the edit, show what widened the checks and why. After a run, identify the delay that
most affected the developer and offer a concrete improvement. Leave a working pipeline alone
when there is no useful change to recommend.

## What to build next

### What the two December builds changed

Two independent agents built the same feature from the same pair of commits in a large
application and its dependency. Both reached local review. These are elapsed times from
before setup. Neither change went through remote CI or production.

| Milestone | With 1.2.0 | Ordinary search |
| --- | ---: | ---: |
| First useful source | 6m 03s | 43s |
| First failing behavior test | 9m 21s | 3m 07s |
| Browser journey through a real local API | 39m 14s | 43m 13s |
| First full local pass including browsers | 3h 13m 20s | 10h 11m 03s |
| Both commits ready for review | 3h 14m 14s | 10h 11m 18s |

**The long wait came from repeating expensive checks.** The ordinary-search build had
several browser and setup repairs. The other build spent nearly five minutes waiting at
startup and ran some checks while still editing. The implementations and machine load
differed. One pair cannot tell us how much time AnaxiGraph saved.

1. **Find dependencies that make future delivery expensive.** In a repeat of the task,
   [1.3](releases/1.3.0.md) surfaced a useful consumer test. The agent finished locally
   sooner but made the library's integration code import a new application module.
   The final package report missed it. Neither design has measured follow-up CI/CD results.
   Show the dependency before implementation when the plan reveals it, check the actual
   imports afterward and explain which changes would force a coordinated release.
   Compare the design with a refactor that keeps application details with their owner.
2. **Prevent one expensive repeat.** Get a focused browser case, package installation,
   test collection and inventory checks working before the long suite. Check that a broken
   dependency or missing test is caught early. Rebuild from the final commits and require
   the same consumer checks. Record edits made while tests ran and identify which evidence
   still applies. If the advice adds time without catching a mistake, simplify it.
3. **Shorten recurring waits.** Use the [December research](agent-workflows-and-ci-2026-12-28.md)
   to trace the longest required sequence across typical changes. If unnecessary coupling
   forces repeated work, address the dependency. If independent checks wait on each other,
   propose a reversible scheduling change. After approval measure ten comparable pushes
   against the prior baseline. Aim for 25% less median wait with the same checks.
   Include runner minutes, queue time, repairs, escaped defects and time to verified
   delivery. Reject regressions in correctness. Make any cost increase explicit.

Before drawing a general conclusion, compare fresh paired tasks with the same model,
machine resources and starting state. Alternate the order. Keep full tests and count
failed attempts. For a development speed claim, require a correct result sooner with
no extra repairs. Report the initial effort and subsequent delivery costs separately.

### Earlier backlog

The priorities above come first. The entries below preserve the prior research and options.

V2 already [reviews CI declarations](usage.md#cicd-and-portable-records), suggests owners
and checks, and compares predicted tests against a full run. The
[verification plan](verification-plan.md) defines the tests and comparisons.

1. **Improve a real pipeline while retaining every check.** The
   [workflow experiment](../experiments/real_repository/README.md#can-an-independent-check-finish-sooner)
   can now replay runs and propose a reversible edit for a reviewed independent check.
   A [current review can still be incomplete](verification-plan.md#can-a-current-ci-review-still-be-incomplete).
   The dashboard and agent brief now flag missing inputs before a developer acts on a proposal.
   [Naming the first omitted file](verification-plan.md#which-files-did-the-ci-review-leave-out)
   led to one planted failure and missed another. [Following Python module commands](verification-plan.md#can-a-ci-review-find-a-python-module-command)
   exposed three broken assertions and named a fourth file beyond the limit.
   Keep the count of remaining files.
   Measure whether this helps someone locate and fix a broken check sooner.
   [V2's own CI](../.github/workflows/ci.yml) now surfaces static failures earlier.
   In [seven earlier recoveries](verification-plan.md#how-long-until-the-build-passed-again)
   we found six repair pushes and one successful rerun. A repeated failure can
   survive unrelated edits. [Separate static checks](verification-plan.md#how-many-mistakes-can-one-push-reveal)
   exposed five planted errors within 25 seconds on both runners.
   [Early pytest notices](verification-plan.md#when-can-someone-name-the-failing-test)
   named two failing tests 94 and 190 seconds before the final reports.
   [Replaying failed jobs](verification-plan.md#can-we-reproduce-the-failure-locally)
   reproduced three failures locally. A fourth passed on unchanged code.
   A [live preview](verification-plan.md#when-can-an-agent-read-the-error)
   reproduced a failure before its job finished. Most earlier failures left
   little time after the failed step. The [static check trial](verification-plan.md#can-we-use-the-time-before-the-job-ends)
   found a longer window, but all nine local checks ran faster than the GitHub
   lookup alone. The [offline trial](verification-plan.md#what-can-we-catch-before-pushing)
   found and ran all nine in a median 4.03 seconds. In three other projects
   it found files to inspect but no direct commands. Compare the effort of
   reviewing suggestions with reading the workflow during a real repair.
   [Including three callers in the type check](verification-plan.md#would-an-earlier-type-check-have-caught-the-broken-call)
   caught six planted mistakes for a median extra half second with an empty
   cache. [Comparing caller paths with the type check](verification-plan.md#can-we-find-a-gap-in-a-fast-check)
   found both broken calls among seven existing errors. In two other
   projects the suggested additions were example applications. Check what
   the workflow actually runs before recommending a change.
   [Ten pairs](verification-plan.md#what-happened-on-runners) did not justify moving the
   simulation to a separate job. Running the suites together on each existing runner
   [saved 61 seconds at the median](verification-plan.md#running-two-suites-on-one-runner)
   in four paired measurements of the test phase. Starting the simulation while the
   unit recording finishes [saved 58 and 93 seconds](verification-plan.md#starting-drift-checks-during-the-unit-run)
   in two more pairs. The [test cost replay](verification-plan.md#how-much-would-a-faster-test-shorten-the-build)
   estimates that cutting 10% from the slowest test file alone would save about two
   seconds of waiting. [Simplifying the review test data](verification-plan.md#can-faster-review-tests-catch-more-errors)
   saved 3.51 seconds locally and strengthened detection from two to five planted
   errors. In five of eight builds the simulation would still determine the wait.
   [Removing repeated Git calls](verification-plan.md#can-mapping-ask-git-fewer-questions)
   saved a median 30.9 seconds across 95 local tests and 9.6 milliseconds on one
   small Git edit. [Checking for repository markers](verification-plan.md#does-a-plain-folder-need-a-git-process)
   saved another 23.36 seconds at the median in a local group of 98 tests
   using many plain folders. The [hosted comparison](verification-plan.md#how-long-are-developers-waiting-now)
   found a median of 266.5 seconds for ten successful pushes, compared with
   479 seconds in the original sample. A failed push and one repair then took
   616 seconds. In a [recording trial](verification-plan.md#can-pytest-report-a-failure-before-the-full-map-is-ready)
   starting pytest before building the full map revealed a failure 9.45
   and 12.04 seconds earlier. Passing runs saved 1.93 seconds at the median.
   In [15 tasks timed from preparation](verification-plan.md#how-much-time-passes-before-the-first-push),
   all 13 first passes spent longer before the first push than in CI.
   The two repairs reversed that pattern. Measure the whole cycle, including failures.
   [Matching test names to the failed revision](verification-plan.md#did-the-logs-name-a-failing-test-earlier)
   found a hint 102 and 87 seconds before the corresponding steps ended.
   The [release pipeline replay](verification-plan.md#time-to-a-verified-package)
   found a failed installation after a successful upload. The [local rehearsal](verification-plan.md#retrying-only-the-package-listing)
   caught five delivery problems without repeating the upload. Keep this check in
   experiments until a hosted rehearsal demonstrates a useful gain.
   [Trying the upgrade on an existing installation](verification-plan.md#did-an-existing-installation-get-the-new-command)
   found a successful update that kept the old executable. Check the version and
   exercise the new behavior after both a fresh install and an upgrade.
   [Comparing package files on every push](verification-plan.md#could-a-broken-package-pass-before-release)
   caught a missing dashboard script and an older installation with the same version.
   [Checking the wheel alongside the suites](verification-plan.md#can-ci-find-a-broken-wheel-while-the-tests-run)
   found an omitted file in under seven seconds on two local replays. In the
   [first GitHub run](verification-plan.md#are-we-timing-the-same-commands) both
   packages finished within 17 seconds of starting the suites. Across
   [six passes per schedule](verification-plan.md#how-soon-do-both-package-checks-finish),
   both packages finished in a median 40.5 seconds from workflow creation, down
   from 214. The overall wait went from 217 to 197.5 seconds. One failed push
   and repair took 516 seconds. [A later failure](verification-plan.md#can-a-package-build-invalidate-the-test-run)
   exposed temporary packaging files in the test checkout. Keep both jobs
   running together and build in a separate folder from the same revision.
   [Reusing compiled Python](verification-plan.md#can-a-verified-recording-miss-an-edit)
   hid three edits on both versions. The settings offered at recording start
   caught all three. [Isolating each fault trial](verification-plan.md#could-the-fault-experiment-miss-a-real-failure)
   exposed two hidden failures and rejected four misleading results.
   Comparing individual cases exposed a third failure hidden by a known
   failure in the same file. Keep full checks for unknown inputs.
   [Ten saved histories](verification-plan.md#can-an-unfinished-fault-check-make-a-pipeline-win)
   exposed six unjustified wins. Require the live decision and saved
   comparison to agree on missed and unfinished fault checks.
   [One omission in 20,100 observations](verification-plan.md#can-full-coverage-hide-a-missed-test)
   rounded to full coverage. Keep exact counts and verify combined edits separately.
   In [12 more successful pushes](verification-plan.md#how-much-could-a-faster-test-selection-file-save-in-ci)
   the simulation determined the wait as often as the unit suite.
   [Finishing 30 seconds sooner](verification-plan.md#which-checks-stand-between-us-and-a-shorter-wait)
   would have required earlier results from both in all 12 runs, holding
   setup and later work fixed. [Reading the same files for delivery decisions](verification-plan.md#could-a-delivery-check-approve-the-wrong-files)
   exposed an accepted empty deployment and two comparisons of different
   code. The first three stages ran 3.81 seconds faster at the median
   locally. Compare the actual wait and runner time on later pushes.
   Require a measured improvement and a working failure case before adopting each change.
2. **Make the first check both fast and useful.** In the [ten-fault trial](verification-plan.md#first-check-results),
   recorded execution helped order the first checks. Some took over a minute and one
   failure was hard to interpret. [Avoiding repeat passes over Python code](verification-plan.md#how-long-until-the-first-coding-brief)
   saved a median 1.96 seconds when preparing a first brief on V2.
   [Reusing work within each file](verification-plan.md#can-the-python-reader-spend-less-time-on-each-file)
   saved a further 0.93 seconds at the median in a separate trial.
   [Reusing file checks](verification-plan.md#can-we-read-the-files-with-less-repeated-work)
   saved 88 and 102 milliseconds on the first capture and a median 1.17 seconds
   across 89 local test-selection cases. Repeat scans showed little change.
   [Refreshing a saved map after switching Python](verification-plan.md#can-i-reopen-the-map-with-another-python-version)
   corrected 38 inflated estimates in one checkout. Reuse compatible maps only.
   [Moving V2 with its map](verification-plan.md#can-the-map-move-with-the-project)
   saved a median 6.25 seconds on the first task at a new path. A damaged
   file list could leave links to deleted code. Reject incomplete comparisons.
   In [one replay of a failed push](verification-plan.md#can-a-caller-point-to-an-earlier-failure),
   tests found through callers caught four failures the task suggestions missed.
   A [direct test for the third command](verification-plan.md#can-we-catch-the-broken-replay-command-directly)
   now catches that fault too. [Comparing the source with the earlier checkout](verification-plan.md#can-we-find-the-caller-without-naming-the-function)
   found the four failures without handpicked functions. [Checking call arguments](verification-plan.md#can-we-spot-the-broken-call-before-running-a-check)
   named both broken calls in 11.34 seconds. Only six of 180 historical
   changes had calls the experiment could compare. Try it on fresh interface
   changes and measure the time to a useful failure, including the search.
   [Following calls through Python packages](verification-plan.md#what-if-callers-use-the-public-package-name)
   resolved 2,254 more calls in three projects. In a [paired replay](verification-plan.md#did-the-extra-links-help-choose-a-test)
   these links improved the leading owner rule from 27 to 29 first hits
   in 71 changes. Test names alone still found 30.
   [Knowing the line](verification-plan.md#does-knowing-the-line-help)
   caught one extra reversion in 15 tries. [Earlier edits](verification-plan.md#can-earlier-edits-point-to-a-useful-first-test)
   often pointed to one slow test file. [Reusing its initial setup](verification-plan.md#can-we-make-that-file-faster)
   saved a median 9.7 seconds locally with the same 86 cases.
   [Loading plugins explicitly in sample projects](verification-plan.md#can-repeated-test-launches-cost-less)
   saved a median 9.9 seconds on a second file while retaining its failing examples.
   In [three more files](verification-plan.md#do-fewer-plugins-help-every-sample-project)
   this prevented interference from an unrelated plugin. Overall timing was mixed.
   [Including imported libraries with test filenames](verification-plan.md#can-an-owner-have-a-test-filename)
   put an edited file in the top three on 13 more of 60 changes. Two files accounted for all the gains.
   In [three other packages](verification-plan.md#does-a-direct-link-pick-a-better-test)
   name search found an edited test first on 30 of 71 changes, versus 10 for the brief
   and 27 after favoring a link to the leading owner. After locating the code,
   [using known source paths](verification-plan.md#what-if-we-know-which-file-will-change)
   raised first matches from 17 to 26 on 32 V2 tasks and from 30 to 32 on the
   same 71 public changes. [Plan assessment](verification-plan.md#can-the-plan-point-to-a-regression-test)
   now shows directly linked tests with matching filenames. It offered examples
   on 23 of 60 V2 plans. [Recognizing package and private module names](verification-plan.md#can-a-test-name-include-the-package)
   added a match on 23 of 263 changes that edited an existing test.
   The extra HTTPX file caught three of 18 reversions, all after a test edit.
   [A direct call inside the suggested file](verification-plan.md#where-in-the-suggested-file-should-i-look)
   pointed to a check that caught a size error and missed an encoding bug.
   Keep the whole file. [Reusing a map for the planned check](verification-plan.md#does-an-existing-map-get-me-a-test-result-sooner)
   brought the median wait for a result from 18.96 to 7.27 seconds on one
   repeated task. Creating a map just for the first lookup took longer.
   [Combining the planned path with a full run](verification-plan.md#should-i-run-the-fastest-observed-test-first)
   caught ten familiar faults on the first try. Choosing the fastest of
   three observed files caught seven. Show times alongside the suggestions.
   Try the faster command on fresh work and count how often it helps.
   Once tests changed,
   [running edited examples first](verification-plan.md#what-if-the-developer-has-already-edited-a-test)
   caught the same 48 failures as their files in seven replays. One more stopped
   during collection. [Using the working folder alone](verification-plan.md#do-i-need-a-second-checkout-to-try-the-edited-tests)
   gave the same commands across 15 tasks. Measure the effect on repairs during fresh tasks.
   Show one public entry point, the behavior at risk,
   a runnable check and the wider checks still owed.
   Keep the [file-presence regressions](verification-plan.md#file-presence-trial),
   [partial pytest runs](verification-plan.md#can-all-files-appear-while-the-failing-test-is-missing),
   [dynamic callers of test helpers](verification-plan.md#when-a-test-file-also-serves-other-tests),
   [coverage filenames](verification-plan.md#did-we-read-the-coverage-file-we-verified),
   [pytest reporting cases](verification-plan.md#can-reporting-a-failure-hide-another-test)
   and [shared workflow changes](verification-plan.md#can-a-workflow-call-hide-a-failing-test)
   passing before trying any narrower selection.
3. **Help teams design for the next change.** Find costly areas that change often, propose a
   smaller public interface and prove it with a replacement and a later requirement. Compare
   current and alternative designs against the same behavior. Exercise shared settings, data,
   authorization and error paths even when function signatures stay the same.
   [Separating worker settings](verification-plan.md#can-one-settings-change-stay-local)
   reduced predicted work for 11 of 64 edits. The next trial needs an independent
   developer and a new requirement. Check whether the design saves time on that change.
   [Replaying the architecture experiment](verification-plan.md#can-the-architecture-experiment-accept-broken-code)
   caught a broken calculation, a failing test and two unsafe selections hidden
   by cached code. Keep those failures in the qualification suite.
   A [feature-drift replay](verification-plan.md#can-a-check-approve-the-previous-version)
   caught a broken function, an edited test and an unsafe selector after
   same-size edits. Keep the cost of reading fresh code in the comparison.
4. **Design pipelines from scratch and improve delivery.** The [first pipeline trial](verification-plan.md#first-pipeline-trial)
   now proposes a GitHub Actions check for a Python CLI package using uv. The generated
   commands caught eleven failures in disposable local clones. On GitHub the workflow
   retained the tested wheel and blocked the build on a broken assertion.
   [Checking each component](verification-plan.md#did-both-components-run) caught a
   missing consumer even when the other passed. [Testing an installed consumer](verification-plan.md#will-the-installed-wheel-work-for-a-separate-consumer)
   stopped a broken invoice package after its own checks passed.
   [Checking an earlier consumer](verification-plan.md#can-the-packages-change-in-either-order)
   exposed a second failure when both packages changed together.
   [Requiring a named test](verification-plan.md#did-the-critical-test-itself-pass)
   caught five missing receipt checks and two hidden compatibility failures
   using the existing pytest runs. Try this on a project with real required cases.
   [A fresh report for each invocation](verification-plan.md#can-an-old-test-report-pass-a-new-run)
   stopped three stale step results. Checking for missing required test files
   before installation surfaced the problem 5.44 seconds earlier locally.
   [Restarting V2 across builds](verification-plan.md#what-survives-an-interrupted-mapping-run)
   preserved saved work in 35 trials and exposed stale export status on retry.
   [Reserving a checkout before queueing](verification-plan.md#can-two-clients-resume-the-same-job)
   kept competing requests from changing progress. [Saving a batch together](verification-plan.md#can-a-rejected-batch-change-the-map)
   prevented a stopped worker from exporting seven partial results. Importing
   96 module summaries fell from 0.89 to 0.19 seconds at the median locally.
   A [100-push replay](verification-plan.md#would-reusing-a-pass-have-hidden-a-failure)
   showed that reusing a pass when only package code matched would have hidden
   three failures. [Simpler simulation worker startup](verification-plan.md#can-the-simulation-run-faster-and-still-catch-bad-checks)
   saved time in eight local pairs while stricter checks caught five false passes.
   [Ignoring old compiled code](verification-plan.md#can-a-broken-provider-pass-the-rollback-check)
   blocked eight false passes in qualification and recovery. Keep those failures
   in the trial when measuring faster ways to start the checks.
   [Loading tools only where used](verification-plan.md#what-does-each-simulation-check-need-at-startup)
   saved another 0.88 seconds per sampled evaluation in eight more pairs.
   [Sharing the initial review](verification-plan.md#can-portable-review-tests-share-their-setup)
   saved a median 27.8 seconds locally across 23 portable import cases.
   Compare recorded file time and the full wait on later pushes.
   Build once, test the exact artifact, verify delivery and rehearse recovery.
   Test safe reuse, cancellation and balanced
   parallel jobs one at a time. Recheck after the project changes.
5. **Prove the sidekick earns its place.** Compare equivalent work with and without V2.
   Include setup, repair, review and delivery costs. Promote only the pieces that help on
   fresh tasks, through the [shared Application](architecture.md). Retain useful evidence
   and remove redundant machinery within the [source budget](quality-checks.md).

### What continues during this work

Keep the [full-suite comparison](usage.md#compare-a-prediction-with-a-full-pull-request-test-run)
running while we try improvements that preserve all checks. As of the 28 December review,
**0 of 30** distinct pull requests met the narrower-selection requirement. Pushes and full
picks cannot fill the gap. Keep full checks on main and nightly. The
[conditions for skipping work](verification-plan.md#when-tests-may-be-skipped) apply before any
project switches.

The [November plan and trial history](test-reach-plan.md) retain the original phase numbers.
Phases 1–2 produced the recording and replay tools. Continue phase 3 observation while testing
the next ideas in order. Use the earlier boundary and advice experiments from phases 4–6.
Keep new advice, review, workflow and dashboard features in experiments until phase 7 shows
which help. The live model trial still needs a spending limit. Phase 8 concerns
skipping tests. It does not block experiments that keep them all. Changes to another project's
CI and publication of a release remain separate maintainer decisions.

## Evidence behind the choices

The [December study](agent-workflows-and-ci-2026-12-28.md) links the original playbooks,
code and runs. We will test three practices against our own results.

- **gstack** measures what holds up a build and checks the evidence before reusing results.
  Measure the slowest required sequence and reject stale or incomplete evidence.
- **pstack** captures behavior before a refactor and checks the result through the real product.
  Give the developer a repeatable demonstration of the promise being preserved.
- **Matt Pocock’s skills** start from the public interface and focus on frequently changed code.
  Move known private callers together. For independently upgraded consumers, support both
  forms during migration and verify the remaining callers before retiring the old form.

The [original large-repository trial](real-repository-plan.md) and
[earlier comparison with unaided agents](chronoweave-exploratory-results-2026-11-11.md)
explain why the tests include the cost of repairs and later changes.
