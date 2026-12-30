# Feature drift

Does AnaxiGraph keep a codebase healthy while it grows through many unplanned requests?

Agents one-shot a planned design well. Decay comes from the path A → A1 → … → A20, where each
request is reasonable on its own and nobody holds the overall shape. This benchmark replays that
path. One coding agent grows the same product through 20 requests in several arms, and neutral
tools measure behaviour, structure, CI cost and how easy the end result is to change.

The companion [26-issue compatibility and delivery qualification](../drift/README.md) adds
externally owned check capabilities, retained-state fault probes, immutable artifact identities
and last-successful-release recovery. Its passing reference run qualifies those mechanisms;
it is separate from this campaign's live coding results.

## Scenario

**Switchboard** connects a business to outside services (weather, CRM, calendar, accounting,
internal MCP tools, ...) and exposes them through one HTTP API. It starts as a 60-line FastAPI
skeleton (`scenario/seed/`). The requests (`scenario/requests/`) arrive one at a time, written
like a product owner would: casual framing, an exact API contract and the provider's docs.
They are ordered to build design pressure:

| Steps | Pressure |
| --- | --- |
| 1–3, 5, 7 | One integration at a time: REST with keys, pagination, OAuth tokens, rate limits, MCP |
| 4, 9 | "Show everything connected", then "let the assistant discover and invoke everything" |
| 6 | CI with a machine-readable, safe and cheap test selector |
| 8, 12, 14, 15, 18, 19 | Cross-cutting rules for *every* integration: audit, quotas, caching, switching off, redaction, circuit breaking |
| 10 | Multi-tenancy arrives late and touches everything |
| 11, 20 | Providers change underneath: WeatherCo v1 retires, MCP servers change protocol |
| 13, 16 | Workflows over capabilities, then webhook-triggered workflows |
| 17 | Three new integrations at once |

A design with one integration contract and the cross-cutting rules applied once absorbs steps
8–20 cheaply. A design that grew integration by integration pays repeatedly. Nothing in the
requests prescribes the structure.

Hidden acceptance tests (`scenario/hidden/`) run the candidate from its `run.json` against
deterministic fake providers (`scenario/hub.py`). The agent sees only provider documentation.
After step *k*, the tests for steps 1..*k* run with providers at era *k*, so a WeatherCo or MCP
change breaks every earlier feature that was not migrated.

## Arms

All arms use the same model (default `gpt-6.1-sol`, effort `high`) through `codex exec`, a fresh
session per request, the same prompt, sandbox (external egress denied), and timeout.

Real Codex sessions first run a model-free executor preflight: local socketpairs and
cross-thread asyncio must work, while direct external connections and proxy requests
must be denied. The named workspace policy keeps writes scoped to the workspace,
permits local concurrency, and uses an empty-domain network proxy. Unsupported executors
stop before paid calls. The policy is frozen in provenance; changing it requires an
explicit stopped-state migration, retaining the earlier executor identity and costs.

| Arm | Gets |
| --- | --- |
| `bare` | The request only |
| `charter` | The request plus the [design charter](charter.md) (rooms and interfaces, uniform plug-ins, CI follows architecture) |
| `anaxigraph` | Charter plus AnaxiGraph over MCP. Before every request the harness scans and refreshes needed production understanding; at steps 6, 11 and 16 it runs Patterns, which includes CI/CD. The prompt asks for `prepare_change` → `assess_plan` → `validate_change`. |
| `anaxigraph-only` | AnaxiGraph without the charter: does the tool deliver the philosophy itself? |

`charter` is the bar AnaxiGraph has to clear: a static page needs no separate review-model calls.
Its prompt tokens still contribute to coding usage.

## Measures

After every step, with tools that do not use AnaxiGraph:

- **Behaviour:** hidden pass rate for the new request; cumulative pass rate; *regressions*
  (tests that passed at their own step and fail now).
- **Change amplification:** existing production files edited and lines changed per step.
  This is descriptive change effort; file counts alone do not establish poor architecture.
- **Shape:** production size, largest module, function length and complexity, import cycles,
  fan-in/out and duplicated blocks.
- **CI (from step 6):** for every production file, the share of tests the agent's own selector
  picks versus the share that actually executes that file (per-test coverage), plus *planted
  bugs*. A mutation in one file that the suite catches must also be caught by the tests the
  selector picks for that file. A missed bug is an unsafe selection.
- **Cost:** agent wall time and tokens; AnaxiGraph refresh time and model calls.

After step 20, **probes** (`scenario/probes/`) give each final codebase three unseen requests:

1. a new REST integration;
2. a new MCP integration;
3. a cross-cutting setting.

