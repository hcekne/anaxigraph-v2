"""CI declarations are bounded evidence, never executable project configuration."""

import json

import pytest

from anaxigraph.analysis.delivery import capture_coverage
from anaxigraph.indexing import index
from anaxigraph.indexing.ci_evidence import (
    MAX_BYTES,
    MAX_FILES,
    MAX_JOBS,
    capture_ci_evidence,
    local_workflows,
)
from anaxigraph.indexing.redaction import redact


def write(root, files):
    for path, value in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(value)
    return index(root).snapshot.files


def test_setup_follows_every_job_beyond_the_ci_review_preview(tmp_path):
    entry = ".github/workflows/check.yml"
    other = ".github/workflows/unit tests.yaml"
    jobs = "".join(f"  j{i}: {{steps: [{{run: test}}]}}\n" for i in range(MAX_JOBS))
    files = write(
        tmp_path,
        {
            entry: (
                "# coding: base64\n"
                f"jobs:\n{jobs}"
                "  external: {uses: team/repo/.github/workflows/test.yml@v2}\n"
                f"  local: &checks {{uses: './{other}'}}\n"
                "  same: *checks\n"
            ),
            other: "jobs: {suite: {steps: [{run: echo ok}]}}\n",
        },
    )
    assert local_workflows(tmp_path, files, entry) == {entry, other}
    (tmp_path / other).write_text("jobs: {changed: {steps: [{run: echo changed}]}}\n")
    assert local_workflows(tmp_path, files, entry) is None


@pytest.mark.parametrize(
    "source",
    [
        "jobs: [",
        "jobs: null",
        "jobs: {test: {uses: [a]}}",
        "jobs: {test: {uses: omitted, uses: other}}",
        "jobs: {test: {uses: ./.github/workflows/missing.yml}}",
        "jobs: {test: {uses: ./.github/workflows/ci.yml}}",
        "jobs: {test: {uses: ./../other.yml}}",
        "jobs: {test: {uses: '${{ inputs.target }}'}}",
        "jobs: {test: {<<: {uses: ./.github/workflows/other.yml}}}",
        "jobs: {test: &loop {steps: [*loop]}}",
        "jobs: {test: {steps: []}}\n#" + "x" * MAX_BYTES,
    ],
    ids=[
        "malformed",
        "no jobs",
        "not scalar",
        "duplicate",
        "missing",
        "cycle",
        "outside",
        "dynamic",
        "merge",
        "alias loop",
        "oversized",
    ],
)
def test_uncertain_setup_cannot_return_a_partial_workflow_list(tmp_path, source):
    entry = ".github/workflows/ci.yml"
    files = write(tmp_path, {entry: source})
    assert local_workflows(tmp_path, files, entry) is None


def test_setup_chain_over_budget_keeps_all_workflows_in_scope(tmp_path):
    paths = [f".github/workflows/{n}.yml" for n in range(MAX_FILES + 1)]
    sources = {
        path: f"jobs:\n  check:\n    uses: ./{paths[i + 1]}\n" for i, path in enumerate(paths[:-1])
    }
    sources[paths[-1]] = "jobs: {test: {steps: [{run: pytest}]}}"
    files = write(tmp_path, sources)
    assert local_workflows(tmp_path, files, paths[1]) == set(paths[1:])
    assert local_workflows(tmp_path, files, paths[0]) is None


