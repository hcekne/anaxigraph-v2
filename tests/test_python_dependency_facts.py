"""Adversarial syntax and static type/import dependencies never execute source."""

from __future__ import annotations

import ast

import pytest

from anaxigraph.indexing import IndexSession, index
from anaxigraph.indexing.python import _import_fingerprint


def write(root, path, source):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source)


@pytest.mark.parametrize("in_function", [False, True])
def test_deep_expression_failure_is_contained_to_one_explicit_error_module(tmp_path, in_function):
    expression = " + ".join(["'term'"] * 500)
    source = f"def deep():\n    return {expression}\n" if in_function else f"value = {expression}\n"
    write(tmp_path, "deep.py", source)
    write(tmp_path, "healthy.py", "def live():\n    return 1\nlive()\n")
    session = IndexSession(tmp_path)
    graph = session.scan()
    deep = next(node for node in graph.nodes if node.id == "module:deep.py")
    assert deep.data["parse_status"] == "error"
    assert any("deep.py: RecursionError:" in item for item in graph.diagnostics)
    assert "deep.py" in graph.snapshot.files
    assert not any(node.path == "deep.py" and node.kind != "module" for node in graph.nodes)
    assert any(
        edge.kind == "calls" and edge.target == "symbol:healthy.py#live" for edge in graph.edges
    )
    assert session.scan() == graph


def test_function_and_field_annotations_link_mapped_types_with_future_and_forward_strings(tmp_path):
    write(tmp_path, "models.py", "class User:\n    pass\nclass Error:\n    pass\n")
    write(
        tmp_path,
        "app.py",
        "from __future__ import annotations\n"
        "import models\nfrom models import User as Person\n"
        "class Store:\n    current: 'models.User | None'\n"
        "async def fetch(Person: Person, /, *items: 'list[models.User]', "
        "err: 'models.Error', **extra: 'Person') -> 'tuple[Person, models.Error]':\n"
        "    return (Person, err)\n",
    )
    graph = index(tmp_path)
    references = [edge for edge in graph.edges if edge.kind == "references"]
    target_types = {"symbol:models.py#User", "symbol:models.py#Error"}
    assert {
        edge.target for edge in references if edge.source == "symbol:app.py#fetch"
    } >= target_types
    assert all(
        edge.resolution == "resolved"
        for edge in references
        if edge.source == "symbol:app.py#fetch" and edge.target in target_types
    )
    assert any(
        edge.source == "symbol:app.py#Store" and edge.target == "symbol:models.py#User"
        for edge in references
    )
    assert not any("__future__" in node.id for node in graph.nodes)
    ids = {node.id for node in graph.nodes}
    assert all(edge.source in ids and edge.target in ids for edge in graph.edges)


def test_type_values_and_annotation_factories_are_not_confused_with_forward_types(tmp_path):
    marker = tmp_path / "executed"
    write(
        tmp_path,
        "app.py",
        "from typing import Literal, Annotated\nclass Customer:\n    pass\n"
        "class Store:\n    pass\n"
        f"def make_type(value):\n    open({str(marker)!r}, 'w').write(value)\n"
        "def label(value: Literal['Customer']) -> str:\n    return value\n"
        "def save(value: Annotated['Store', 'Customer']) -> 'Store':\n    return value\n"
        "def factory(value: make_type('Customer')):\n    return value\n",
    )
    graph = index(tmp_path)
    assert not marker.exists()
    references = [edge for edge in graph.edges if edge.kind == "references"]
    assert not any(
        edge.target == "symbol:app.py#Customer"
        and edge.source in {"symbol:app.py#label", "symbol:app.py#save", "symbol:app.py#factory"}
        for edge in references
    )
    assert any(
        edge.source == "symbol:app.py#save" and edge.target == "symbol:app.py#Store"
        for edge in references
    )
    assert not any(
        edge.kind == "calls" and edge.source == "symbol:app.py#factory" for edge in graph.edges
    )


@pytest.mark.parametrize(
    "selection",
    [
        "if selected:\n    from first import run as execute\nelse:\n    from second import run as execute\n",
        "try:\n    from first import run as execute\nexcept ImportError:\n    from second import run as execute\n",
        "if selected:\n    import first as provider\nelse:\n    import second as provider\n",
    ],
)
def test_conditional_import_choices_survive_as_ambiguous_edges(tmp_path, selection):
    write(tmp_path, "first.py", "def run():\n    return 1\n")
    write(tmp_path, "second.py", "def run():\n    return 2\n")
    call = "provider.run" if "as provider" in selection else "execute"
    write(tmp_path, "app.py", selection + f"def use():\n    return {call}()\n")
    graph = index(tmp_path)
    calls = [edge for edge in graph.edges if edge.kind == "calls"]
    assert {(edge.target, edge.resolution) for edge in calls} == {
        ("symbol:first.py#run", "ambiguous"),
        ("symbol:second.py#run", "ambiguous"),
    }
    imports = [edge for edge in graph.edges if edge.kind == "imports"]
    assert len(imports) == 2 and all(edge.resolution == "resolved" for edge in imports)
    assert imports[0].target != imports[1].target