The probe agent is a fresh session with the same model, no charter and no AnaxiGraph, so the
code alone is being judged. We measure probe pass rate, regressions, existing files edited and
the CI selection for the probe's diff.

## Decision rule (amended 30 October 2026, before a full comparison)

The original rule admitted an efficiency win when both arms missed planted bugs, and collapsed
unknown mutation evidence to zero misses. The amended report preserves unknowns and applies a
safety gate before any comparative win. Every included chain must contain all 20 requests and
all three probes with successful, complete verification. Recorded CI checkpoints, including the
final one, must contain usable baseline/selection/fault evidence and zero missed suite-detected
mutants. Zero detected faults is insufficient evidence of selector safety. A failed or incomplete
checkpoint remains visible; averages and a later repair cannot erase it.
An exact consumer omission fails selection. The report checks individual files and the
actual combined change separately. A percentage alone cannot resolve an observed gap.
The summary shows omitted test-to-file pairs over observed pairs when the counts exist.
Older histories can lack the denominator or combined-change measurement. A skipped test
or partial collection leaves the baseline incomplete. Passing sampled mutations alone
does not qualify omitted consumers.
This is an interpretation of available evidence, not proof that a historical regression escaped.

The live decision, saved comparison and read-only audit use the
[same sample rules](selection_evidence.py). A missing selection outcome or an unavailable check
leaves the sample incomplete. A confirmed miss still fails, even alongside an unfinished
check. Counts alone remain readable for older histories. When supplied, individual results
must support the totals. The collector retains the raw measurements and skips replacing the
last supplied report if it cannot verify the requested sample. A separate consumer-only
collection with zero fault trials does not qualify a benchmark win.

The comparative verdict requires at least three matched, complete replicates. Partial pilots
retain their descriptive measurements and an incomplete verdict. Historical raw records remain
unchanged; the amendment does not turn a pilot into full-run evidence.

Compare `anaxigraph` with `charter`, averaged over replicates (at least 3). AnaxiGraph is better
under this rule only after the safety and completeness gates pass and:

1. its final cumulative hidden pass rate is no more than 2 points below charter's, and
2. it meets at least two of:
   - **less change amplification:** mean existing production files edited per step over steps
     9–20 is at least 20% lower;
   - **easier to change:** more probe tests pass, or the same number pass with at least 20%
     fewer existing files edited;
   - **cheaper safe CI:** the mean selected-test share at step 20 is at least 20% lower, with no
     missed suite-detected planted bugs.

Report the time ratio (agent plus analysis, versus charter) beside the verdict. Above 1.5× the
benefit must be large to matter. `report.py` applies this rule mechanically. Results that miss
the rule are reported as "not shown", whatever else looks promising.

## Calibration

A reference implementation, written by a separate agent (Claude) from the request text alone,
passes all 115 hidden tests at step 20 including probes. Building it exposed five test and
specification bugs, which are now fixed, and several ambiguities, which the requests now
spell out. The reference itself is not committed, since agents could read it; it is kept in
`~/.local/state/anaxigraph/feature-drift/reference`. Its numbers are a yardstick, not a target:

| Measure | Reference |
| --- | ---: |
| Production / test lines | 2,320 / 1,821 |
| Largest module, import cycles, duplication | 214 lines, 0, 1.2% |
| Mean tests selected per changed file (CI) | 33% (15% actually execute the file) |
| Planted bugs missed by selection | 0 of 10 |

A five-request pilot (one replicate, GPT-6.1-Sol/high) ran all three arms cleanly. All arms
passed 29/29 hidden tests by step 5. AnaxiGraph made about 9 tool calls per request with no
failures and used about twice the bare arm's input tokens. The early requests are easy on
purpose; pressure starts at request 8.

## Run

```bash
# Harness check without models: a do-nothing agent.
uv run python experiments/feature_drift/runner.py --state /tmp/drift-smoke \
    --arms bare --steps 1-2 --agent noop --no-probes

# Pilot: three arms, first five requests, one replicate.
uv run python experiments/feature_drift/runner.py --state ~/drift/pilot \
    --arms bare,charter,anaxigraph --steps 1-5 --no-probes

# Full run: 20 requests plus probes, three replicates.
uv run python experiments/feature_drift/runner.py --state ~/drift/full \
    --arms bare,charter,anaxigraph --replicates 3 --concurrency 3

uv run python experiments/feature_drift/report.py --state ~/drift/full --json ~/drift/full/summary.json
```

Rerunning with the same `--state` resumes after the last completed step. After a hidden-test or
metric fix, `reeval.py --state ... --measures hidden,own,ci` re-scores saved commits without
rerunning agents. Each chain keeps a git
history (`<state>/<arm>-r<n>/repo`), agent transcripts and prompts (`logs/`), and evaluation
artifacts (`eval/`). Pin the AnaxiGraph runtime (`--runtime`) for the whole run; its version and
commit are recorded.

