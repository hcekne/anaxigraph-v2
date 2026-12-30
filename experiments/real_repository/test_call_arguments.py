"""What can a caller learn before the first type check or test run?"""

import ast
import inspect
import json
import subprocess
import sys
import textwrap
from itertools import combinations

import pytest

from anaxigraph.application import Application

from .call_arguments import _rejection, _signature
from .first_check import rank


def _case(root, old, new, caller):
    for name, definition in (("old", old), ("new", new)):
        tree = root / name
        (tree / "pkg").mkdir(parents=True)
        (tree / "pkg/__init__.py").write_text("from .prices import charge as price\n")
        (tree / "pkg/prices.py").write_text(definition)
        (tree / "invoice.py").write_text("import pkg as shop\n" + caller)
    return root / "old", root / "new"


def _arguments(root, old, new, caller):
    earlier, current = _case(root, old, new, caller)
    row = rank(Application(current), "update prices", before=earlier)
    return row["function_edits"]["arguments"]


def test_cli_finds_the_later_incompatible_call_and_clears_it_after_repair(tmp_path):
    old, new = _case(
        tmp_path,
        "def charge(amount, rate=2): return amount * rate\n",
        "def charge(amount, rate): return amount * rate\n",
        "shop.price(2, rate=3)\nshop.price(1)\n",
    )
    command = [
        sys.executable,
        "-m",
        "experiments.real_repository.first_check",
        str(new),
        "change prices",
        "--before",
        str(old),
    ]
    report = json.loads(subprocess.check_output(command))
    assert report["caller_checks"]["callers"][0]["line"] == 2
    assert report["caller_checks"]["files_pytest"] is None
    result = report["function_edits"]["arguments"]
    assert result["checked"] == 2 and result["mismatch_count"] == 1
    [site] = result["mismatches"]
    assert (site["path"], site["line"], site["symbol"]) == (
        "invoice.py",
        3,
        "symbol:pkg/prices.py#charge",
    )
    assert "rate" in site["reason"]
    assert not site["caller_edited"]
    for tree, expected in [(old, 0), (new, 1), (new, 0)]:
        run = subprocess.run(
            [sys.executable, "invoice.py"], cwd=tree, capture_output=True, text=True
        )
        assert run.returncode == expected, run.stderr
        if expected:
            assert "required positional argument" in run.stderr
            (tree / "invoice.py").write_text("import pkg as shop\nshop.price(1, 2)\n")
    repaired = json.loads(subprocess.check_output(command))["function_edits"]["arguments"]
    assert repaired["checked"] == 1 and repaired["mismatch_count"] == 0


@pytest.mark.parametrize(
    "old,new,call,broken",
    [
        ("x", "x, /", "x=2", True),
        ("x, /", "x, /, *, unit", "2", True),
        ("x, /", "x, /, *, unit=None", "2", False),
        ("x, *items", "x", "1, 2", True),
        ("x, **extra", "x", "1, currency='USD'", True),
        ("x=1, **extra", "x=1, /, **extra", "x=1", False),
        ("x=1, /, **extra", "x, /, **extra", "x=1", True),
        ("x=1, **extra", "x=1, *, currency", "currency='USD'", False),
        ("x, /, y=1, *, z=2", "x, /, y=1, *, z", "1, z=8", False),
    ],
)
def test_parameter_changes_respect_positional_and_keyword_rules(tmp_path, old, new, call, broken):
    report = _arguments(
        tmp_path,
        f"async def charge({old}): pass\n",
        f"async def charge({new}): pass\n",
        f"shop.price({call})\n",
    )
    assert report["checked"] == 1 and report["mismatch_count"] == int(broken)


def test_multiple_calls_values_unknown_arguments_and_preexisting_errors(tmp_path):
    report = _arguments(
        tmp_path,
        "def charge(x): pass\n",
        "def charge(x, new): pass\n",
        "shop.price(*items)\nshop.price(**opts)\nshop.price()\n"
        "shop.price(1); other(1, 2)\nother(1) if flag else shop.price('private value')\n"
        "shop.price(1); shop.price(2)\nraise RuntimeError('never import')\n",
    )
    assert report["checked"] == 2
    assert [r["line"] for r in report["mismatches"]] == [6, 7]
    assert report["uncompared"] == {"unpacking": 2, "multiple_shapes": 1, "earlier_rejected": 1}
    assert "private value" not in json.dumps(report)


def test_decorated_functions_and_body_changes_do_not_prove_a_break(tmp_path):
    report = _arguments(
        tmp_path,
        "def charge(x): pass\n",
        "@accept_all\ndef charge(x, new): pass\n",
        "shop.price(1)\n",
    )
    assert report["checked"] == 0 and report["unsupported_functions"] == 1
    plain = _arguments(
        tmp_path / "body",
        "def charge(x=1): pass\n",
        "def charge(x=expensive()): return x\n",
        "shop.price()\n",
    )
    assert plain["changed_signatures"] == 0 and plain["mismatch_count"] == 0


def test_unknown_dispatch_and_same_file_calls_stay_out_of_the_comparison(tmp_path):
    report = _arguments(
        tmp_path,
        "def charge(): pass\n",
        "def charge(password): pass\ncharge()\n",
        "def run(shop): shop.price()\nshop.price()\n",
    )
    assert report["checked"] == report["mismatch_count"] == 1
    [issue] = report["mismatches"]
    assert issue["path"] == "invoice.py" and issue["line"] == 3
    assert "password" not in issue["reason"]


def test_reports_keep_a_total_and_separate_a_modified_caller(tmp_path):
    old, new = _case(tmp_path, "def charge(x): pass\n", "def charge(x, key): pass\n", "")
    (new / "invoice.py").write_text("import pkg as shop\n" + "shop.price(1)\n" * 24)
    result = rank(Application(new), "checkout", before=old)["function_edits"]["arguments"]
    assert result["mismatch_count"] == result["checked"] == 24
    assert len(result["mismatches"]) == 20
    assert all(row["caller_edited"] for row in result["mismatches"])


def test_binding_matches_python_on_local_examples():
    def fixed(a, b=2, *, c):
        pass

    def empty():
        pass

    def mixed(a, /, b, *items, c=None, **extras):
        pass

    def optional(a=None, /, **extras):
        pass

    def required(*, b, c, **extras):
        pass

    def rest(*items, **extras):
        pass

    names = ["a", "b", "c", "d", "self"]
    for function in (fixed, empty, mixed, optional, required, rest):
        tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
        declared = _signature(tree.body[0])
        for count in range(4):
            for size in range(len(names) + 1):
                for keywords in combinations(names, size):
                    try:
                        function(*([None] * count), **dict.fromkeys(keywords))
                    except TypeError:
                        rejected = True
                    else:
                        rejected = False
                    assert bool(_rejection(declared, (count, keywords))) == rejected
