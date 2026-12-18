import copy

import pyoxigraph as ox
import pytest
import yaml

from tests.test_views import CONFIG as NOTES_CONFIG
from understander import i18n
from understander.config import RESERVED, ConfigError, load, normalize_path, parse


@pytest.fixture
def demo_data(demo_project):
    return yaml.safe_load((demo_project / "understander.yml").read_text(encoding="utf-8"))


def errors_of(data) -> list[str]:
    with pytest.raises(ConfigError) as info:
        parse(data)
    return info.value.messages


def test_load_demo_config_returns_types_and_relations(demo_project):
    config = load(demo_project)
    assert config.base == "https://example.org/simulation/"
    assert len(config.document_types) == 7
    assert sum(t.id_required for t in config.document_types.values()) == 6
    assert len(config.block_types) == 10
    assert len(config.relations) == 12
    assert config.relation_by_field("Exists  because OF").key == "derives-from"
    assert config.relation_by_field("derives-from") is None


def test_config_quads_of_demo_are_in_reference_graph(demo_project):
    # The meaning of a reserved relation is in the language of the project
    i18n.activate("en")
    config = load(demo_project)
    reference = ox.Store()
    reference.load(
        path=str(demo_project.parent / "expected" / "graph.ttl"), format=ox.RdfFormat.TURTLE
    )
    expected = {q.triple for q in reference}
    quads = config.quads()
    assert len(quads) == len({q.triple for q in quads})
    assert {q.triple for q in quads} <= expected


def test_block_type_of_block_id_returns_block_type_or_message(demo_project):
    config = load(demo_project)
    assert config.block_type_of("AC-1")[0].key == "acceptance-criterion"
    assert config.block_type_of("ac-1-2")[0].key == "acceptance-criterion"
    part, message = config.block_type_of("screenreader")
    assert part is None
    assert "screenreader" in message
    assert "names no block type" in message
    assert "Declared are: ac, asm, clm, dec, def, met, oos, oq, quo, rat." in message
    part, message = config.block_type_of("mes-1")
    assert part is None
    assert "mes-1" in message
    assert "'mes'" in message
    assert "ac, asm, clm, dec, def, met, oos, oq, quo, rat" in message
    assert config.block_type_of("ac-")[0] is None


def test_block_type_of_without_block_types_names_none_as_declared():
    config = parse({"iri": {"base": "https://e.org/", "vocabulary": "https://e.org/o#"}})
    assert config.block_type_of("xy-1") == (
        None,
        (
            "The block ID ^xy-1 starts with 'xy'. This abbreviation is not declared in the "
            "configuration. Declared are: none."
        ),
    )


def test_document_types_of_nested_paths_uses_longest_path(demo_data):
    data = copy.deepcopy(demo_data)
    data["document_types"]["glossary"] = {"path": "wiki/concepts/raw/glossar", "label": "Glossar"}
    config = parse(data)
    assert config.document_types_of("wiki/concepts/raw/glossar/a.md") == ["glossary"]
    assert config.document_types_of("wiki/concepts/raw/b.md") == ["concept"]
    assert config.document_types_of("wiki/b.md") == []
    assert config.shared_folders() == {}


@pytest.mark.parametrize(
    ("paths", "file", "types", "shared"),
    [
        # several types with the longest path, by key
        (
            {"note": "logs", "log": "logs", "all": "."},
            "logs/a.md",
            ["log", "note"],
            {"logs": ["log", "note"]},
        ),
        # a longer path of one type wins over the shared folder
        ({"note": "logs", "log": "logs", "day": "logs/2026"}, "logs/2026/a.md", ["day"], None),
        # the project folder, also as ./
        ({"a": ".", "b": "./"}, "x/a.md", ["a", "b"], {"": ["a", "b"]}),
    ],
    ids=["same-path", "longer-path", "project-folder"],
)
def test_document_types_of_shared_folder_gives_all_types(paths, file, types, shared):
    # Without type the file names no type, explain names the folder
    config = parse(
        {
            "iri": {"base": "https://example.org/x/", "vocabulary": "https://example.org/x/o#"},
            "document_types": {k: {"label": k, "path": v} for k, v in paths.items()},
        }
    )
    assert config.document_types_of(file) == types
    if shared is not None:
        assert config.shared_folders() == shared


def test_parse_without_top_level_keys_defaults_to_empty():
    config = parse({"iri": {"base": "https://e.org/", "vocabulary": "https://e.org/o#"}})
    assert config.relations == {}
    assert config.read_paths() == []


# Checks on loading: each message names the relation, document type or block type


def test_parse_duplicate_field_name_reports_both_relations(demo_data):
    demo_data["relations"]["resolves"]["field"] = "Exists because of"
    messages = errors_of(demo_data)
    assert any("Relation 'resolves'" in m and "derives-from" in m for m in messages)