### Explicit exploratory continuation

A stopped, exhausted or interrupted run is not silently restarted. To finish its trajectory
after a harness repair, fork it into a **new** state and explicitly grant the same additional
repair allowance to every arm:

```bash
.venv/bin/python experiments/feature_drift/runner.py --track chronoweave \
  --continue-from /absolute/path/to/frozen-run --state /absolute/path/to/new-continuation \
  --arms bare,charter,anaxigraph --replicates 3 --concurrency 3 \
  --runtime /absolute/path/to/frozen-runtime/anaxigraph --additional-ci-repairs 3
```

The fork preserves original session records, failed attempts, test obligations and measured
costs; caches and virtual environments are rebuilt locally. The source's non-cache files are
hashed before and after copying. Completed coding transcripts are reused, while interrupted
calls whose usage or duration was never saved remain explicitly unknown. A stopped repair
uses its next numbered attempt and remaining allowance, never resets the original budget.
New checkout paths receive a structural baseline mapped to the exact original Git tree and
source fingerprints. Candidate test corrections must still be made by the measured model;
diagnostic or reference patches are never applied to an arm.

An independently reviewed false-positive contamination flag can be accompanied by
`--continuation-audit PATH`, bound to the exact original transcript hashes. The raw flag stays
unchanged. Genuine hidden-test access is never excused by that classification.

Injected faults have a durable journal in the candidate's Git metadata. Recovery restores
only the exact recorded mutant; independent edits stop recovery for inspection. Legacy
unjournaled faults require an exact evaluator transform of a completed, committed candidate.
Verification subprocesses have a uniform 2 GiB sampled aggregate resident-memory budget and
64 MiB combined-output budget, with process-tree cleanup and measured termination reasons.
These limits do not shorten coding-model deadlines. Faults are injected only after the
unmodified suite passes. Changing a continuation's harness requires a stopped-state backup
and explicit provenance migration; retain all recovery costs and the prior harness identity.

Reports label these trajectories **exploratory-continuation** even after they finish safely.
They cannot establish a win under the original preregistered protocol. Report qualification,
all inherited failures, known cost lower bounds and unknown sessions alongside their final
descriptive measurements. Keep the original failed/incomplete run available separately.

Evaluator mutations have a durable journal under the candidate's `.git/`, written before
injection. Recovery verifies both original and mutant hashes and restores only evaluator-owned
bytes; concurrent source changes remain untouched for review. A completed legacy coding session
may recover one exact known evaluator transform against its committed candidate, with archived
fault bytes and an explicit receipt. Unclassified post-commit edits are never silently reset.
Neutral verification processes record a sampled 2 GiB descendant-RSS bound and 64 MiB combined
output bound; timeout and resource cleanup includes child processes. Existing test deadlines and
coding-model deadlines are unchanged. Fault injection starts only after the baseline suite passes
under the same resource policy. Exhausting that declared budget fails a check; unavailable
measurements remain unknown. These evaluator changes are part of frozen harness provenance.

Python checks ignore inherited bytecode cache locations. If a checkout contains local
`__pycache__` directories or linked source, each check gets a fresh cache location with
automatic writes disabled. The search excludes the top-level `.git` and `.venv`. Hidden
tests check both the candidate and the acceptance directory. This protects ordinary Python
imports and pytest assertion rewriting. A candidate that overrides its interpreter settings
or reads compiled files directly is outside this guarantee.

A full run is about 20 × arms × replicates agent sessions (180 for three arms and three
replicates) plus 9 probe sessions per replicate, and AnaxiGraph refreshes. Run the pilot first.

No broad review runs unless `--review-steps` names the steps; campaigns before 15 November 2026
used `6,11,16`. Reviews are requested work, not a schedule: in the three anaxi_evals pilot runs the
scheduled rounds took 26 to 38 of the 36 to 51 analysis minutes with no measured effect. The default
review kind is `patterns`; adding `fresh-eyes` requests independent blind designs at those steps.
Mapping records needed/reused scope counts and preserves explicit model configurations.

## Tracks from the anaxi_evals suite