def test_github_jobs_triggers_commands_and_package_scripts_are_real_declarations(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": """on:
  pull_request:
    paths: ['src/**']
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true
defaults:
  run:
    working-directory: packages/payments
jobs:
  payments:
    strategy:
      matrix:
        python: ['3.11', '3.12']
    steps:
      - uses: actions/cache@v4
        with:
          path: .venv
          key: deps-${{ hashFiles('uv.lock') }}
      - run: uv run pytest tests/payments
  release:
    needs: [payments]
    if: github.ref == 'refs/heads/main'
    timeout-minutes: 10
    steps:
      - run: uv build
""",
            "package.json": json.dumps(
                {
                    "scripts": {
                        "test": "npm test --workspaces",
                        "test:payments": "vitest packages/payments",
                    }
                }
            ),
            "src/index.js": "throw new Error('never executed');",
        },
    )
    result = capture_ci_evidence(tmp_path, files)
    assert capture_ci_evidence(tmp_path, files, [])["pipelines"] == result["pipelines"]
    pipeline = result["pipelines"][0]
    assert pipeline["status"] == "parsed"
    assert pipeline["triggers"]["pull_request"]["paths"] == ["src/**"]
    assert pipeline["concurrency"]["cancel-in-progress"] == "true"
    payments, release = pipeline["jobs"]
    assert release["needs"] == ["payments"]
    assert release["timeout-minutes"] == "10"
    assert payments["strategy"]["matrix"]["python"] == ["3.11", "3.12"]
    assert payments["steps"][1]["run"] == "uv run pytest tests/payments"
    assert payments["steps"][1]["working_directory"] == "packages/payments"
    assert payments["steps"][0]["with"]["path"] == ".venv"
    assert result["package_scripts"]["scripts"][0]["command"] == "npm test --workspaces"
    assert result["source_files"][0]["line_count"] == 26
    assert result["timings"] == {"status": "not_supplied"}


def test_secrets_environment_and_credential_urls_never_leave_capture(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yaml": """env:
  PRIVATE_VALUE: topsecretvalue
jobs:
  check:
    env:
      EXTRA: privatevalue
    steps:
      - run: API_KEY=hardcoded123 npm test
      - run: FOO=opaquevalue npm test
      - run: curl https://user:xyz987@example.com
      - uses: actions/upload-artifact@v4
        with:
          name: result
          password: notexposed
          arbitrary: notexposed2
""",
            "package.json": json.dumps(
                {"scripts": {"test": "OTHER=hiddenvalue npm test", "login": "password=hiddenpass"}}
            ),
        },
    )
    encoded = json.dumps(capture_ci_evidence(tmp_path, files))
    for value in (
        "topsecretvalue",
        "privatevalue",
        "hardcoded123",
        "opaquevalue",
        "xyz987",
        "notexposed",
        "hiddenvalue",
        "hiddenpass",
    ):
        assert value not in encoded
    assert "[value omitted]" in encoded
    assert "[URL omitted]" in encoded


def test_local_reusable_workflows_and_composite_actions_are_followed_but_remote_is_opaque(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/main.yml": "jobs:\n  local:\n    uses: ./.github/workflows/common.yml\n  remote:\n    uses: vendor/repo/.github/workflows/test.yml@v1\n",
            ".github/workflows/common.yml": "jobs:\n  test:\n    steps:\n      - uses: ./.github/actions/check\n",
            ".github/actions/check/action.yml": "runs:\n  using: composite\n  steps:\n    - run: npm test\n      shell: bash\n",
        },
    )
    result = capture_ci_evidence(tmp_path, files, [".github/workflows/main.yml"])
    assert [item["id"] for item in result["local_references"]] == [
        ".github/workflows/common.yml",
        ".github/actions/check/action.yml",
    ]
    assert result["local_references"][1]["steps"][0]["run"] == "npm test"
    assert len(result["source_files"]) == 3
    assert not capture_coverage(result)["partial_evidence"]


@pytest.mark.parametrize(
    "source",
    [
        "jobs: [",
        "not-a-mapping",
        "jobs: {}\njobs: {}",
        "jobs: &loop {test: *loop}",
        "jobs: " + "[" * 40 + "x" + "]" * 40,
    ],
)
def test_invalid_or_hostile_yaml_is_explicitly_unknown(tmp_path, source):
    files = write(tmp_path, {".github/workflows/ci.yml": source})
    pipeline = capture_ci_evidence(tmp_path, files)["pipelines"][0]
    assert pipeline["status"] == "unknown"
    assert "reason" in pipeline


def test_unsupported_missing_and_truncation_are_distinct(tmp_path):
    files = write(tmp_path, {"Jenkinsfile": "pipeline { stages {} }"})
    assert capture_ci_evidence(tmp_path, files)["pipelines"][0]["status"] == "unsupported"
    assert capture_ci_evidence(tmp_path, {})["pipelines"][0]["id"] == "project"
    sources = {f".github/workflows/{i:02}.yml": "jobs: {}" for i in range(MAX_FILES + 1)}
    sources[".github/workflows/00.yml"] = "jobs:\n" + "".join(
        f"  j{i}: {{steps: []}}\n" for i in range(MAX_JOBS + 1)
    )
    files = write(tmp_path, sources)
    result = capture_ci_evidence(tmp_path, files)
    assert result["pipelines_truncated"] is True
    assert result["pipelines"][0]["jobs_truncated"] is True
    assert len(result["pipelines"][0]["jobs"]) == MAX_JOBS
    (tmp_path / ".github/workflows/00.yml").write_text("#" * (MAX_BYTES + 1))
    oversized = capture_ci_evidence(tmp_path, files)["pipelines"][0]
    assert oversized["status"] == "unknown" and oversized["line_count"] is None


def test_exact_snapshot_identity_and_regular_paths_are_required(tmp_path):
    path = ".github/workflows/ci.yml"
    files = write(tmp_path, {path: "jobs: {}\n"})
    (tmp_path / path).write_text("jobs: {changed: {}}\n")
    with pytest.raises(ValueError, match="changed after mapping"):
        capture_ci_evidence(tmp_path, files)
    (tmp_path / path).unlink()
    (tmp_path / "outside").write_text("jobs: {}\n")
    (tmp_path / path).symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError, match="could not be captured"):
        capture_ci_evidence(tmp_path, files)
    for filters in ([path, path], ["../elsewhere.yml"], "not-a-list"):
        with pytest.raises(ValueError, match="pipeline_paths"):
            capture_ci_evidence(tmp_path, files, filters)


def test_local_ci_selectors_are_captured_without_execution(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: python scripts/select_tests.py && ./run-tests.sh\n",
            "scripts/select_tests.py": "raise RuntimeError('do not run or share this source')\n",
            "run-tests.sh": "printf 'not executed'\n",
        },
    )
    before = capture_ci_evidence(tmp_path, files)
    assert [item["path"] for item in before["script_references"]["files"]] == [
        "run-tests.sh",
        "scripts/select_tests.py",
    ]
    assert "do not run or share" in json.dumps(before)
    assert all(item["status"] == "captured" for item in before["script_references"]["files"])
    (tmp_path / "scripts/select_tests.py").write_text("print('changed selector')\n")
    after = capture_ci_evidence(tmp_path, index(tmp_path).snapshot.files)
    assert before["script_references"] != after["script_references"]
    assert redact("FOO=privatevalue uv run pytest") == "FOO=[value omitted] uv run pytest"


def test_script_capture_follows_local_selector_import_and_redacts_credentials(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: python tools/run_ci.py\n",
            "tools/run_ci.py": "from select_tests import select\nAPI_KEY='private-secret'\nraise RuntimeError('not executed')\n",
            "tools/select_tests.py": "def select(paths):\n    return ['tests/contracts']\n",
        },
    )
    result = capture_ci_evidence(tmp_path, files)
    scripts = {item["path"]: item for item in result["script_references"]["files"]}
    assert set(scripts) == {"tools/run_ci.py", "tools/select_tests.py"}
    assert "return ['tests/contracts']" in scripts["tools/select_tests.py"]["source"]
    assert "private-secret" not in json.dumps(result)
    assert scripts["tools/run_ci.py"]["redacted"]
    assert capture_coverage(result)["partial_evidence"]


@pytest.mark.parametrize(
    "command",
    ["python -m ci.check", "uv run python3.12 -m ci.check arg", "bash jobs/start.sh"],
)
def test_local_module_command_finds_the_check_and_its_helper_in_the_job_directory(
    tmp_path, command
):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": f"""jobs:
  verify:
    steps:
      - run: {command}
        working-directory: invoice
""",
            "invoice/jobs/start.sh": "uv run python -m ci.check verify \\\n  --all\n",
            "invoice/ci/__init__.py": "raise RuntimeError('do not import')\n",
            "invoice/ci/check.py": "from . import contract\nfrom .helpers import run\n",
            "invoice/ci/contract.py": "assert False, 'wrong invoice total'\n",
            "invoice/ci/helpers.py": "def run(): pass\n",
            "ci/check.py": "raise RuntimeError('unrelated module')\n",
        },
    )
    result = capture_ci_evidence(tmp_path, files)
    paths = {row["path"] for row in result["script_references"]["files"]}
    expected = {name for name in files if name.startswith("invoice/ci/")}
    if command.startswith("bash"):
        expected.add("invoice/jobs/start.sh")
    assert paths == expected
    assert "wrong invoice total" in json.dumps(result)
    assert not capture_coverage(result)["partial_evidence"]


def test_python_package_command_includes_its_entry_point_and_nested_initializers(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: python3 -m tools.verify\n",
            "tools/__init__.py": "",
            "tools/verify/__init__.py": "",
            "tools/verify/__main__.py": "from ..settings import MODE\nfrom . import taxes\n",
            "tools/verify/taxes/__init__.py": "raise AssertionError('wrong totals')\n",
            "tools/settings.py": "MODE = 'full'\n",
        },
    )
    refs = capture_ci_evidence(tmp_path, files)["script_references"]
    assert {row["path"] for row in refs["files"]} == set(files) - {".github/workflows/ci.yml"}


@pytest.mark.parametrize("start", ["run.sh", "wrapper.sh"])
def test_two_jobs_can_launch_different_local_modules_through_the_same_script(tmp_path, start):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": f"""jobs:
  first:
    steps:
      - run: bash tools/run.sh
  second:
    steps:
      - run: bash {start}
        working-directory: tools
""",
            "tools/run.sh": "python -m checks\n",
            "tools/wrapper.sh": "bash run.sh\n",
            "tools/checks.py": "import invoice\n",
            "checks.py": "import payment\n",
            "tools/invoice.py": "raise RuntimeError('invoice')\n",
            "payment.py": "raise RuntimeError('payment')\n",
            "invoice.py": "raise RuntimeError('unrelated')\n",
            "tools/payment.py": "raise RuntimeError('unrelated')\n",
        },
    )
    refs = capture_ci_evidence(tmp_path, files)["script_references"]
    assert len({row["path"] for row in refs["files"]}) == len(refs["files"])
    assert {row["path"] for row in refs["files"]} == {
        f"tools/{start}",
        "tools/run.sh",
        "tools/checks.py",
        "checks.py",
        "tools/invoice.py",
        "payment.py",
    }


def test_only_visible_literal_module_commands_supply_local_evidence(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": """jobs:
  test:
    steps:
      - run: |
          python -m hidden  # credential
      - run: |
          echo python -m hidden
          python -m hidden${suffix}
          python -m visible
          python -m installed
""",
            "hidden.py": "raise RuntimeError('private marker')\n",
            "visible.py": "raise RuntimeError('visible marker')\n",
        },
    )
    result = capture_ci_evidence(tmp_path, files)
    refs = result["script_references"]
    assert [row["path"] for row in refs["files"]] == ["visible.py"]
    assert refs["unresolved_modules"] == ["installed"]
    assert capture_coverage(result)["script_modules_unresolved"]
    assert "private marker" not in json.dumps(result)


def test_module_entries_beyond_the_script_limit_stay_bounded_and_named(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": "jobs:\n  build:\n    steps:\n      - run: bash launch.sh\n",
            "launch.sh": "python -m checks.run\n" * 2
            + "".join(f"python check{i:02}.py\n" for i in range(17)),
            "checks/run.py": "raise RuntimeError('omitted')\n",
            **{f"check{i:02}.py": "" for i in range(17)},
        },
    )
    result = capture_ci_evidence(tmp_path, files)
    coverage = capture_coverage(result)
    assert coverage["omitted_scripts_total"] == 11
    assert coverage["omitted_scripts"] == [f"check{i:02}.py" for i in range(7, 15)]
    assert len(result["script_references"]["files"]) == 8
    assert "raise RuntimeError" not in json.dumps(result)


def test_script_capture_budgets_and_symlinks_remain_explicit(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: python tools/selector.py\n",
            "tools/selector.py": "#" * 16_385,
        },
    )
    result = capture_ci_evidence(tmp_path, files)
    assert result["script_references"]["files"][0]["status"] == "unknown"
    assert capture_coverage(result)["partial_evidence"]
    path = tmp_path / "tools/selector.py"
    path.unlink()
    external = tmp_path / "external.py"
    external.write_text("print('never execute')")
    path.symlink_to(external)
    with pytest.raises(ValueError, match="could not be captured"):
        capture_ci_evidence(tmp_path, files)


def test_hidden_literal_and_import_cannot_bring_file_contents_back_into_a_review(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: bash run.sh\n",
            "run.sh": "CONFIG=private.json python check.py\n",
            "private.json": '{"hidden": "do not share this configuration"}',
            "check.py": "import secret_settings\nimport visible\n",
            "secret_settings.py": "raise RuntimeError('hidden import')\n",
            "visible.py": "raise RuntimeError('visible but never executed')\n",
        },
    )
    context = capture_ci_evidence(tmp_path, files)
    body = json.dumps(context)
    assert "private.json" not in body and "do not share" not in body
    assert "secret_settings" not in body and "hidden import" not in body
    assert "visible but never executed" in body
    assert capture_coverage(context)["partial_evidence"]


def test_repeated_paths_do_not_use_up_the_script_limit_or_hide_the_next_input(tmp_path):
    scripts = {f"ci/{i}.sh": "bash ci/1.sh\n" for i in range(8)}
    scripts["ci/6.sh"] = "python ci/last.py\n"
    scripts["ci/7.sh"] = "bash ci/1.sh\npython ci/last.py\npython ci/other.py\n"
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n"
            + "".join(f"      - run: bash {path}\n" for path in scripts),
            **scripts,
            "ci/last.py": "raise RuntimeError('outside the budget')\n",
            "ci/other.py": "raise RuntimeError('also outside the budget')\n",
        },
    )
    context = capture_ci_evidence(tmp_path, files)
    refs = context["script_references"]
    assert [s["path"] for s in refs["files"]] == list(scripts)
    assert refs["truncated"] and refs["first_omitted_path"] == "ci/last.py"
    assert refs["omitted_paths_total"] == 2
    assert "outside the budget" not in json.dumps(context)
    assert "ci/last.py" not in {item["path"] for item in context["source_files"]}


def test_scripts_resolve_against_working_directory_and_missing_ones_remain_unknown(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: python selector.py\n        working-directory: tools\n      - run: python missing.py\n        working-directory: '${{ inputs.folder }}'\n",
            "tools/selector.py": "def select():\n    return ['ALL']\n",
        },
    )
    result = capture_ci_evidence(tmp_path, files)
    scripts = result["script_references"]
    assert scripts["files"][0]["path"] == "tools/selector.py"
    assert "return ['ALL']" in scripts["files"][0]["source"]
    assert scripts["unresolved_paths_total"] == 1
    assert capture_coverage(result)["partial_evidence"]


def test_runner_literal_configuration_leads_to_the_actual_selector(tmp_path):
    files = write(
        tmp_path,
        {
            ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: python tools/run_ci.py\n",
            "tools/run_ci.py": 'from pathlib import Path\nCONFIG = Path("ci.json").read_text()\n',
            "ci.json": json.dumps({"select": ["python", "tools/select_tests.py"]}),
            "tools/select_tests.py": 'def select(paths):\n    return ["tests/contracts"]\n',
        },
    )
    result = capture_ci_evidence(tmp_path, files)
    scripts = {item["path"]: item for item in result["script_references"]["files"]}
    assert set(scripts) == {"tools/run_ci.py", "ci.json", "tools/select_tests.py"}
    assert 'return ["tests/contracts"]' in scripts["tools/select_tests.py"]["source"]


def test_yaml_tags_never_construct_python_objects_and_alias_expansion_is_bounded(tmp_path):
    sources = [
        "!!python/object/apply:os.system ['touch injected']",
        "a0: &a0 [x]\n"
        + "".join(f"a{i}: &a{i} [" + ",".join([f"*a{i - 1}"] * 20) + "]\n" for i in range(1, 7))
        + "jobs: {}\n",
    ]
    for source in sources:
        files = write(tmp_path, {".github/workflows/ci.yml": source})
        assert capture_ci_evidence(tmp_path, files)["pipelines"][0]["status"] == "unknown"
    assert not (tmp_path / "injected").exists()


def test_bounded_commands_matrices_and_step_counts_report_incomplete_capture(tmp_path):
    source = (
        "jobs:\n  test:\n    strategy:\n      matrix:\n        item: ["
        + ",".join(str(i) for i in range(21))
        + "]\n    steps:\n"
        + "".join("      - run: " + "x" * 301 + "\n" for _ in range(21))
    )
    files = write(tmp_path, {".github/workflows/ci.yml": source})
    pipeline = capture_ci_evidence(tmp_path, files)["pipelines"][0]
    job = pipeline["jobs"][0]
    assert pipeline["values_truncated"] is True
    assert job["steps_truncated"] is True
    assert len(job["steps"]) == 20
    assert len(job["steps"][0]["run"]) == 300


def test_literal_path_filter_groups_step_ids_and_job_outputs_are_preserved(tmp_path):
    patterns = "".join(f"              - 'packages/render/part{i:02}/**'\n" for i in range(40))
    source = (
        """on: pull_request
jobs:
  changes:
    outputs:
      render: ${{ steps.paths.outputs.render }}
      calculate: ${{ steps.paths.outputs.calculate }}
    steps:
      - id: paths
        uses: dorny/paths-filter@v3
        with:
          filters: |
            render:
"""
        + patterns
        + """            calculate:
              - 'packages/calculate/**'
              - added|modified: 'contracts/calculate.json'
            shared:
              - 'uv.lock'
              - '!docs/**'
  render:
    needs: changes
    if: needs.changes.outputs.render == 'true'
    steps:
      - run: uv run pytest tests/render
"""
    )
    files = write(tmp_path, {".github/workflows/ci.yml": source})
    context = capture_ci_evidence(tmp_path, files)
    pipeline = context["pipelines"][0]
    job = pipeline["jobs"][0]
    filters = job["steps"][0]["with"]["filters"]
    assert job["steps"][0]["id"] == "paths"
    assert job["outputs"]["render"] == "${{ steps.paths.outputs.render }}"
    assert filters["status"] == "parsed" and filters["truncated"] is False
    assert len(filters["rules"]["render"]) == 40
    assert filters["rules"]["calculate"][1] == {"added|modified": "contracts/calculate.json"}
    assert filters["rules"]["shared"] == ["uv.lock", "!docs/**"]
    assert pipeline["values_truncated"] is False
    assert capture_coverage(context)["partial_evidence"] is False


@pytest.mark.parametrize(
    "literal, expected",
    [
        ("${{ inputs.filter_rules }}", "unknown"),
        ("invalid: [", "unknown"),
        ("cycle: &loop [*loop]", "unknown"),
        ("files: [" + ",".join(f"'part{i}/**'" for i in range(101)) + "]", "parsed"),
    ],
)
def test_dynamic_invalid_or_bounded_filter_projection_marks_partial_evidence(
    tmp_path, literal, expected
):
    source = (
        "jobs:\n  check:\n    steps:\n      - uses: dorny/paths-filter@v3\n        with:\n          filters: |\n            "
        + literal
        + "\n"
    )
    files = write(tmp_path, {".github/workflows/ci.yml": source})
    context = capture_ci_evidence(tmp_path, files)
    pipeline = context["pipelines"][0]
    assert pipeline["status"] == "parsed"
    filters = pipeline["jobs"][0]["steps"][0]["with"]["filters"]
    assert filters["status"] == expected
    assert capture_coverage(context)["partial_evidence"] is True
    if expected == "parsed":
        assert filters["truncated"] is True
        assert len(filters["rules"]["files"]) == 100


@pytest.mark.parametrize(
    "step",
    [
        "run: MODE=hidden123 npm test",
        "run: echo test-credential-hidden123",
        "run: curl https://example.com/hidden123",
        "run: [npm, test]",
        "uses: [actions/checkout@v4]",
        "uses: ./.github/actions/missing",
        "uses: ./../outside",
        "run: npm test\n        working-directory: credentials-hidden123",
    ],
)
def test_missing_or_redacted_step_inputs_are_partial(tmp_path, step):
    path = ".github/workflows/ci.yml"
    files = write(tmp_path, {path: f"jobs:\n  checks:\n    steps:\n      - {step}\n"})
    captured = capture_ci_evidence(tmp_path, files)
    assert "hidden123" not in json.dumps(captured)
    assert not captured["local_references"]
    coverage = capture_coverage(captured)
    assert coverage["incomplete_declarations"] == [path]
    assert coverage["partial_evidence"]
    location = coverage["first_incomplete_input"]
    assert location["path"] == path and location["line"] == 4


@pytest.mark.parametrize("level", ["workflow", "job"])
def test_redacted_default_directory_is_partial(tmp_path, level):
    defaults = "defaults: {run: {working-directory: credentials-hidden123}}\n"
    jobs = "jobs:\n  checks:\n"
    source = defaults + jobs if level == "workflow" else jobs + "    " + defaults
    path = ".github/workflows/ci.yml"
    files = write(tmp_path, {path: source + "    steps:\n      - run: npm test\n"})
    captured = capture_ci_evidence(tmp_path, files)
    assert "hidden123" not in json.dumps(captured)
    assert capture_coverage(captured)["incomplete_declarations"] == [path]


def test_missing_local_action_is_attributed_to_its_caller(tmp_path):
    path = ".github/workflows/checks.yml"
    reusable = ".github/workflows/common.yml"
    local = ".github/actions/check/action.yaml"
    files = write(
        tmp_path,
        {
            path: f"jobs:\n  checks:\n    uses: ./{reusable}\n",
            reusable: "jobs:\n  unit:\n    steps:\n      - uses: ./.github/actions/check\n",
            local: "runs:\n  using: composite\n  steps:\n    - uses: ./missing\n",
        },
    )
    coverage = capture_coverage(capture_ci_evidence(tmp_path, files, [path]))
    assert coverage["incomplete_declarations"] == [local]
    assert coverage["pipeline_ids"] == [path]
    assert coverage["first_incomplete_input"] == {
        "path": local,
        "line": 4,
        "kind": "local_reference",
    }


@pytest.mark.parametrize(
    "package",
    [
        '{"scripts": {"test": "MODE=hidden123 npm test"}}',
        '{"scripts": {"login-hidden123": "npm test"}}',
        '{"scripts": {"test": ["npm", "test"]}}',
        '{"scripts": []}',
        '{"scripts":',
        "[" * 2000 + "]" * 2000,
        " " * MAX_BYTES + "{}",
    ],
    ids=["command", "name", "type", "shape", "syntax", "nesting", "size"],
)
def test_incomplete_root_package_scripts_are_distinct_from_no_package(tmp_path, package):
    path = ".github/workflows/checks.yml"
    files = write(tmp_path, {path: "jobs:\n  checks:\n    steps:\n      - run: npm test\n"})
    assert not capture_coverage(capture_ci_evidence(tmp_path, files))["partial_evidence"]
    files = write(tmp_path, {"package.json": package})
    captured = capture_ci_evidence(tmp_path, files)
    assert "hidden123" not in json.dumps(captured)
    coverage = capture_coverage(captured)
    assert coverage["package_scripts_partial"]
    assert coverage["incomplete_declarations"] == []
    assert coverage["partial_evidence"]