@pytest.mark.parametrize(
    ("key", "both_directions"), [("conflicts-with", None), ("applies-unless", True)]
)
def test_parse_acyclic_at_relation_in_both_directions_reports_error(
    demo_data, key, both_directions
):
    # conflicts-with applies in both directions like a relation with both_directions
    relation = demo_data["relations"][key]
    relation["acyclic"] = True
    if both_directions is not None:
        relation["both_directions"] = both_directions
    message = (
        f"Relation '{key}': acyclic does not apply to a relation that applies in both "
        "directions. Such a relation always forms a cycle."
    )
    assert errors_of(demo_data) == [message]


@pytest.mark.parametrize("both_directions", [None, False])
def test_parse_write_once_without_both_directions_reports_error(demo_data, both_directions):
    relation = demo_data["relations"]["applies-unless"]
    del relation["both_directions"]
    if both_directions is not None:
        relation["both_directions"] = both_directions
    messages = errors_of(demo_data)
    assert messages == [
        "Relation 'applies-unless': write_once requires a relation that applies in both directions."
    ]


@pytest.mark.parametrize(
    ("key", "value"),
    [("meaning", "The document exists because of the target."), ("both_directions", True)],
)
def test_parse_meaning_or_both_directions_at_reserved_relation_reports_error(demo_data, key, value):
    demo_data["relations"]["derives-from"][key] = value
    message = (
        f"Relation 'derives-from': {key} is not allowed at a reserved relation, because "
        f"understander sets it. Remove {key}."
    )
    assert errors_of(demo_data) == [message]


def test_parse_reserved_relation_has_meaning_of_understander_in_language_of_call(demo_data):
    i18n.activate("de")
    relations = parse(demo_data).relations
    assert relations["derives-from"].meaning == "Die Quelle existiert, weil das Ziel existiert."
    assert relations["derives-from"].reserved
    assert not relations["applies-if"].reserved
    assert relations["applies-if"].meaning == demo_data["relations"]["applies-if"]["meaning"]


def test_parse_reserved_relations_have_built_in_behaviour(demo_data):
    relations = parse(demo_data).relations
    followed = {
        key: (r.why, r.what_if, r.both_directions, r.replaces, r.document_target, r.parts)
        for key, r in relations.items()
        if key in RESERVED
    }
    assert followed == {
        "derives-from": (True, True, False, False, False, False),
        "resolves": (True, True, False, False, False, False),
        "constrained-by": (False, True, False, False, False, False),
        "informed-by": (False, True, False, False, False, False),
        "conflicts-with": (False, True, True, False, False, False),
        "supersedes": (False, False, False, True, True, False),
        "quotes": (True, True, False, False, False, False),
        "supports": (False, True, False, False, False, True),
        "opposes": (False, True, False, False, False, True),
    }
    r = relations["applies-unless"]
    assert (r.why, r.what_if, r.replaces, r.document_target, r.parts) == (False,) * 5


def test_parse_reserved_block_type_has_meaning_of_understander_in_language_of_call(demo_data):
    i18n.activate("de")
    block_types = parse(demo_data).block_types
    assert (
        block_types["question"].description == "Frage, die der Text stellt, offen oder beantwortet."
    )
    assert block_types["question"].reserved
    own = block_types["acceptance-criterion"]
    assert not own.reserved
    assert own.description == demo_data["block_types"]["acceptance-criterion"]["description"]


@pytest.mark.parametrize(("language", "label"), [("de", "Abgrenzung"), ("en", "Out of scope")])
def test_parse_reserved_block_type_without_label_has_label_of_understander(
    demo_data, language, label
):
    i18n.activate(language)
    del demo_data["block_types"]["out-of-scope"]["label"]
    block_types = parse(demo_data).block_types
    assert block_types["out-of-scope"].label == label
    assert block_types["question"].label == demo_data["block_types"]["question"]["label"]


def test_load_reserved_block_type_with_label_without_value_has_label_of_understander(tmp_path):
    # An empty value such as label: counts as a missing one
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "block_types:\n"
        "  claim:\n    abbreviation: clm\n    label:\n"
        "  rationale: {abbreviation: why, label: null}\n"
        "  note: {abbreviation: nt, label:}\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError) as info:
        load(tmp_path)
    # Only the block type of the project needs label
    assert info.value.messages == ["Block type 'note': 'label' is missing."]
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "block_types:\n"
        "  claim:\n    abbreviation: clm\n    label:\n"
        "  rationale: {abbreviation: why, label: null}\n",
        encoding="utf-8",
    )
    block_types = load(tmp_path).block_types
    assert (block_types["claim"].label, block_types["rationale"].label) == ("Claim", "Rationale")


