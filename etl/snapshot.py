"""Export the audited graph as a `.sgsnap`, and load it back without running the ETL.

    python -m etl.snapshot export --url http://127.0.0.1:8080 --graph freight-audit
    python -m etl.snapshot import --url http://127.0.0.1:8081 --graph freight-audit
    python -m etl.snapshot import --url ... --file other.sgsnap --manifest other.json

Building the graph needs the three public source files and about a minute, and the audit has to
run after it. A snapshot is the built, audited graph itself: anyone with a Samyama server has
it in seconds, findings and audit log included.

A `.sgsnap` is serialised engine state, not a build. `snapshots/manifest.json` records the
repo commit, the engine version, the seed and scale, the counts per label and relationship and
a SHA-256, so a stale snapshot is visible rather than silent. The manifest names the file it
describes, and `import` refuses a file and manifest that do not match.

Two things this guards, both learned the hard way in the sibling KGs:

Import APPENDS. A second import into the same server doubles every node and edge and reports
nothing, so `import` refuses a graph that is not empty, asking the graph itself rather than
trusting the status counters, and counts again afterwards against the manifest. There is no
transaction to roll back and `DETACH DELETE` is not a full reset, so a failed import leaves a
half-loaded server: recreate the container, which is the only clean recovery.

`--graph` names a tenant, and a tenant has its own snapshot endpoints. The plain
`/api/snapshot/export` serialises whichever store the server made default and takes no graph
at all, so against a server loaded with `--graph freight-audit` it wrote a file of one graph
while every count in the manifest described another. Both commands now address the graph
they were given, and `import` says which graph it restored into.

An un-audited export looks fine. The findings, rules and log entries are written by
`audit/runner.py` after the load, so a snapshot taken before it holds the invoices but nothing
that checked them. `export` refuses a graph with no AuditFinding and records the count in the
manifest, because "24,284 nodes" is true of both and tells you nothing.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
import uuid
from pathlib import Path

import click

from etl.generate import DEFAULT_SEED

ROOT = Path(__file__).resolve().parent.parent
SNAP_DIR = ROOT / "snapshots"
SNAP_FILE = SNAP_DIR / "freight-audit.sgsnap"
MANIFEST = SNAP_DIR / "manifest.json"
SOURCES = ROOT / "data" / "raw" / "SOURCES.json"
GRAPH = "default"
COUNT_KEYS = ("nodes", "edges", "labels", "relationships")
AUDIT_KEYS = ("findings", "recoverable")
# The rules read `NOT EXISTS { }`, grouped `collect()` and `SET ... RETURN`, which older
# engines answer wrongly. Moving a snapshot does not need this version; having trustworthy
# findings in it does, so `export` warns rather than refuses.
AUDIT_ENGINE = (1, 11, 0)


def _post(url: str, body: bytes = b"", content_type: str | None = None,
          timeout: int = 900) -> bytes:
    req = urllib.request.Request(url, data=body, method="POST")
    if content_type:
        req.add_header("Content-Type", content_type)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read())


def _snapshot_url(url: str, graph: str, action: str) -> str:
    """The endpoint for the graph `--graph` names, not for whichever store is the default."""
    if graph in ("", GRAPH):
        return f"{url}/api/snapshot/{action}"
    return f"{url}/api/tenants/{graph}/snapshot/{action}"


def _version(text: str | None) -> tuple[int, ...] | None:
    """An engine version as three numbers, or None when it does not read like one."""
    nums = re.findall(r"\d+", text or "")[:3]
    return tuple(int(n) for n in nums) if len(nums) == 3 else None


def _ident(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise click.ClickException(f"unexpected label or type name in the graph: {name!r}")
    return name


def counts(url: str, graph: str = GRAPH) -> dict:
    """What the graph holds, asked of the graph by query, never of /api/status."""
    from samyama import SamyamaClient

    c = SamyamaClient.connect(url)
    one = lambda q: c.query(q, graph).records[0][0]          # noqa: E731
    rows = lambda q: c.query(q, graph).records               # noqa: E731
    out = {"nodes": one("MATCH (n) RETURN count(n)"),
           "edges": one("MATCH ()-[r]->() RETURN count(r)")}
    labels = sorted({lab for (labs,) in rows("MATCH (n) RETURN DISTINCT labels(n)")
                     for lab in labs})
    types = sorted(t for (t,) in rows("MATCH ()-[r]->() RETURN DISTINCT type(r)"))
    out["labels"] = {lab: one(f"MATCH (n:{_ident(lab)}) RETURN count(n)") for lab in labels}
    out["relationships"] = {t: one(f"MATCH ()-[r:{_ident(t)}]->() RETURN count(r)") for t in types}
    return out


def audit_state(url: str, graph: str = GRAPH) -> dict:
    """What the audit left behind, which is what distinguishes this snapshot from a loaded one."""
    from samyama import SamyamaClient

    c = SamyamaClient.connect(url)
    findings, amount = c.query(
        "MATCH (f:AuditFinding) RETURN count(f), round(sum(f.overcharge) * 100) / 100.0",
        graph).records[0]
    return {
        "findings": findings,
        "recoverable": amount,
        "rules": c.query("MATCH (a:AuditRule) RETURN count(a)", graph).records[0][0],
        "log_entries": c.query("MATCH (e:AuditLogEntry) RETURN count(e)", graph).records[0][0],
    }


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _commit() -> str:
    """The repo commit the export was made from, '-dirty' when tracked files differ."""
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
                             capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no",
                                "--", ".", ":!snapshots"], cwd=ROOT, check=True,
                               capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return sha + ("-dirty" if dirty else "")


def _sources() -> dict:
    """The checksums of the three public files, so a snapshot names the data it was built from."""
    if not SOURCES.exists():
        return {}
    manifest = json.loads(SOURCES.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not all(isinstance(v, dict) for v in manifest.values()):
        raise click.ClickException(
            f"{SOURCES.relative_to(ROOT)} is not a mapping of file name to metadata; "
            "re-run `python -m etl.download_data`")
    return {name: meta.get("sha256", "")[:16] for name, meta in manifest.items()}


def _load_manifest(path: Path) -> dict:
    if not path.exists():
        raise click.ClickException(
            f"no manifest at {path}: run `python -m etl.snapshot export` first, or pass --manifest")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise click.ClickException(f"{path} is not valid JSON: {error}") from error
    missing = [k for k in ("file", "sha256", *COUNT_KEYS) if k not in manifest]
    if missing:
        raise click.ClickException(f"{path} lacks {', '.join(missing)}")
    return manifest


@click.group()
def cli() -> None:
    pass


@cli.command("export")
@click.option("--url", required=True)
@click.option("--graph", default=GRAPH, show_default=True)
@click.option("--seed", type=int, default=DEFAULT_SEED, show_default=True,
              help="The seed the graph was built with. Recorded as declared, not verified.")
@click.option("--scale", type=float, default=1.0, show_default=True,
              help="The scale the graph was built at. Recorded as declared, not verified.")
def export_cmd(url: str, graph: str, seed: int, scale: float) -> None:
    url = url.rstrip("/")
    before = counts(url, graph)
    if not before["nodes"]:
        raise click.ClickException(
            "the graph is empty: load it first (python -m etl.loader --url ...)")
    engine = _get(f"{url}/api/status").get("version")
    audit = audit_state(url, graph)
    if not audit["findings"]:
        raise click.ClickException(
            "the graph holds no AuditFinding: run `python -m audit.runner --url ...` before "
            "exporting, or the snapshot carries invoices that nothing has checked")
    SNAP_DIR.mkdir(exist_ok=True)
    # Into a part file first. Writing straight to SNAP_FILE meant a failed check had already
    # destroyed the last good snapshot, and left manifest.json describing a file that was gone.
    part = SNAP_FILE.with_name(SNAP_FILE.name + ".part")
    try:
        part.write_bytes(_post(_snapshot_url(url, graph, "export")))
        after = counts(url, graph)
        if after != before:   # the graph changed while the file was written
            raise click.ClickException(
                "the graph changed during the export; re-run when nothing else is writing to it")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    os.replace(part, SNAP_FILE)
    manifest = {
        "file": SNAP_FILE.name, "bytes": SNAP_FILE.stat().st_size, "sha256": sha256(SNAP_FILE),
        "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "commit": _commit(), "engine_version": engine,
        "graph": graph,
        # Nothing in the graph records how it was generated, so these are what the caller
        # said and are labelled as such. A manifest that states a seed it never read is the
        # same mistake as a demo stating a number it never queried.
        "declared": {"seed": seed, "scale": scale,
                     "note": "as passed to the loader; the graph does not record them"},
        "sources": _sources(), "audit": audit, **after,
    }
    MANIFEST.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    click.echo(f"[snapshot] wrote {SNAP_FILE.relative_to(ROOT)} "
               f"({manifest['bytes'] / 1e6:.1f} MB): {after['nodes']:,} nodes, "
               f"{after['edges']:,} edges, {audit['findings']} findings worth "
               f"${audit['recoverable']:,.2f}, graph {graph!r}, engine {engine}")
    known = _version(engine)
    if known and known < AUDIT_ENGINE:
        click.echo(f"[snapshot] warning: engine {engine} is older than "
                   f"{'.'.join(map(str, AUDIT_ENGINE))}, which answers NOT EXISTS, grouped "
                   "collect() and SET ... RETURN wrongly. The snapshot moves between versions "
                   "either way, but findings this engine produced may be wrong.")
    if manifest["commit"].endswith("-dirty") or manifest["commit"] == "unknown":
        click.echo(f"[snapshot] warning: repo commit is {manifest['commit']}; "
                   f"commit and re-export before sharing")


@cli.command("import")
@click.option("--url", required=True)
@click.option("--graph", default=GRAPH, show_default=True)
@click.option("--file", "path", type=click.Path(exists=True, path_type=Path), default=SNAP_FILE,
              show_default=True)
@click.option("--manifest", "manifest_path", type=click.Path(path_type=Path), default=MANIFEST,
              show_default=True, help="The manifest that describes --file.")
def import_cmd(url: str, graph: str, path: Path, manifest_path: Path) -> None:
    url = url.rstrip("/")
    manifest = _load_manifest(manifest_path)
    if manifest["file"] != path.name:
        raise click.ClickException(f"{manifest_path.name} describes {manifest['file']!r}, "
                                   f"not {path.name!r}; pass the matching --manifest")
    if sha256(path) != manifest["sha256"]:
        raise click.ClickException(
            f"the SHA-256 of {path.name} does not match {manifest_path.name}")
    have = counts(url, graph)["nodes"]
    if have:
        raise click.ClickException(
            f"the graph already holds {have:,} nodes. Import APPENDS silently and would "
            "duplicate everything: use a fresh server.")
    boundary = uuid.uuid4().hex
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", path.name)   # header-safe: no quotes, CR or LF
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
            f"filename=\"{safe_name}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
            ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    try:
        _post(_snapshot_url(url, graph, "import"), body,
              f"multipart/form-data; boundary={boundary}")
        after = counts(url, graph)
    except Exception as error:   # the server may now hold part of the graph
        # The type is printed with it: this catch is wide enough to land on a bug in this
        # module, and "half-loaded" is the wrong thing to read about a TypeError.
        sys.exit(f"[snapshot] import failed: {type(error).__name__}: {error}\n"
                 "[snapshot] the server may be half-loaded; "
                 "recreate it before trying again (DETACH DELETE is not a full reset)")
    diffs = {k: (after[k], manifest[k]) for k in COUNT_KEYS if after[k] != manifest[k]}
    if diffs:
        click.echo(json.dumps(diffs, indent=1))
        sys.exit("[snapshot] imported counts differ from the manifest (see above); the server "
                 "is half-loaded, recreate it before trying again")
    # The counts alone cannot tell a loaded graph from an audited one, and the audit is the
    # whole reason to keep this snapshot, so its totals are checked the same way.
    audit = audit_state(url, graph)
    want = manifest.get("audit") or {}
    off = {}
    for key in AUDIT_KEYS:
        if key not in want:
            continue
        here, there = audit[key], want[key]
        ok = (abs(here - there) < 0.005 if isinstance(there, float) else here == there)
        if not ok:
            off[key] = {"imported": here, "manifest": there}
    if off:
        click.echo(json.dumps(off, indent=1))
        sys.exit("[snapshot] the audit totals differ from the manifest (see above); the server "
                 "holds a graph that is not the one the manifest describes")
    click.echo(f"[snapshot] imported and verified into graph {graph!r}: {after['nodes']:,} nodes, "
               f"{after['edges']:,} edges, {audit['findings']} findings worth "
               f"${audit['recoverable']:,.2f}")


if __name__ == "__main__":
    cli()
