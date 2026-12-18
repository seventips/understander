"""Resolution of links."""

import re

import pytest

from tests.conftest import in_child
from understander import graph
from understander.config import parse
from understander.extract import Document, Finding, Marker, parse_link
from understander.graph import resolve, uses_service

BASE = "https://example.org/x/"


@pytest.fixture
def relation():
    config = parse(
        {
            "iri": {"base": BASE, "vocabulary": BASE + "o#"},
            "document_types": {"page": {"path": "notes", "label": "Page"}},
            "relations": {"based-on": {"field": "based on", "meaning": "Rests on the target."}},
        }
    )
    return config.relations["based-on"]


def document(file: str, markers: tuple[Marker, ...] = ()) -> Document:
    iri = BASE + "doc/" + file.removesuffix(".md")
    return Document(file=file, iri=iri, type="page", title=file, markers=list(markers))


def link_from_a(relation, link: str) -> Marker:
    return Marker("notes/a.md", 3, BASE + "doc/notes/a", relation, parse_link(link))


@pytest.mark.parametrize("link", ["plan", "notes/plan", "notes/Plan.md", "PLAN"])
def test_resolve_link_to_paths_differing_only_in_case_reports_ambiguous_target(relation, link):
    documents = [
        document("notes/Plan.md"),
        document("notes/a.md", (link_from_a(relation, link),)),
        document("notes/plan.md"),
    ]
    findings = []
    assert resolve(documents, findings) == {}
    assert [(f.code, f.file, f.line) for f in findings] == [("E-LINK-TARGET", "notes/a.md", 3)]
    assert findings[0].message == (
        f"Link target [[{link}]]: ambiguous: notes/Plan.md, notes/plan.md."
    )


@pytest.mark.parametrize("link", ["plan", "notes/PLAN.md"])
def test_resolve_link_to_one_path_in_other_case_gives_edge(relation, link):
    documents = [document("notes/Plan.md"), document("notes/a.md", (link_from_a(relation, link),))]
    findings = []
    edges = resolve(documents, findings)
    assert findings == []
    assert edges == {
        (BASE + "doc/notes/a", relation.iri, BASE + "doc/notes/Plan"): [("notes/a.md", 3, "")]
    }


# Up to three similar names of read files for a link without a file


@pytest.mark.parametrize(
    ("files", "link", "names"),
    [
        (["notes/plan.md"], "zzz", ""),
        # Regardless of case, with the spelling of the file; only the last part of the path counts
        (["notes/Plan.md"], "other/PLAM", " Similar name: Plan"),
        # Sorted by similarity, at most three names
        (
            ["notes/plan.md", "notes/plans.md", "notes/planet.md", "notes/planets.md"],
            "plam",
            " Similar names: plan, plans, planet",
        ),
        # A name of several files stands with the shortest ending that a link finds only it with
        (
            ["a/x/plan.md", "b/x/plan.md", "c/plan.md"],
            "plam",
            " Similar names: a/x/plan, b/x/plan, c/plan",
        ),
        # The link plan finds the file in the top folder, so the other one needs its folder
        (["plan.md", "a/plan.md"], "plam", " Similar names: a/plan, plan"),
        (
            ["p/plan.md", "q/plan.md", "r/plan.md", "s/plan.md"],
            "plam",
            " Similar names: p/plan, q/plan, r/plan",
        ),
    ],
)
def test_link_without_file_names_similar_names(relation, files, link, names):
    source = document("notes/a.md", (link_from_a(relation, link),))
    documents = [*(document(f) for f in files), source]
    findings = []
    unresolved = []
    resolve(documents, findings, unresolved)
    assert [f.message for f in findings] == [f"Link target [[{link}]]: no file found.{names}"]
    assert unresolved == [(BASE + "doc/notes/a", relation.iri, "notes/a.md", 3)]


# A link to a file that a finding keeps out of the graph


def unread(file: str, code: str) -> Finding:
    return Finding(code, file, 1, "message")


@pytest.mark.parametrize("code", sorted(graph.UNREAD_CODES))
@pytest.mark.parametrize("link", ["notes/log", "log#^st-1", "LOG.md"])
def test_link_to_unread_file_names_file_and_finding(relation, code, link):
    documents = [document("notes/plog.md"), document("notes/a.md", (link_from_a(relation, link),))]
    findings = [unread("notes/log.md", code)]
    unresolved = []
    resolve(documents, findings, unresolved)
    # No similar names, plog would be a new mistake
    message = (
        f"Link target [[{link}]]: understander does not read the file notes/log.md because of "
        f"the finding {code}."
    )
    assert [f.message for f in findings[1:]] == [message]
    assert unresolved == [(BASE + "doc/notes/a", relation.iri, "notes/a.md", 3)]