def test_parse_reserved_block_type_with_empty_label_is_error(demo_data):
    demo_data["block_types"]["question"]["label"] = " "
    assert errors_of(demo_data) == ["Block type 'question': 'label' is empty."]


def test_parse_reserved_block_type_with_description_is_error(demo_data):
    demo_data["block_types"]["claim"]["description"] = "Aussage."
    assert errors_of(demo_data) == [
        (
            "Block type 'claim': description is not allowed at a reserved block type, because "
            "understander sets its meaning. Remove description."
        )
    ]


def test_parse_relation_with_own_key_needs_meaning(demo_data):
    del demo_data["relations"]["applies-if"]["meaning"]
    assert any("'applies-if'" in m and "'meaning' is missing" in m for m in errors_of(demo_data))


def test_parse_unknown_type_in_allowed_reports_type(demo_data):
    demo_data["relations"]["resolves"]["allowed"][0]["to"] = ["feature"]
    messages = errors_of(demo_data)
    assert any("Relation 'resolves'" in m and "'feature'" in m for m in messages)


def test_parse_document_type_without_path_reports_error(demo_data):
    del demo_data["document_types"]["specification"]["path"]
    messages = errors_of(demo_data)
    assert any("Document type 'specification'" in m and "'path' is missing" in m for m in messages)


# The remaining checks of the configuration


