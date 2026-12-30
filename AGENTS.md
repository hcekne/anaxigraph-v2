Before choosing or launching new work, read docs/steering/CURRENT.md. It overrides the order of work in docs/roadmap.md and older notes.

# Working in AnaxiGraph V2

AnaxiGraph helps AI agents and humans build better software, build it faster, and make every subsequent change easier, safer and cheaper to deliver.

Use the [roadmap](docs/roadmap.md) to choose work. Name the problem for the developer, the
behavior and checks to preserve, and how to tell whether the next change gets easier or faster.
Improving the development cycle and CI/CD pipeline is a product goal in its own right. Test
reach estimates work. Measure actual waiting time, repairs and cost separately.

Develop the 1.x `anaxigraph` PyPI package in this repository. The
[legacy 0.9.x repository](https://github.com/hcekne/anaxigraph) has its own runtime and services.
Keep V2 independent of both.
Build useful capabilities selectively rather than restoring every legacy feature.

Use GPT-6.1 Sol with high reasoning effort as the default coding agent. Record explicit overrides
and the actual settings when available. This coding preference does not replace the product's
separate mapping, screening and architectural-review model profiles or historical trial records.

Commit and push directly to `main` when finishing authorized work. Keep slow checks in CI,
not pre-push. Exercise file-writing automation end to end. Distinguish local checks, CI,
live model results, deployment and publication. Do not publish a release unless requested.

Use this checkout's uv environment:

```bash
uv sync --locked --extra dev
uv run pytest
uv run ruff check src tests
uv run mypy
uv run python scripts/quality.py
```

Keep the boundaries in [architecture.md](docs/architecture.md). One Application serves CLI,
MCP and HTTP. Parsing never executes project code. Facts, inferred understanding, proposed
changes and supplied check reports retain distinct provenance. Store current understanding
canonically with bounded retention; portable records carry analyses, not rebuildable caches.

Prefer cohesive components, small public behavioral contracts and independent tests. Local or
separate-repository packages can compose in process. Functions and modular monoliths are valid;
do not manufacture abstractions or services. Shared data/configuration can widen impact even
with unchanged signatures. See [component principles](docs/component-architecture-principles.md).
Ask whether another thousand similar requests would preserve those boundaries. Provider additions
should use capability contracts, with private API/MCP details and focused executable verification;
shared contracts, authorization, state and build inputs must widen the affected scope when needed.

Fresh Eyes receives behavior only, without source identities or topology, and retains three
alternatives. Default Patterns screen cheaply, review selected opportunities, and include
architecture scouts plus CI/CD. Preserve explicit exhaustive/selected reviews and portable
identities. Material review findings need adopt/defer/reject reasons; structural observations such
as a closed family are advice and never a gate. Decisions do not prove implementation.

Use the [recommended routine](docs/usage.md): prepare a substantial task, inspect and assess
its plan, then check and validate against the original baseline; the map follows the checkout,
so no scan is needed between edits. Run Patterns, Fresh
Eyes or a CI review when the maintainer asks for one or you want a second opinion on the area you
are changing; nothing schedules them. Judge usefulness through actual coding outcomes
and feedback from agents. Keep the README introductory and link deeper operational details.
Respect `completion_allowed`: resolve blocked or incomplete CI evidence before reporting a change
complete. Keep consumer obligations when narrowing checks; passing local tests alone is insufficient.

Work within the current source budget. Simplify duplicated machinery before adding layers;
do not silently raise limits or pack code to game the count. Report measured size changes.
