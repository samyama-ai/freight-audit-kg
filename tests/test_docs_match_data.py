import re

from etl import loader


def _header(name: str) -> list[str]:
    text = loader.SCHEMA_PATH.read_text()
    line = re.search(rf"^// {name}:\s*(.+)$", text, re.M).group(1)
    return [x.strip() for x in line.split(",")]


def test_schema_header_lists_every_label():
    assert _header("Node labels") == loader.NODE_LABELS + loader.AUDIT_LABELS


def test_schema_header_lists_every_edge_type(built):
    _, edges, _ = built
    loaded = {e["_type"] for e in edges}
    audit = {"BY_RULE", "ON_LINE", "AGAINST_TERM", "RAN"}
    assert set(_header("Edge types")) == loaded | audit


def test_every_label_has_a_unique_id_constraint():
    text = loader.SCHEMA_PATH.read_text()
    for label in loader.NODE_LABELS + loader.AUDIT_LABELS:
        assert f"FOR (n:{label}) REQUIRE n.id IS UNIQUE" in text, label