def test_load_invalid_yaml_raises_config_error(tmp_path):
    (tmp_path / "understander.yml").write_text("iri: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="is not valid YAML") as info:
        load(tmp_path)
    [message] = info.value.messages
    assert "line 2" in message


@pytest.mark.parametrize("key", ["base", "vocabulary"])
def test_parse_without_iri_reports_missing_key(demo_data, key):
    del demo_data["iri"][key]
    assert any(f"'{key}' is missing" in m for m in errors_of(demo_data))


def test_parse_invalid_iri_reports_error(demo_data):
    demo_data["iri"]["base"] = "keine iri"
    assert errors_of(demo_data) == [f"iri: 'base' is not a valid IRI: {_invalid_iri_error()}."]


@pytest.mark.parametrize(
    ("table", "key"),
    [
        ("relations", "DerivesFrom"),
        ("document_types", "Feature"),
        ("document_types", "wiki_page"),
        ("block_types", "-ac"),
    ],
)
def test_parse_key_in_wrong_format_reports_rule(demo_data, table, key):
    entry = next(iter(demo_data[table].values()))
    demo_data[table][key] = copy.deepcopy(entry)
    if table == "block_types":
        demo_data[table][key]["abbreviation"] = "zz"
    if table == "relations":
        demo_data[table][key]["field"] = "anderes feld"
    assert any(f"'{key}'" in m and "lowercase letters" in m for m in errors_of(demo_data))


def test_parse_key_in_wrong_format_message_has_no_example(demo_data):
    demo_data["relations"]["DerivesFrom"] = demo_data["relations"].pop("derives-from")
    [message] = [m for m in errors_of(demo_data) if "lowercase letters" in m]
    assert message == (
        "Relation 'DerivesFrom': A key consists of lowercase letters, digits and hyphens."
    )


def test_parse_unknown_key_in_relation_reports_key(demo_data):
    demo_data["relations"]["resolves"]["requird"] = ["specification"]
    assert any("unknown key requird" in m for m in errors_of(demo_data))


def test_parse_impact_reports_unknown_key(demo_data):
    """impact is no key of a relation."""
    demo_data["relations"]["derives-from"]["impact"] = True
    assert errors_of(demo_data) == ["Relation 'derives-from': unknown key impact."]


def test_parse_symmetric_reports_unknown_key(demo_data):
    relation = demo_data["relations"]["applies-unless"]
    relation["symmetric"] = relation.pop("both_directions")
    del relation["write_once"]
    assert errors_of(demo_data) == ["Relation 'applies-unless': unknown key symmetric."]


def test_parse_document_type_with_only_label_and_path_has_defaults(demo_data):
    demo_data["document_types"]["note"] = {"label": "Notiz", "path": "notes/"}
    note = parse(demo_data).document_types["note"]
    assert (note.path, note.description, note.prefix) == ("notes", None, None)
    assert (note.color, note.id_required) == ("#ffffff", False)


@pytest.mark.parametrize("color", ["#ABC", "#fff2cc"])
def test_parse_color_with_three_or_six_hex_digits_is_kept(demo_data, color):
    demo_data["document_types"]["concept"]["color"] = color
    demo_data["relations"]["derives-from"]["color"] = color
    config = parse(demo_data)
    assert (config.document_types["concept"].color, config.relations["derives-from"].color) == (
        color,
        color,
    )


def test_parse_relation_without_both_directions_has_defaults(demo_data):
    relation = parse(demo_data).relations["derives-from"]
    assert (relation.both_directions, relation.write_once) == (False, False)
    conflicts = parse(demo_data).relations["conflicts-with"]
    assert (conflicts.both_directions, conflicts.write_once) == (True, True)


def test_parse_metadata_key_as_field_name_reports_error(demo_data):
    demo_data["relations"]["resolves"]["field"] = "Tags"
    assert any("metadata key" in m for m in errors_of(demo_data))


def test_parse_relation_without_meaning_reports_error(demo_data):
    del demo_data["relations"]["fulfills"]["meaning"]
    assert any(
        "Relation 'fulfills'" in m and "'meaning' is missing" in m for m in errors_of(demo_data)
    )


def test_parse_abbreviation_in_uppercase_reports_error(demo_data):
    demo_data["block_types"]["quote"]["abbreviation"] = "AC"
    assert any("Block type 'quote'" in m and "lowercase letters" in m for m in errors_of(demo_data))


def test_parse_duplicate_abbreviation_reports_both_block_types(demo_data):
    demo_data["block_types"]["quote"]["abbreviation"] = "dec"
    messages = errors_of(demo_data)
    assert any("Block type 'decision'" in m and "'dec'" in m and "'quote'" in m for m in messages)


def test_parse_same_key_for_document_type_and_block_type_reports_each_key(demo_data):
    """Both would stand in the graph as the same class, so a query or rule for the document
    type would also find each block of the block type."""
    for key in ("question", "decision"):
        demo_data["document_types"][key] = {"label": key.title(), "path": key}
    assert errors_of(demo_data) == [
        f"Document type '{key}': The block type '{key}' has the same key. Rename one of them, "
        "so that queries and rules can tell documents from blocks."
        for key in ("decision", "question")
    ]


@pytest.mark.parametrize(
    ("table", "key", "field"),
    [
        ("document_types", "specification", "label"),
        ("document_types", "concept", "path"),
        ("document_types", "concept", "label"),
        ("block_types", "quote", "abbreviation"),
        ("block_types", "acceptance-criterion", "label"),
    ],
)
def test_parse_entry_without_required_key_reports_key(demo_data, table, key, field):
    del demo_data[table][key][field]
    assert any(f"'{key}'" in m and f"'{field}' is missing" in m for m in errors_of(demo_data))


@pytest.mark.parametrize(
    ("relation", "key", "value", "text"),
    [
        ("applies-unless", "both_directions", "ja", "true or false"),
        ("conflicts-with", "write_once", 1, "true or false"),
        ("supersedes", "max_incoming", -1, "integer of 0 or more"),
        ("supersedes", "max_incoming", True, "integer of 0 or more"),
        ("derives-from", "required", "specification", "list"),
        ("applies-if", "incompatible", "applies-unless", "list"),
        ("derives-from", "allowed", {"from": ["specification"]}, "list"),
        ("derives-from", "color", 28, "text"),
        ("derives-from", "field", 1, "text"),
    ],
)
def test_parse_value_of_wrong_type_reports_expected_type(demo_data, relation, key, value, text):
    demo_data["relations"][relation][key] = value
    assert any(f"Relation '{relation}'" in m and text in m for m in errors_of(demo_data))


# Unknown keys end loading


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda d: d.update(artifact_types=d.pop("document_types")),
            "understander.yml: unknown key artifact_types.",
        ),
        (lambda d: d.update(stages=[["concept"]]), "understander.yml: unknown key stages."),
        (lambda d: d["iri"].update(artifacts="https://e.org/"), "iri: unknown key artifacts."),
        (
            lambda d: d["document_types"]["concept"].update(id_requried=True),
            "Document type 'concept': unknown key id_requried.",
        ),
        (
            lambda d: d["block_types"]["decision"].update(color="#fff", prefix="D"),
            "Block type 'decision': unknown keys color, prefix.",
        ),
        (
            lambda d: d["relations"]["fulfills"]["allowed"][0].update(to_type=["x"], via=["y"]),
            "Relation 'fulfills': unknown keys in allowed: to_type, via.",
        ),
    ],
)
def test_parse_unknown_key_reports_key_and_place(demo_data, change, message):
    change(demo_data)
    assert message in errors_of(demo_data)


def test_read_with_unknown_key_ends_with_2_and_names_key(project, run):
    path = project / "understander.yml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("\ndocument_types:\n", "\nartifact_types:\n"), encoding="utf-8", newline="\n"
    )
    result = run(project, "read")
    assert result.code == 2
    assert "  understander.yml: unknown key artifact_types." in result.err.splitlines()


