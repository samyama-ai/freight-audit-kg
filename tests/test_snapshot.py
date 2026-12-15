"""The snapshot commands without a server: the manifest's logic and every refusal.

The refusals are what make a snapshot safe to hand to someone -- import appends silently, and
an un-audited export looks exactly like an audited one -- so each is tested by standing in for
the three functions that talk to the engine and running the command through CliRunner.
"""
import hashlib
import json

import click
import pytest
from click.testing import CliRunner

from etl import snapshot


@pytest.fixture
def snap(tmp_path, monkeypatch):
    """Point the module's snapshot and manifest paths into tmp_path.

    ROOT moves with them: the echoed path is written relative to it, which raises when the
    snapshot sits somewhere else.
    """
    monkeypatch.setattr(snapshot, "ROOT", tmp_path)
    monkeypatch.setattr(snapshot, "SNAP_DIR", tmp_path)
    monkeypatch.setattr(snapshot, "SNAP_FILE", tmp_path / "freight-audit.sgsnap")
    monkeypatch.setattr(snapshot, "MANIFEST", tmp_path / "manifest.json")
    return tmp_path


def fake_engine(monkeypatch, *, nodes=24284, findings=404, posted=None):
    """Stand in for the three functions that reach the server."""
    counts = {"nodes": nodes, "edges": 51088, "labels": {"Invoice": 1}, "relationships": {"RAN": 1}}
    audit = {"findings": findings, "recoverable": 6287.87, "rules": 10, "log_entries": 10}
    monkeypatch.setattr(snapshot, "counts", lambda url, graph=snapshot.GRAPH: dict(counts))
    monkeypatch.setattr(snapshot, "audit_state", lambda url, graph=snapshot.GRAPH: dict(audit))
    monkeypatch.setattr(snapshot, "_get", lambda url: {"version": "1.11.0"})

    def post(url, body=b"", content_type=None, timeout=900):
        if posted is not None:
            posted.append(url)
        return b"SGSNAP" + b"\0" * 64

    monkeypatch.setattr(snapshot, "_post", post)
    return counts, audit


def test_sha256_reads_the_file_in_blocks(tmp_path):
    f = tmp_path / "x.sgsnap"
    f.write_bytes(b"a" * (1 << 20) + b"b")          # larger than one read block

    assert snapshot.sha256(f) == hashlib.sha256(f.read_bytes()).hexdigest()


def test_a_manifest_missing_a_required_key_is_refused(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"file": "freight-audit.sgsnap", "sha256": "abc"}))
    with pytest.raises(click.ClickException) as e:
        snapshot._load_manifest(path)
    for key in snapshot.COUNT_KEYS:
        assert key in str(e.value)


