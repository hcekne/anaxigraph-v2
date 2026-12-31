# AnaxiGraph

**AnaxiGraph helps AI agents and humans build better software, build it faster, and make every subsequent change easier, safer and cheaper to deliver.**

Use it to find where a change belongs, see who depends on that code and choose a useful first
test. The [product roadmap](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/roadmap.md)
shows how we plan to help teams design faster CI/CD pipelines and safely rebuild components.

It combines a compact code graph with concise module explanations, focused architectural and
pattern reviews, implementation-blind Fresh Eyes designs, and CI/CD guidance. Use the module table
and dependency views yourself, or connect an agent through MCP. Both use the same saved understanding.

AnaxiGraph maps Python, JavaScript and TypeScript. A recorded pytest run shows which tests
used a file. Version 1.2.0 also suggests regression tests for a plan, estimates the checks
needed for the whole checkout and flags gaps in a CI review.
[Read the 1.2.0 release notes](https://github.com/hcekne/anaxigraph-v2/releases/tag/v1.2.0).

The [1.3.0 candidate](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/releases/1.3.0.md)
can also find tests that describe your task across package boundaries, locate a quoted
command or flag, and highlight project checks to inspect before a long run.

## Start with uv

With [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer, try [AnaxiGraph 1.2.0](https://pypi.org/project/anaxigraph/1.2.0/).

```bash
uvx --from 'anaxigraph>=1.2.0,<2' anaxigraph scan --repo /absolute/path/to/your/repo
uvx --from 'anaxigraph>=1.2.0,<2' anaxigraph serve --repo /absolute/path/to/your/repo
```

Open <http://127.0.0.1:8766>. The structural map is available after scanning. Start **Mapping**
to add semantic understanding, after authenticating your installed Codex or Claude CLI.
The dashboard lets you choose models, reasoning effort and parallel workers.
Always give `--repo` explicitly so the intended checkout is analyzed.

For a persistent command, install once and upgrade when needed:

```bash
uv tool install 'anaxigraph>=1.2.0,<2'
anaxigraph scan --repo /absolute/path/to/your/repo
uv tool upgrade anaxigraph
anaxigraph --version
```

Restart processes using the upgraded tool. Before relying on a test selection, refresh
older recordings with the new recorder and a full test run. Users of 0.9.x should
follow the upgrade guide first.

## Connect a coding agent

Replace the repository path in your MCP client's configuration:

```json
{
  "mcpServers": {
    "anaxigraph": {
      "command": "uvx",
      "args": [
        "--from", "anaxigraph>=1.2.0,<2", "anaxigraph",
        "mcp", "--repo", "/absolute/path/to/your/repo"
      ]
    }
  }
}
```

A running dashboard also serves MCP at `http://127.0.0.1:8766/mcp`. Verify that the agent can call
`scan` and `prepare_change`; some clients require explicit authorization for MCP tools.
See [connection and remote-access instructions](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/usage.md#connections).

## Recommended routine

| When | Use AnaxiGraph to |
| --- | --- |
| First use or a fresh checkout | Scan and run Mapping. Reuse compatible records carried through Git. |
| Each substantial coding task | Prepare the change, inspect relevant owners/contracts, then assess the plan. |
| After editing | Run appropriate project checks and validate against the original task baseline; the map refreshes automatically. |
| A completed feature or meaningful refactor | Run Patterns to look for better boundaries, packages, tests and applicable patterns. |
| A milestone, architectural change, or weekly on an active project | Run Fresh Eyes for three alternative designs based on functionality. |
| Component, shared-build or pipeline changes | Review the pipeline and compare the predicted test selection with a full run. |

Mapping refreshes changed understanding; compatible unchanged analyses are reused. Patterns includes
architecture scouts and CI/CD review; Fresh Eyes is separate. Recommendations are proposals to
investigate, while project checks establish whether the implementation works.
[The usage guide](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/usage.md) includes an `AGENTS.md` instruction block and details on preparing,
assessing and validating changes.

## Carry the understanding with your code

Completed workflows export portable understanding to **`anaxigraph/record.json`**. Commit that
folder to share compatible analyses between development machines and scheduled cloud jobs.
Keep the local `.anaxigraph-v2/` cache out of Git. Ordinary structural scans do not publish a record;
use `anaxigraph export --repo /absolute/path/to/your/repo` after manual analysis submissions.

Legacy 0.9.x records are not imported automatically. Back up existing state before a new export;
see the [upgrade guide](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/usage.md#upgrading-from-09x).

## Read further

Maintainer source installations include an **Evals & Benchmarks** dashboard when working on
AnaxiGraph itself. It displays task evidence and measured campaign reports. The [prototype integration notes](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/google-prototype-integration.md)
describe the new scenario catalog, regression tests and their qualification status.

- [Usage and upgrade guide](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/usage.md)
- [1.2.0 release record](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/releases/1.2.0.md)
- [Component architecture principles](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/component-architecture-principles.md)
- [Recording tests and checking predictions](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/usage.md#tests-for-a-change)
- [Architecture and component contracts](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/architecture.md)
- [Measured results and known limits](https://github.com/hcekne/anaxigraph-v2/blob/main/docs/real-repository-plan.md)
- [Architectural outcome experiments](https://github.com/hcekne/anaxigraph-v2/blob/main/experiments/architecture_quality/README.md)

For source development, clone [this repository](https://github.com/hcekne/anaxigraph-v2), run
`uv sync --locked --extra dev`, then `uv run pytest`, `uv run ruff check src tests`, `uv run mypy`
and `uv run python scripts/quality.py`. Use `uv run anaxigraph` in that checkout; the package
commands above need no source clone. Slow checks stay in CI rather than pre-push hooks.