def test_parse_id_required_not_boolean_reports_type(demo_data):
    demo_data["document_types"]["concept"]["id_required"] = "ja"
    assert errors_of(demo_data) == [
        "Document type 'concept': 'id_required' must be true or false, is 'ja'."
    ]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda d: d["relations"]["fulfills"].update(write_once="yes"),
            "Relation 'fulfills': 'write_once' must be true or false, is 'yes'.",
        ),
        (
            lambda d: d["relations"]["fulfills"].update(same_type="yes"),
            "Relation 'fulfills': 'same_type' must be true or false, is 'yes'.",
        ),
        (
            lambda d: d["relations"]["applies-if"]["allowed"][0].update(required="yes"),
            "Relation 'applies-if', allowed: 'required' must be true or false, is 'yes'.",
        ),
    ],
)
def test_parse_flag_not_boolean_reports_only_its_type(demo_data, change, message):
    """A flag that is not true or false counts as false, so it gives no error that needs true."""
    change(demo_data)
    assert errors_of(demo_data) == [message]


def test_parse_type_without_id_required_in_required_is_valid(demo_data):
    demo_data["relations"]["derives-from"]["required"].append("concept")
    assert "concept" in parse(demo_data).relations["derives-from"].required


def test_parse_unknown_type_in_required_reports_type(demo_data):
    demo_data["relations"]["derives-from"]["required"].append("feature")
    assert errors_of(demo_data) == [
        "Relation 'derives-from': required names the unknown type 'feature'."
    ]


def test_parse_unknown_block_type_in_allowed_reports_block_type(demo_data):
    demo_data["relations"]["fulfills"]["allowed"][0]["to_block"] = "criterion"
    assert any("unknown block type 'criterion'" in m for m in errors_of(demo_data))


def test_parse_unknown_key_in_allowed_reports_key(demo_data):
    demo_data["relations"]["fulfills"]["allowed"][0]["to_type"] = ["specification"]
    assert any("unknown key in allowed: to_type" in m for m in errors_of(demo_data))


def test_parse_unknown_relation_in_incompatible_reports_relation(demo_data):
    demo_data["relations"]["applies-if"]["incompatible"] = ["applies-never"]
    assert any("'applies-never'" in m for m in errors_of(demo_data))


def test_parse_two_errors_reports_both(demo_data):
    del demo_data["relations"]["fulfills"]["meaning"]
    demo_data["relations"]["conflicts-with"]["acyclic"] = True
    assert len(errors_of(demo_data)) == 2


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["block_types"]["acceptance-criterion"].pop("abbreviation"),
        lambda d: d["block_types"]["acceptance-criterion"].update(abbreviation="AC"),
        lambda d: d["block_types"]["quote"].update(abbreviation="ac"),
    ],
)
def test_parse_error_in_block_type_reports_errors_of_later_block_types(demo_data, change):
    change(demo_data)
    del demo_data["block_types"]["metric"]["label"]
    assert "Block type 'metric': 'label' is missing." in errors_of(demo_data)


def test_parse_document_type_without_label_reports_only_missing_label(demo_data):
    """The type is left out, so its path is not checked, and the types after it stay known."""
    demo_data["document_types"] = {"x": {"path": "../x"}, **demo_data["document_types"]}
    assert errors_of(demo_data) == ["Document type 'x': 'label' is missing."]


def test_parse_root_not_a_mapping_names_config_file():
    assert errors_of(["iri"])[0].startswith("understander.yml: ")


def _invalid_iri_error() -> str:
    try:
        ox.NamedNode("keine iri")
    except ValueError as e:
        return str(e)
    raise AssertionError