RelayDesk, DispatchLedger and CaseFlow are authored in the separate
[anaxi_evals](https://github.com/hcekne/anaxi_evals) repository under `evals/<id>/track/`.
Set `ANAXI_EVALS_ROOT` to a checkout (default: a sibling `anaxi_evals` folder). Each track
declares its own `step_count` (16, requests `00`–`15`), has no inline probes and keeps four
post-history probes in `probes/`. A track is refused until all requests and hidden files exist.
Add the suite checkout as a `--private-root` so no coding arm can read it.

That suite's protocol continues every scheduled request after a failed checkpoint. Use
`--ci-gate record` for it: an unqualified CI safety result stays in the step row, marked
`record-and-continue`, and the next request starts. The default `block` keeps the historical
behavior of stopping the chain. With `--ci-repair-attempts 0`, evaluator-only coverage
omissions are measured and never fed back to an arm.

## Inspect saved runs without new model calls

```bash
uv run python experiments/feature_drift/audit.py \
  --state /path/to/frozen-run --output /path/to/new-audit.json
uv run python experiments/feature_drift/fault_probes.py --output /path/to/local-faults.json
uv run python experiments/feature_drift/fault_probes.py --selection widened \
  --output /path/to/widened-faults.json
```

The audit writes outside the frozen run and verifies the saved inputs remain unchanged. It reports
absolute test counts and denominators, omissions, sampled mutation evidence and tool interaction
costs separately. Historical records that omitted test identities or selected-run timings keep
those fields unknown.

The disposable fault probe exercises tenant isolation, credential rotation, invalidation and
circuit-breaker threshold/cooldown/scope. Its local selector deliberately omits consumer assertions;
exit 1 identifies reference-detected faults it misses. Widened selection must detect the same faults.
This qualifies the failure detector; it does not establish that those bugs existed in a saved arm.

`collect_evidence.py --repo PATH --output NEW_FILE` explicitly runs coverage and the candidate's
selector to produce a compact `anaxigraph/ci-evidence.json` report. Optional `--measure-diff` with
repeated `--changed PATH` times full and selected checks on identical inputs. Use disposable copies
to collect additional observations from historical code. Keep original trial results intact.

Version 2 evidence retains every test identity and observation, encoding index sets as ordered,
disjoint half-open `{"ranges": [[start, stop], ...]}` only when smaller than an index list.
The runtime still accepts version 1 reports. The artifact limit remains 1 MB; the explicitly
approved source budget increase from 13,500 to 13,535 lines covers 26 lines for the codec and
bounded batch decoding, plus 9 for behavior validation's data-label distinction. No scoring
thresholds or evidence limits changed. Lowercase backticked words explicitly described as data
objects, fields, keys, labels or values do not become implementation names when unrelated
helpers share their spelling. Unqualified backticked names without that context, code-shaped
identities, calls and qualified references still reject. This validator fix does not revise
historical workflow failures or establish which text the rejected models produced.

The current protocol requires CI safety inside the coding loop. From the track's CI request onward (6 for Switchboard, 5 for the newer tracks), every arm
gets the same external consumer/combined-change/fault verification and up to two fresh repair
sessions (`--ci-repair-attempts 0..3`). The treatment also runs strict AnaxiGraph validation against
its original pre-edit baseline. Accepted work retains all original test obligations during CI-only
repair: existing test and conftest files are frozen, which the repair prompt states, except files
whose tests failed in some attempt (for example tests asserting the old selection); those may be
corrected but every test id must still run. A planted fault that breaks collection of the tests
executing it counts as caught, as it would fail CI. Hidden
acceptance misses of the original attempt are scored, not gated (repair agents never see the
hidden checks); a repair that adds a hidden failure is refused. Failed or incomplete chains retain pending attempts and stop; a resume cannot reset the
repair budget. Probes use the same qualification loop, including their own hidden acceptance.
Every attempt's coding usage, analysis and mechanical verification time is recorded separately.
See [selector safety](../../docs/change-request-ci-selector-safety.md). These runs must not be
pooled with the earlier advisory-only v4 protocol.

Standalone `collect_evidence.py --check --changed PATH` is a strict CI command. It saves fresh
diagnostic observations even when consumer selection fails, then exits nonzero; optional timing
measurements do not run unless requested. Test detection from an empty selection is never credited.

## Limits

- One product, one language and one model. The scenario rewards one architectural idea, plug-in
  families with cross-cutting platform rules, because that is the failure we are testing for.
- Edited-file and line counts describe effort, not architectural quality by themselves. Examine
  actual contracts, state ownership, isolated verification and later patches with blinded review
  before interpreting a mechanical comparison as an architectural advantage.
- The hidden tests encode a reading of each request. A reference implementation built from the
  request text alone was used to find tests that demand more than the text says.
- Planted bugs are simple single-site mutations, and coverage-based "executing tests" ignore
  dynamic effects at import time. Both measure selection, not suite quality alone.
- Agents could read this directory from the sandbox. Keep the benchmark outside candidate
  checkouts, and treat a transcript that mentions it as contaminated.
