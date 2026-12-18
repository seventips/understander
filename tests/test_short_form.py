"""Outputs show the short form without encoding, the graph keeps the IRIs encoded."""

import json
from pathlib import Path

LOCAL = Path(".understander/local")
RAW = "wiki/concepts/raw"
BASE = "https://example.org/simulation/"


def write(project: Path, rel: str, text: str) -> None:
    (project / rel).write_text(text, encoding="utf-8")


def test_ask_shows_path_with_space_and_heading_with_backtick_without_encoding(project, run):
    write(project, f"{RAW}/Mein Plan.md", "# Mein Plan\n\n## Befehl `read`\n")
    run(project, "read")
    query = 'SELECT ?s WHERE { ?s u:heading "Befehl `read`" }'
    assert run(project, "ask", query).out.splitlines()[2:] == [
        f"| doc/{RAW}/Mein Plan#befehl-`read` |"
    ]
    graph = (project / LOCAL / "graph.ttl").read_text(encoding="utf-8")
    assert f"<{BASE}doc/{RAW}/Mein%20Plan#befehl-%60read%60>" in graph


def test_ask_json_keeps_encoded_iri(project, run):
    write(project, f"{RAW}/Mein Plan.md", "# Mein Plan\n")
    run(project, "read")
    result = run(project, "ask", "--json", "SELECT ?d WHERE { ?d u:title 'Mein Plan' }")
    [binding] = json.loads(result.out)["results"]["bindings"]
    assert binding["d"]["value"] == f"{BASE}doc/{RAW}/Mein%20Plan"


def test_names_with_space_and_with_percent_sign_stay_two_documents(project, run):
    write(project, f"{RAW}/a b.md", "Text\n")
    write(project, f"{RAW}/a%20b.md", "Text\n")
    run(project, "read")
    assert run(project, "check").code == 0
    query = "SELECT ?d WHERE { ?d u:title ?t . FILTER(STRSTARTS(?t, 'a')) } ORDER BY ?d"
    assert run(project, "ask", query).out.splitlines()[2:] == [
        f"| doc/{RAW}/a b |",
        f"| doc/{RAW}/a%20b |",
    ]
    graph = (project / LOCAL / "graph.ttl").read_text(encoding="utf-8")
    assert f"<{BASE}doc/{RAW}/a%20b>" in graph
    assert f"<{BASE}doc/{RAW}/a%2520b>" in graph


def test_check_message_shows_source_without_encoding(project, run):
    write(
        project,
        f"{RAW}/Mein Plan.md",
        '---\nexists because of: "[[A11Y/BR-01]]"\n---\n# Mein Plan\n',
    )
    run(project, "read")
    result = run(project, "check", "--json")
    [finding] = json.loads(result.out)
    assert finding["code"] == "E-REL-TYPE"
    assert f"doc/{RAW}/Mein Plan" in finding["message"]
    assert "%20" not in finding["message"]