def test_link_to_several_unread_files_names_each_by_path(relation):
    documents = [document("notes/a.md", (link_from_a(relation, "log"),))]
    findings = [
        unread("z/log.md", "E-TYPE-AMBIGUOUS"),
        unread("a/log.md", "E-FRONT-MATTER"),
        unread("a/log.md", "E-FRONT-MATTER"),
    ]
    resolve(documents, findings)
    assert findings[-1].message == (
        "Link target [[log]]: understander does not read the file a/log.md because of the "
        "finding E-FRONT-MATTER and the file z/log.md because of the finding E-TYPE-AMBIGUOUS."
    )


@pytest.mark.parametrize(
    ("findings", "documents"),
    [
        # a finding that does not keep the file out of the graph
        ([unread("notes/log.md", "E-ID-MISSING")], ["notes/log.md"]),
        ([unread("notes/log.md", "E-LINK-TARGET")], []),
        # a read file with the path comes first
        ([unread("other/log.md", "E-TYPE-UNKNOWN")], ["notes/log.md"]),
    ],
    ids=["read-with-finding", "other-finding", "read-file-first"],
)
def test_link_to_file_with_other_finding_or_read_file_keeps_old_result(
    relation, findings, documents
):
    source = document("notes/a.md", (link_from_a(relation, "log"),))
    docs = [*(document(f) for f in documents), source]
    found = list(findings)
    resolve(docs, found)
    assert [f.message for f in found[len(findings) :]] == (
        [] if documents else ["Link target [[log]]: no file found."]
    )


def test_mention_of_unread_file_gives_no_finding():
    mention = Marker("notes/a.md", 3, BASE + "doc/notes/a", None, parse_link("log"))
    findings = [unread("notes/log.md", "E-TYPE-AMBIGUOUS")]
    assert resolve([document("notes/a.md", (mention,))], findings) == {}
    assert len(findings) == 1


BACKSLASH = chr(92)
URL = "<http://127.0.0.1:9/sparql>"


@pytest.mark.parametrize(
    "query",
    [
        f"SELECT * WHERE {{ SERVICE {URL} {{}} }}",
        f"SELECT * WHERE {{ SERVICE{URL}{{}} }}",
        f"SELECT * WHERE {{ ?s ?p 1SERVICE SILENT {URL} {{}} }}",
        f"SELECT * WHERE {{ ?s ?p trueSERVICE SILENT {URL} {{}} }}",
        f"SELECT * WHERE {{ FILTER(?a<?b)SERVICE#>\n SILENT {URL} {{}} }}",
        f"SELECT * WHERE {{ FILTER(?a<'>') SERVICE SILENT {URL} {{}} }}",
        # the comparison reading starts right after <, so '' is an empty string
        f"SELECT * WHERE {{ ?s ?p ?a FILTER(?a<'')SERVICE#'>\n SILENT {URL} {{}} }}",
        f"SELECT * WHERE {{ ?s ?p o:x{BACKSLASH}# . SERVICE {URL} {{}} }}",
        f"SELECT * WHERE {{ # c {BACKSLASH}u000a SERVICE {URL} {{}}\n}}",
        f"SELECT * WHERE {{ {BACKSLASH}{BACKSLASH}u0053ERVICE {URL} {{}} }}",
        "SELECT * WHERE { SERVICE:ep {} }",
        "SELECT * WHERE { SERVICEo:ep {} }",
        "SELECT * WHERE { ?s ?p trueSERVICEo:ep {} }",
        "SELECT * WHERE { ?s ?p ?o } # x\n SELECT * WHERE { service:x {} }",
        "SELECT * WHERE { ?s ?p ?a FILTER(?a<EXISTS{SERVICE?e{FILTER(?a>1)}}) }",
        "SELECT * WHERE { FILTER(EXISTS{?s ?p ?o}<?b)SERVICE#>\n ?e {} }",
        (
            "SELECT * WHERE { VALUES ?e { <http://127.0.0.1:9/a> } ?s <http://x/p> ?a ; "
            "<http://x/q> ?b FILTER(?a<?b)LATERAL{SERVICE?e{FILTER(?a>?b)}} }"
        ),
        (
            "SELECT * WHERE { VALUES ?e { <http://127.0.0.1:9/a> } ?s <http://x/p> ?a ; "
            "<http://x/q> ?b FILTER(?a < ?b) LATERAL { SERVICE ?e { FILTER(?a > ?b) } } }"
        ),
        f'SELECT * WHERE {{ BIND("x{BACKSLASH}u0022#" AS ?v) SERVICE {URL} {{ ?s ?p ?o }} }}',
        f"SELECT * WHERE {{ BIND('{BACKSLASH}u0027#' AS ?v) SERVICE {URL} {{}} }}",
        # Read as a comparison, ) leaves the parentheses and service could be the keyword
        "SELECT * WHERE { ?s <http://x/a(b)service> ?o }",
        # A blank node is a value as well
        "SELECT * WHERE { [] <http://x/a(b)service> ?o }",
        # Read as a comparison, the name SERVICE: with the escaped > reaches past the IRI
        f"SELECT * WHERE {{ ?s ?p ?a FILTER(?a<SERVICE:{BACKSLASH}> <http://127.0.0.1:9/> {{}}) }}",
    ],
)
def test_uses_service_with_keyword_in_any_reading_is_true(query):
    assert uses_service(query)