@pytest.mark.parametrize(
    ("change", "place", "values"),
    [
        (lambda d: d.update(iri=[]), "iri", []),
        (lambda d: d["iri"].update(base="keine iri"), "iri", ["'base'", _invalid_iri_error()]),
        (lambda d: d.update(document_types=[]), "document_types", []),
        (lambda d: d.update(block_types=[]), "block_types", []),
        (lambda d: d.update(relations=[]), "relations", []),
        (lambda d: d["document_types"].update(concept=[]), "Document type 'concept'", []),
        (lambda d: d["block_types"].update(quote=[]), "Block type 'quote'", []),
        (lambda d: d["relations"].update(fulfills=[]), "Relation 'fulfills'", []),
        (
            lambda d: d["relations"]["fulfills"].update(allowed=["x"]),
            "Relation 'fulfills', allowed",
            [],
        ),
        (
            lambda d: d["relations"]["fulfills"]["allowed"][0].update({"from": "x"}),
            "Relation 'fulfills', allowed, from",
            [],
        ),
        (
            lambda d: d["relations"]["fulfills"]["allowed"][0].update(to="x"),
            "Relation 'fulfills', allowed, to",
            [],
        ),
        (
            lambda d: d["relations"]["fulfills"]["allowed"][0].update(to_block=5),
            "Relation 'fulfills', allowed",
            ["'to_block'", "5"],
        ),
        (
            lambda d: d["relations"]["fulfills"]["allowed"][0].update(to_block="criterion"),
            "Relation 'fulfills'",
            ["'criterion'"],
        ),
        (
            lambda d: d["document_types"]["concept"].update(description=5),
            "Document type 'concept'",
            ["'description'", "5"],
        ),
        (
            lambda d: d["document_types"]["concept"].update(prefix=5),
            "Document type 'concept'",
            ["'prefix'", "5"],
        ),
        (
            lambda d: d["document_types"]["concept"].update(prefix="1a"),
            "Document type 'concept'",
            ["prefix '1a' must start with a letter"],
        ),
        (
            lambda d: d["document_types"]["concept"].update(required_metadata=["unknown"]),
            "Document type 'concept'",
            ["required_metadata names 'unknown'"],
        ),
        (
            lambda d: d["document_types"]["concept"].update(required_metadata="title"),
            "Document type 'concept', required_metadata",
            ["expected a list of text values"],
        ),
        (
            lambda d: d["document_types"]["concept"].update(color=5),
            "Document type 'concept'",
            ["'color'", "5"],
        ),
        (
            lambda d: d["document_types"]["concept"].update(color="red"),
            "Document type 'concept'",
            ["'color'", "#fff2cc", "'red'"],
        ),
        (
            lambda d: d["relations"]["derives-from"].update(color="rgb(1,2,3)"),
            "Relation 'derives-from'",
            ["'color'", "'rgb(1,2,3)'"],
        ),
        (
            lambda d: d["relations"]["derives-from"].update(color="#28a745\nclick n0"),
            "Relation 'derives-from'",
            ["'color'", "'#28a745\\nclick n0'"],
        ),
        (
            lambda d: d["relations"]["derives-from"].update(color="#28a7"),
            "Relation 'derives-from'",
            ["'color'", "'#28a7'"],
        ),
        (
            lambda d: d["block_types"]["quote"].update(description=5),
            "Block type 'quote'",
            ["'description'", "5"],
        ),
        (
            lambda d: d["block_types"]["quote"].update(abbreviation="QUO"),
            "Block type 'quote'",
            ["'QUO'"],
        ),
        (
            lambda d: d["relations"]["derives-from"].update(acyclic="ja"),
            "Relation 'derives-from'",
            ["'acyclic'", "'ja'"],
        ),
        (
            lambda d: d["relations"]["applies-unless"].update(both_directions="ja"),
            "Relation 'applies-unless'",
            ["'both_directions'", "'ja'"],
        ),
        (
            lambda d: d["relations"]["supersedes"].update(max_incoming=-1),
            "Relation 'supersedes'",
            ["max_incoming", "-1"],
        ),
        (
            lambda d: d["relations"]["resolves"].update(field="Exists because of"),
            "Relation 'resolves'",
            ["'Exists because of'", "'derives-from'"],
        ),
        (
            lambda d: d["relations"]["resolves"].update(field="Tags"),
            "Relation 'resolves'",
            ["'Tags'"],
        ),
        (
            lambda d: d["relations"]["applies-if"].update(incompatible=["applies-never"]),
            "Relation 'applies-if'",
            ["'applies-never'"],
        ),
    ],
)
def test_parse_error_names_place_and_value(demo_data, change, place, values):
    change(demo_data)
    first = errors_of(demo_data)[0]
    assert first.startswith(f"{place}: ")
    for value in values:
        assert value in first


def test_parse_max_incoming_0_is_valid(demo_data):
    demo_data["relations"]["supersedes"]["max_incoming"] = 0
    assert parse(demo_data).relations["supersedes"].max_incoming == 0


def test_parse_relation_without_field_uses_key_as_field_name(demo_data):
    del demo_data["relations"]["derives-from"]["field"]
    assert parse(demo_data).relation_by_field("derives-from").key == "derives-from"


def test_load_config_not_in_utf8_raises_config_error(demo_project, tmp_path):
    text = (demo_project / "understander.yml").read_text(encoding="utf-8") + "# geändert\n"
    # Windows-1252 also has the quotation marks of the comments
    (tmp_path / "understander.yml").write_bytes(text.encode("cp1252"))
    with pytest.raises(ConfigError, match="not saved as UTF-8") as info:
        load(tmp_path)
    [message] = info.value.messages
    first = next(i for i, c in enumerate(text) if ord(c) > 127)
    assert f"line {text[:first].count(chr(10)) + 1}." in message