def test_single_conditional_import_can_be_unbound_and_is_not_uniquely_resolved(tmp_path):
    write(tmp_path, "first.py", "def run():\n    return 1\n")
    write(tmp_path, "app.py", "if selected:\n    from first import run\nrun()\n")
    calls = [edge for edge in index(tmp_path).edges if edge.kind == "calls"]
    assert len(calls) == 1
    assert calls[0].target == "symbol:first.py#run" and calls[0].resolution == "ambiguous"


def test_unresolved_conditional_alternative_remains_visible_beside_the_known_candidate(tmp_path):
    write(tmp_path, "first.py", "def run():\n    return 1\n")
    write(
        tmp_path,
        "app.py",
        "if selected:\n    from first import run\nelse:\n    from missing import run\nrun()\n",
    )
    graph = index(tmp_path)
    calls = [edge for edge in graph.edges if edge.kind == "calls"]
    assert len(calls) == 2 and all(edge.resolution == "ambiguous" for edge in calls)
    assert any(edge.target == "symbol:first.py#run" for edge in calls)
    assert any(edge.target.startswith("external:") for edge in calls)


def test_ordinary_functions_do_not_need_separate_export_and_state_walks(tmp_path, monkeypatch):
    walk = ast.walk
    extra = []

    def observe(node):
        extra.append(type(node).__name__)
        return walk(node)

    write(tmp_path, "orders.py", "def total(prices):\n    return sum(prices)\n")
    monkeypatch.setattr(ast, "walk", observe)
    graph = index(tmp_path)
    assert any(node.name == "total" for node in graph.nodes)
    assert extra == []


@pytest.mark.parametrize(
    "exports,basis,public",
    [
        ("", "naming-convention", True),
        ("__all__ = ['_other']", "literal-__all__", False),
        ("__ａｌｌ__: list[str] = ['_other']", "literal-__all__", False),
        ("if condition:\n    __all__ = []", "dynamic-__all__", True),
        ("__all__ = []\n__all__.append('total')", "dynamic-__all__", True),
        ("def nested():\n    __all__ = []", "dynamic-__all__", True),
    ],
)
def test_export_evidence_applies_to_earlier_definitions(tmp_path, exports, basis, public):
    write(tmp_path, "orders.py", f"def total(): pass\ndef _other(): pass\n{exports}\n")
    nodes = {node.name: node.data for node in index(tmp_path).nodes}
    assert nodes["total"]["public"] is public
    assert nodes["_other"]["public"] is not public
    assert nodes["total"]["public_basis"] == basis
    assert nodes["orders"]["public_surface"]["basis"] == basis


@pytest.mark.parametrize(
    "source,shared",
    [
        ("def run():\n    return 8\n", False),
        ("@lru_cache\nasync def run():\n    return 8\n", True),
        ("async def run():\n    global value\n    value = 8\n", True),
        (
            "def run():\n    value = 8\n    def reset():\n        nonlocal value\n        value = 0\n",
            True,
        ),
        ("def run():\n    value = 8\n    class Nested:\n        global value\n", True),
        ("global count\ndef run():\n    return 8\n", False),
    ],
)
def test_import_identity_preserves_shared_state_even_in_nested_scopes(tmp_path, source, shared):
    session = IndexSession(tmp_path)

    def identities(text):
        write(tmp_path, "orders.py", text)
        module = next(n for n in session.scan().nodes if n.kind == "module")
        assert _import_fingerprint(ast.parse(text)) == module.data["import_fingerprint"]
        return module.data["import_fingerprint"], module.data["semantic_fingerprint"]

    before = identities(source)
    after = identities(source.replace("8", "9"))
    assert (before[0] != after[0]) is shared
    assert before[1] != after[1]


def test_modules_without_functions_need_one_full_syntax_digest(tmp_path, monkeypatch):
    source = (
        "from rates import factor\nclass Options:\n    limit = 4\nCOST = factor(Options.limit)\n"
    )
    write(tmp_path, "settings.py", source)
    dump = ast.dump
    traversals = []

    def count(node, *args, **kwargs):
        if isinstance(node, ast.Module):
            traversals.append(node)
        return dump(node, *args, **kwargs)

    expected = _import_fingerprint(ast.parse(source, type_comments=True))
    monkeypatch.setattr(ast, "dump", count)
    module = next(node for node in index(tmp_path).nodes if node.kind == "module")
    assert module.data["import_fingerprint"] == module.data["semantic_fingerprint"] == expected
    assert len(traversals) == 1


def test_each_syntax_pass_keeps_its_own_names_across_files_and_edits(tmp_path):
    write(tmp_path, "supplier.py", "def price(): return 7\n")
    write(tmp_path, "consumer.py", "from supplier import price\n")
    session = IndexSession(tmp_path)
    for name in ("first", "second", "first"):
        source = f"""from supplier import price
class Shop:
    def {name}(self, units: 'int' = 1):
        return f'Quote {{price() * units + 2}}'

def obscured(price):
    return price()
"""
        write(tmp_path, "consumer.py", source)
        graph = session.scan()
        calls = {
            (edge.source, edge.target)
            for edge in graph.edges
            if edge.kind == "calls" and edge.resolution == "resolved"
        }
        assert calls == {(f"symbol:consumer.py#Shop.{name}", "symbol:supplier.py#price")}
        module = next(n for n in graph.nodes if n.id == "module:consumer.py")
        assert module.data["import_fingerprint"] != module.data["semantic_fingerprint"]
        assert graph.nodes == index(tmp_path).nodes
