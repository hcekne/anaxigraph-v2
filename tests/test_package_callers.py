"""Follow public Python package calls without importing the package."""

import pytest

from anaxigraph.indexing import IndexSession, index


def shop(root, exports, supplier="def price(): return 42\n", caller="import shop\nshop.price()\n"):
    (root / "shop").mkdir()
    (root / "shop" / "__init__.py").write_text(exports)
    (root / "shop" / "billing.py").write_text(supplier)
    (root / "checkout.py").write_text(caller)


def calls(graph):
    return {
        (edge.target, edge.resolution)
        for edge in graph.edges
        if edge.path == "checkout.py" and edge.kind == "calls"
    }


def test_aliased_package_and_function_keep_the_package_dependency(tmp_path):
    shop(
        tmp_path,
        "from .billing import total as price\nraise AssertionError('never execute')\n",
        "def total(): return 42\n",
        "import shop as cart\ncart.price()\n",
    )
    graph = index(tmp_path)
    assert calls(graph) == {("symbol:shop/billing.py#total", "resolved")}
    assert any(
        edge.path == "checkout.py"
        and edge.target == "module:shop/__init__.py"
        and edge.kind == "imports"
        for edge in graph.edges
    )


@pytest.mark.parametrize("use", ["import shop\nshop.price()", "from shop import price\nprice()"])
def test_literal_exports_have_one_matching_supplier_and_survive_restore(tmp_path, use):
    shop(
        tmp_path,
        "from .other import *\nfrom .billing import *\n",
        "__all__ = ['price']\ndef price(): return 42\n",
        use,
    )
    other = tmp_path / "shop" / "other.py"
    other.write_text("__all__ = ['tax']\ndef tax(): pass\ndef price(): pass\n")
    live = IndexSession(tmp_path)
    original = live.scan()
    assert calls(original) == {("symbol:shop/billing.py#price", "resolved")}
    restored = IndexSession(tmp_path)
    live_parts = live.parts_of(original)
    restored.seed(lambda: live_parts)
    # Rebuild the asking file against the two unchanged saved suppliers.
    (tmp_path / "checkout.py").write_text(use + "\n# New version\n")
    assert calls(restored.scan()) == calls(original)
    assert restored.last_scan["modules_parsed"] == 1
    for names in ("['tax', 'price']", "dynamic()", "['tax']"):
        other.write_text(f"__all__ = {names}\ndef tax(): pass\ndef price(): pass\n")
        cold = index(tmp_path)
        assert calls(cold) == calls(live.scan()) == calls(restored.scan())
        assert any(status == "resolved" for _, status in calls(cold)) == (names == "['tax']")


@pytest.mark.parametrize(
    "exports",
    [
        "from .billing import *\n",
        "from .billing import price\nprice = custom\n",
        "if flag:\n    from .billing import price\n",
        "from .billing import price\nfrom .missing import price\n",
        "from .billing import price\nfrom .missing import *\n",
        "from .loop import price\n",
    ],
)
def test_hidden_conflicting_conditional_and_cyclic_names_are_not_certain(tmp_path, exports):
    shop(tmp_path, exports, "__all__ = []\ndef price(): pass\n")
    (tmp_path / "shop" / "loop.py").write_text("from shop import price\n")
    found = calls(index(tmp_path))
    assert found and all(status != "resolved" for _, status in found)


def test_retargeting_a_reexport_relinks_its_callers(tmp_path):
    shop(tmp_path, "from .billing import price\n")
    (tmp_path / "shop" / "other.py").write_text("def price(): pass\n")
    session = IndexSession(tmp_path)
    for target in ("billing", "other"):
        (tmp_path / "shop" / "__init__.py").write_text(f"from .{target} import price\n")
        assert calls(session.scan()) == {(f"symbol:shop/{target}.py#price", "resolved")}
    (tmp_path / "shop" / "__init__.py").write_text("from .other import price\nprice = custom\n")
    assert all(status != "resolved" for _, status in calls(session.scan()))


@pytest.mark.parametrize(
    ("declaration", "decorator"),
    [("import typing as t", "t.overload"), ("from typing_extensions import overload", "overload")],
)
def test_overload_signatures_do_not_compete_with_the_implementation(
    tmp_path, declaration, decorator
):
    shop(
        tmp_path,
        "from .billing import price\n",
        f"{declaration}\n@{decorator}\ndef price(i: int) -> int: ...\n"
        f"@{decorator}\ndef price(i: float) -> float: ...\ndef price(i): return i\n",
        "import shop\nshop.price(1)\n",
    )
    assert calls(index(tmp_path)) == {("symbol:shop/billing.py#price@6", "resolved")}


@pytest.mark.parametrize(
    "body",
    [
        "if enabled:\n    def price(): pass\n",
        "def price(): pass\ndef price(): pass\n",
        "import custom as t\n@t.overload\ndef price(): pass\ndef price(): pass\n",
        "def price(): pass\nprice = replacement\n",
    ],
)
def test_conditional_replaced_or_repeated_definitions_are_uncertain(tmp_path, body):
    shop(tmp_path, "from .billing import price\n", body)
    found = calls(index(tmp_path))
    assert found and all(status == "ambiguous" for _, status in found)


def test_reordering_two_possible_suppliers_matches_a_fresh_read(tmp_path):
    a, b = "from .billing import price\n", "from .second import price\n"
    shop(tmp_path, a + b)
    (tmp_path / "shop" / "second.py").write_text("def price(): pass\n")
    session = IndexSession(tmp_path)
    assert {status for _, status in calls(session.scan())} == {"ambiguous"}
    (tmp_path / "shop" / "__init__.py").write_text(b + a)
    assert calls(session.scan()) == calls(index(tmp_path))


def test_a_wildcard_may_overwrite_a_local_definition(tmp_path):
    shop(tmp_path, "def price(): pass\nfrom .billing import *\n")
    assert {status for _, status in calls(index(tmp_path))} == {"ambiguous"}


def test_no_star_visibility_assumed_from_the_display_limit(tmp_path):
    exports = [f"item_{i}" for i in range(110)] + ["price"]
    shop(tmp_path, "from .billing import *\n", f"__all__ = {exports!r}\ndef price(): pass\n")
    assert calls(index(tmp_path)) == {("symbol:shop/billing.py#price", "resolved")}


def test_unconditional_definition_after_import_supplies_the_package_name(tmp_path):
    (tmp_path / "other.py").write_text("def price(): return 1\n")
    shop(tmp_path, "from other import price\ndef price(): return 2\n")
    graph = index(tmp_path)
    assert calls(graph) == {("symbol:shop/__init__.py#price", "resolved")}
    assert any(
        edge.path == "shop/__init__.py"
        and edge.kind == "imports"
        and edge.target == "symbol:other.py#price"
        and edge.resolution == "resolved"
        for edge in graph.edges
    )
    (tmp_path / "shop" / "__init__.py").write_text(
        "def price(): return 2\nfrom other import price\n"
    )
    assert all(status != "resolved" for _, status in calls(index(tmp_path)))