def test_a_manifest_that_is_not_json_says_so(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text("not json")
    with pytest.raises(click.ClickException, match="not valid JSON"):
        snapshot._load_manifest(path)


def test_a_missing_manifest_names_the_command_that_writes_one(tmp_path):
    with pytest.raises(click.ClickException, match="etl.snapshot export"):
        snapshot._load_manifest(tmp_path / "absent.json")


def test_labels_and_types_reaching_cypher_are_identifiers():
    assert snapshot._ident("AuditFinding") == "AuditFinding"
    for bad in ("Audit Finding", "n) RETURN count(n) //", "Audit-Finding", ""):
        with pytest.raises(click.ClickException, match="unexpected label"):
            snapshot._ident(bad)


def test_export_refuses_a_graph_with_no_findings(snap, monkeypatch):
    """An un-audited graph holds the invoices and nothing that checked them."""
    fake_engine(monkeypatch, findings=0)
    result = CliRunner().invoke(snapshot.cli, ["export", "--url", "http://h"])
    assert result.exit_code != 0
    assert "no AuditFinding" in result.output
    assert not (snap / "freight-audit.sgsnap").exists()


def test_export_refuses_an_empty_graph(snap, monkeypatch):
    fake_engine(monkeypatch, nodes=0)
    result = CliRunner().invoke(snapshot.cli, ["export", "--url", "http://h"])
    assert result.exit_code != 0
    assert "the graph is empty" in result.output


def test_export_addresses_the_graph_it_was_given(snap, monkeypatch):
    """`/api/snapshot/export` serialises the default store, whatever --graph says."""
    posted = []
    fake_engine(monkeypatch, posted=posted)
    assert CliRunner().invoke(
        snapshot.cli, ["export", "--url", "http://h", "--graph", "freight-audit"]).exit_code == 0
    assert posted == ["http://h/api/tenants/freight-audit/snapshot/export"]
    manifest = json.loads((snap / "manifest.json").read_text())
    assert manifest["graph"] == "freight-audit"


def test_the_manifest_labels_the_seed_and_scale_as_declared(snap, monkeypatch):
    """Nothing in the graph records them, so the manifest must not imply it read them."""
    fake_engine(monkeypatch)
    assert CliRunner().invoke(snapshot.cli, ["export", "--url", "http://h", "--seed", "7",
                                            "--scale", "0.5"]).exit_code == 0
    manifest = json.loads((snap / "manifest.json").read_text())
    assert manifest["declared"]["seed"] == 7 and manifest["declared"]["scale"] == 0.5
    assert "seed" not in manifest and "scale" not in manifest
    assert "does not record" in manifest["declared"]["note"]


def test_a_failed_export_leaves_the_last_good_snapshot_alone(snap, monkeypatch):
    """The check runs before the file is moved into place, not after it is overwritten."""
    good = snap / "freight-audit.sgsnap"
    good.write_bytes(b"the previous snapshot")
    fake_engine(monkeypatch)
    seen = iter([{"nodes": 1, "edges": 1, "labels": {}, "relationships": {}},
                 {"nodes": 2, "edges": 1, "labels": {}, "relationships": {}}])
    monkeypatch.setattr(snapshot, "counts", lambda url, graph=snapshot.GRAPH: next(seen))
    result = CliRunner().invoke(snapshot.cli, ["export", "--url", "http://h"])
    assert result.exit_code != 0 and "changed during the export" in result.output
    assert good.read_bytes() == b"the previous snapshot"
    assert not list(snap.glob("*.part"))


def written(tmp_path, **over):
    """A snapshot file and a manifest that describes it."""
    path = tmp_path / "freight-audit.sgsnap"
    path.write_bytes(b"SGSNAP" + b"\0" * 64)
    manifest = {"file": path.name, "bytes": path.stat().st_size, "sha256": snapshot.sha256(path),
                "graph": "default", "nodes": 24284, "edges": 51088,
                "labels": {"Invoice": 1}, "relationships": {"RAN": 1},
                "audit": {"findings": 404, "recoverable": 6287.87}}
    manifest.update(over)
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return path, tmp_path / "manifest.json"


def test_import_refuses_a_graph_that_already_holds_nodes(snap, monkeypatch):
    """Import appends and reports nothing, so a second one doubles the graph in silence."""
    path, manifest = written(snap)
    fake_engine(monkeypatch)
    result = CliRunner().invoke(snapshot.cli, ["import", "--url", "http://h", "--file", str(path),
                                              "--manifest", str(manifest)])
    assert result.exit_code != 0
    assert "Import APPENDS" in result.output and "24,284 nodes" in result.output


def test_import_refuses_a_file_whose_sha_does_not_match(snap, monkeypatch):
    path, manifest = written(snap, sha256="0" * 64)
    fake_engine(monkeypatch, nodes=0)
    result = CliRunner().invoke(snapshot.cli, ["import", "--url", "http://h", "--file", str(path),
                                              "--manifest", str(manifest)])
    assert result.exit_code != 0 and "does not match" in result.output


def test_import_refuses_a_manifest_that_describes_another_file(snap, monkeypatch):
    path, manifest = written(snap, file="other.sgsnap")
    fake_engine(monkeypatch, nodes=0)
    result = CliRunner().invoke(snapshot.cli, ["import", "--url", "http://h", "--file", str(path),
                                              "--manifest", str(manifest)])
    assert result.exit_code != 0 and "matching --manifest" in result.output


def test_import_checks_the_audit_totals_not_only_the_counts(snap, monkeypatch):
    """The counts are the same before and after an audit; the findings are the point."""
    path, manifest = written(snap, audit={"findings": 404, "recoverable": 6287.87})
    empty_then_full = iter([0, 24284])
    fake_engine(monkeypatch, findings=47)
    monkeypatch.setattr(snapshot, "counts", lambda url, graph=snapshot.GRAPH: {
        "nodes": next(empty_then_full), "edges": 51088,
        "labels": {"Invoice": 1}, "relationships": {"RAN": 1}})
    result = CliRunner().invoke(snapshot.cli, ["import", "--url", "http://h", "--file", str(path),
                                              "--manifest", str(manifest)])
    assert result.exit_code != 0
    assert "audit totals differ" in result.output and '"imported": 47' in result.output