@pytest.mark.parametrize(
    "query",
    [
        f"SELECT * WHERE {{ ?s ?p ?o # SERVICE {URL} {{}}\n}}",
        'SELECT * WHERE { ?s ?p """x\' SERVICE """ }',
        "SELECT * WHERE { ?s ?p 'x'' SERVICE ' }",
        f'SELECT * WHERE {{ ?s ?p "a {BACKSLASH}" SERVICE" }}',
        "SELECT * WHERE { <http://x/service> <http://x/service#p> <http://service.org/a> }",
        "SELECT * WHERE { ?s ?p ?o FILTER(?o = <http://x/service#a>) }",
        "SELECT ?service $Service WHERE { ?service o:service o:x . _:service ?p ?o }",
        "SELECT * WHERE { ?s o:service:x ?o }",
        f"SELECT * WHERE {{ ?s ?p {BACKSLASH}U0011FFFF }}",
        # With the escapes replaced, the string ends at the quote. Before the < then stands
        # U+10FFFF, the last codepoint, and it is no value
        f'SELECT * WHERE {{ ?s ?p "{BACKSLASH}u0022 {BACKSLASH}U0010FFFF<x){{service>" }}',
        # At the start of the text no value stands before the <
        "<x){service> ?p ?o",
        # In the reading of <#a> as a comparison, # starts a comment up to the end of the line.
        # No value stands before the IRI on the next line, so it is only an IRI.
        "SELECT * WHERE { ?s <#a> ?o .\n<http://x/a)service> <#b> ?o }",
    ],
)
def test_uses_service_in_comment_string_iri_variable_or_name_is_false(query):
    assert not uses_service(query)


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("'" * 3 + "''a" * 20000, False),
        ('"' + BACKSLASH * 40000, False),
        ("?a<" * 20000, False),
        ("o:" + "x." * 20000 + " SERVICE", True),
    ],
)
def test_uses_service_with_long_unusual_input_ends(text, found):
    # The 60 seconds of in_child are only an emergency stop, so that the run fails instead of
    # hanging if the expression does not end
    code = (
        "import sys\nfrom understander.graph import uses_service\n"
        "print(uses_service(sys.stdin.buffer.read().decode('utf-8')))"
    )
    assert in_child(code, data=text) == f"{found}\n"


class CountedPattern:
    """SPARQL_TOKEN_RE with the number of its calls of match."""

    def __init__(self, pattern: re.Pattern) -> None:
        self.pattern = pattern
        self.calls = 0

    def match(self, text: str, position: int) -> re.Match | None:
        self.calls += 1
        return self.pattern.match(text, position)


def test_uses_service_visits_states_linear_in_length_of_text(monkeypatch):
    # Each <b> after a value is an IRI or a comparison, both readings meet again after it. The
    # search reads one token for each state it visits. If the readings multiplied, the 40 <b>
    # would give 2^40 states.
    counted = CountedPattern(graph.SPARQL_TOKEN_RE)
    monkeypatch.setattr(graph, "SPARQL_TOKEN_RE", counted)
    text = "ASK { ?s ?p ?a FILTER(" + "?a<b> " * 40 + ") }"
    assert not uses_service(text)
    assert 0 < counted.calls <= 2 * len(text)