@pytest.mark.parametrize("text", ["", "\n", "# only a comment\n"])
def test_load_empty_config_raises_config_error(tmp_path, text):
    (tmp_path / "understander.yml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError):
        load(tmp_path)


def test_load_config_with_crlf_and_bom_equals_demo_config(demo_project, tmp_path):
    text = (demo_project / "understander.yml").read_text(encoding="utf-8")
    (tmp_path / "understander.yml").write_bytes(
        b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode("utf-8")
    )
    assert load(tmp_path) == load(demo_project)


@pytest.mark.parametrize(("value", "expected"), [(None, "en"), ("en", "en"), ("de", "de")])
def test_parse_language_is_english_by_default(demo_data, value, expected):
    data = copy.deepcopy(demo_data)
    data.pop("language", None)
    if value is not None:
        data["language"] = value
    assert parse(data).language == expected


KEY_NOT_TEXT = "Line {line}: YAML does not read the key {key} as text. Put the key in quotes."


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("document_types:\n  .inf: {label: Y, path: notes}\n", [(2, ".inf")]),
        ("block_types:\n  .nan: {abbreviation: y, label: Y}\n", [(2, ".nan")]),
        ("relations:\n  .inf:\n    field: x\n", [(2, ".inf")]),
        ("tags:\n  2026-01-01: {}\n", [(2, "2026-01-01")]),
        ("namespaces:\n  true: {}\n", [(2, "true")]),
        ("owners:\n  ~: {}\n", [(2, "~")]),
        ("paths:\n  12: notes\n", [(2, "12")]),
        ("x: {.nan: 1}\n.Inf: 2\n", [(1, ".nan"), (2, ".Inf")]),
        ("﻿x: 1\r\n.inf: 2\r\n", [(2, ".inf")]),
        # Each key once, also where aliases and a merge key repeat it
        ("a: &a {.inf: 1}\nb: &b [*a, *a]\nc: [*b, *b]\nd: {<<: *a, '.nan': 2}\n", [(1, ".inf")]),
    ],
)
def test_load_key_that_yaml_does_not_read_as_text_reports_key_as_in_file(tmp_path, text, found):
    (tmp_path / "understander.yml").write_text(text, encoding="utf-8", newline="")
    with pytest.raises(ConfigError) as error:
        load(tmp_path)
    assert error.value.messages == [KEY_NOT_TEXT.format(line=n, key=k) for n, k in found]


def test_load_key_that_yaml_does_not_read_as_text_after_repeated_alias_reports_key(tmp_path):
    # The values of the top level are checked from the last one back: c repeats the mapping
    # of b, which is already checked, before the value of a with the key .inf comes up
    text = "a:\n  .inf: 1\nb: &x {k: 1}\nc: *x\n"
    (tmp_path / "understander.yml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as error:
        load(tmp_path)
    assert error.value.messages == [KEY_NOT_TEXT.format(line=2, key=".inf")]


def test_check_with_key_that_yaml_does_not_read_as_text_ends_with_2_without_traceback(
    tmp_path, run
):
    text = NOTES_CONFIG.replace("document_types:\n", "document_types:\n  .inf: {label: Y}\n")
    (tmp_path / "understander.yml").write_text(text, encoding="utf-8")
    line = text.splitlines().index("  .inf: {label: Y}") + 1
    result = run(tmp_path, "check")
    assert result.code == 2
    assert result.err.splitlines() == [
        "understander.yml is invalid:",
        "  " + KEY_NOT_TEXT.format(line=line, key=".inf"),
    ]


def test_load_config_nested_too_deeply_raises_config_error(tmp_path):
    (tmp_path / "understander.yml").write_text(
        "x: " + "[" * 500 + "]" * 500 + "\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError) as error:
        load(tmp_path)
    assert error.value.messages == ["understander.yml is nested too deeply."]


def test_read_with_config_nested_too_deeply_ends_with_2_without_traceback(tmp_path, run):
    (tmp_path / "understander.yml").write_text(
        "x: " + "[" * 500 + "]" * 500 + "\n", encoding="utf-8"
    )
    result = run(tmp_path, "read")
    assert result.code == 2
    assert result.err.splitlines() == [
        "understander.yml is invalid:",
        "  understander.yml is nested too deeply.",
    ]


@pytest.mark.parametrize(
    "base",
    [
        "https://example.org/x#",
        "https://example.org/x",
        "https://example.org/x#/",
        "https://example.org/doc/?v=/",
        "https://example.org/?/",
    ],
)
def test_parse_base_without_slash_at_end_or_with_query_or_hash_reports_error(demo_data, base):
    demo_data["iri"]["base"] = base
    assert errors_of(demo_data) == [
        f"iri: 'base' must end with / and must not contain ? or #. It is '{base}'."
    ]


@pytest.mark.parametrize("base", ["https://example.org/a/./b/", "https://example.org/a/../b/"])
def test_parse_base_with_dot_segments_is_valid(demo_data, base):
    demo_data["iri"]["base"] = base
    assert parse(demo_data).base == base


def test_parse_vocabulary_with_hash_is_valid(demo_data):
    demo_data["iri"]["vocabulary"] = "https://example.org/x/onto#"
    assert parse(demo_data).vocabulary == "https://example.org/x/onto#"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("notes", "notes"),
        ("./notes/", "notes"),
        ("notes\\private", "notes/private"),
        (".\\notes\\", "notes"),
        ("notes//private/./", "notes/private"),
        (".", ""),
        ("./", ""),
        ("/notes", None),
        ("\\notes", None),
        ("C:\\notes", None),
        ("C:notes", None),
        ("..", None),
        ("notes/../other", None),
        ("..notes/x..", "..notes/x.."),
    ],
)
def test_normalize_path_gives_relative_path_or_none(value, expected):
    assert normalize_path(value) == expected


