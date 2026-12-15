from etl import loader


def test_integrity_passes_on_a_clean_build(built):
    nodes, edges, _ = built
    assert loader.check_integrity(nodes, edges) == []


def test_integrity_catches_a_dangling_edge(built):
    nodes, edges, _ = built
    bad = edges + [{**edges[0], "dst": "nope:1"}]
    assert any("matches no node" in p for p in loader.check_integrity(nodes, bad))


def test_integrity_catches_a_mislabelled_provenance(built):
    nodes, edges, _ = built
    lying = [dict(nodes[0], provenance="synthetic")] + nodes[1:]
    assert loader.check_integrity(lying, edges)


def test_dry_run_writes_one_statement_per_node_and_edge(built, tmp_path):
    nodes, edges, _ = built
    out = loader.write_cypher(nodes, edges, tmp_path / "load.cypher")
    text = out.read_text()
    assert text.count("\nCREATE (:") == len(nodes)
    assert text.count("\nMATCH (a:") == len(edges)


def test_answer_key_round_trips(built, tmp_path):
    key = built[2]
    path = loader.write_answer_key(key, tmp_path / "key.csv")
    assert loader.read_answer_key(path) == key