@pytest.mark.parametrize("path", ["/notes", "../notes", "discovery/../../x", "C:\\notes"])
def test_parse_path_outside_project_reports_error(demo_data, path):
    key = next(iter(demo_data["document_types"]))
    demo_data["document_types"][key]["path"] = path
    message = (
        f"Document type '{key}': path '{path}' must be relative to the project folder and "
        "must not contain '..'."
    )
    assert errors_of(demo_data) == [message]


def test_parse_path_is_normalized(demo_data):
    key = next(iter(demo_data["document_types"]))
    path = demo_data["document_types"][key]["path"]
    demo_data["document_types"][key]["path"] = "./" + path.replace("/", "\\") + "/"
    assert parse(demo_data).document_types[key].path == path


@pytest.mark.parametrize(
    ("path", "file", "expected"),
    [("", "a.md", "all"), ("", "notes/a.md", "note"), ("notes", "a.md", None)],
)
def test_document_types_of_with_empty_path_contains_every_file(path, file, expected):
    types = {"all": {"label": "All", "path": "."}, "note": {"label": "Note", "path": "notes"}}
    if path:
        del types["all"]
    config = parse(
        {
            "iri": {"base": "https://example.org/x/", "vocabulary": "https://example.org/x/o#"},
            "document_types": types,
        }
    )
    assert config.document_types_of(file) == ([expected] if expected else [])


# Limits at a relation and at a combination in allowed, and the sections owners, namespaces
# and tags


def test_parse_limits_at_relation_and_combination(demo_data):
    relation = demo_data["relations"]["derives-from"]
    relation["max_outgoing"] = 0
    relation["allowed"][0].update(max_outgoing=1, max_incoming=2)
    parsed = parse(demo_data).relations["derives-from"]
    assert parsed.max_outgoing == 0
    assert (parsed.allowed[0].max_outgoing, parsed.allowed[0].max_incoming) == (1, 2)
    assert (parsed.allowed[1].max_outgoing, parsed.allowed[1].max_incoming) == (None, None)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda d: d["relations"]["supersedes"].update(max_outgoing=-1),
            "Relation 'supersedes': max_outgoing must be an integer of 0 or more, is -1.",
        ),
        (
            lambda d: d["relations"]["supersedes"]["allowed"][0].update(max_incoming="1"),
            "Relation 'supersedes', allowed: max_incoming must be an integer of 0 or more, is '1'.",
        ),
        (lambda d: d.update(owners=["business"]), "owners: expected a mapping of keys to values."),
        (
            lambda d: d["owners"].update(x=[1]),
            "owners: 'x': expected a mapping of keys to values.",
        ),
        (lambda d: d["tags"].update(x={"owner": "business"}), "tags: 'x': unknown key owner."),
        (lambda d: d["tags"].update(x={"owner": 5}), "tags: 'x': unknown key owner."),
        (lambda d: d["owners"].update(x={"label": 1}), "owners: 'x': 'label' must be text, is 1."),
        (
            lambda d: d["owners"].update(x={"description": 5}),
            "owners: 'x': 'description' must be text, is 5.",
        ),
        (
            lambda d: d["namespaces"]["A11Y"].update(owner=5),
            "namespaces: 'A11Y': 'owner' must be text, is 5.",
        ),
        (
            lambda d: d["namespaces"]["A11Y"].update(owner="legal"),
            "namespaces: 'A11Y' names the owner 'legal', which is not under owners.",
        ),
    ],
)
def test_parse_invalid_limit_or_value_section_reports_place(demo_data, change, message):
    change(demo_data)
    assert errors_of(demo_data) == [message]


@pytest.mark.parametrize("owners", ["missing", None, {}])
def test_parse_namespace_owner_without_owners_is_valid(demo_data, owners):
    """Without entries under owners, the owner of a namespace is not checked."""
    if owners == "missing":
        del demo_data["owners"]
    else:
        demo_data["owners"] = owners
    demo_data["namespaces"]["XY"] = None
    config = parse(demo_data)
    assert config.owners is None
    assert config.namespaces["A11Y"].owner == "business"
    assert config.namespaces["XY"].label is None
