"""--version and --config of understander and understander-mcp, join --force and create-folders."""

import json
import sys
from importlib import metadata

import pytest

from tests.test_join import CREATED
from tests.test_links import symlink
from understander import mcp
from understander.cli import main

VERSION = metadata.version("understander")
CONFIG = """iri:
  base: https://example.org/shop/
  vocabulary: https://example.org/shop/onto#
document_types:
  need: { label: Need, path: requirements/needs }
  feature: { label: Feature, path: requirements/features }
  note: { label: Note, path: . }
"""


@pytest.fixture
def shop(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    (root / "understander.yml").write_text(CONFIG, encoding="utf-8")
    return root


@pytest.mark.parametrize("option", ["--version", "-V"])
def test_version_option_prints_name_and_version(tmp_path, monkeypatch, capsys, option):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exit_info:
        main([option])
    assert (exit_info.value.code, capsys.readouterr().out) == (0, f"understander {VERSION}\n")


def test_version_option_of_server_prints_its_name(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        mcp.main(["--version"])
    assert capsys.readouterr().out == f"understander-mcp {VERSION}\n"


@pytest.mark.parametrize("option", ["--config", "-c"])
def test_config_option_reads_project_of_file_from_other_folder(shop, tmp_path, run, option):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = run(elsewhere, option, str(shop / "understander.yml"), "read", "--json")
    assert (result.code, result.err) == (0, "")
    assert (shop / ".understander" / "local" / "graph.ttl").is_file()
    assert not (elsewhere / ".understander").exists()


@pytest.mark.usefixtures("shop")
def test_config_option_with_relative_path_reads_project(tmp_path, run):
    result = run(tmp_path, "--config", "shop/understander.yml", "create-folders")
    assert result.out == "created: requirements/features\ncreated: requirements/needs\n"


@pytest.mark.parametrize("name", ["shop.yml", "."])
def test_config_option_with_other_name_ends_with_2(shop, run, name):
    result = run(shop, "--config", name, "read")
    message = "--config names a file understander.yml, such as docs/understander.yml.\n"
    assert (result.code, result.out, result.err) == (2, "", message)


def test_config_option_of_server_with_other_name_ends_with_2(shop, monkeypatch, capsys):
    monkeypatch.chdir(shop)
    assert mcp.main(["--config", "shop.yml"]) == 2
    assert "--config names a file understander.yml" in capsys.readouterr().err


@pytest.mark.usefixtures("shop")
def test_config_option_of_server_serves_project_of_file(tmp_path, monkeypatch):
    served = []

    async def serve(self):
        served.append(self.project)

    monkeypatch.setattr(mcp.Tools, "serve", serve)
    monkeypatch.chdir(tmp_path)
    assert mcp.main(["-c", "shop/understander.yml"]) == 0
    assert served == [tmp_path / "shop"]


@pytest.mark.usefixtures("shop")
def test_server_without_argv_takes_arguments_of_command_line(tmp_path, monkeypatch):
    # The console script understander-mcp calls main() without arguments
    served = []

    async def serve(self):
        served.append(self.project)

    monkeypatch.setattr(mcp.Tools, "serve", serve)
    monkeypatch.setattr(sys, "argv", ["understander-mcp", "-c", "shop/understander.yml"])
    monkeypatch.chdir(tmp_path)
    assert mcp.main() == 0
    assert served == [tmp_path / "shop"]


def test_ask_file_with_config_option_is_relative_to_current_folder(shop, tmp_path, run):
    run(shop, "read")
    (shop / "query.rq").write_text("ASK { ?s ?p ?o }", encoding="utf-8")
    result = run(tmp_path, "--config", "shop/understander.yml", "ask", "--file", "shop/query.rq")
    assert (result.code, result.out) == (0, "true\n")


# join --force


def test_join_force_replaces_configuration_with_scaffold(shop, tmp_path, run):
    result = run(shop, "join", "--force")
    assert (result.code, result.out) == (0, "changed: understander.yml\n")
    run(tmp_path, "join")
    assert (shop / "understander.yml").read_bytes() == (tmp_path / "understander.yml").read_bytes()


def test_join_force_on_scaffold_changes_nothing(tmp_path, run):
    run(tmp_path, "join")
    result = run(tmp_path, "join", "--force")
    assert (result.code, result.out, result.err) == (0, "", "")


def test_join_force_in_empty_folder_creates_scaffold(tmp_path, run):
    result = run(tmp_path, "join", "--force")
    assert (result.code, result.out) == (0, CREATED)


# create-folders


def test_create_folders_creates_missing_folders_sorted(shop, run):
    result = run(shop, "create-folders")
    assert (result.code, result.err) == (0, "")
    assert result.out == "created: requirements/features\ncreated: requirements/needs\n"
    assert (shop / "requirements" / "needs").is_dir()


def test_create_folders_skips_existing_folder_and_prints_json(shop, run):
    (shop / "requirements" / "needs").mkdir(parents=True)
    result = run(shop, "create-folders", "--json")
    assert (result.code, json.loads(result.out)) == (0, ["requirements/features"])
    assert json.loads(run(shop, "create-folders", "--json").out) == []


def test_create_folders_without_missing_folder_prints_nothing(shop, run):
    run(shop, "create-folders")
    result = run(shop, "create-folders")
    assert (result.code, result.out, result.err) == (0, "", "")


def test_create_folders_with_file_in_place_of_folder_ends_with_2(shop, run):
    (shop / "requirements").mkdir()
    (shop / "requirements" / "needs").write_text("", encoding="utf-8")
    result = run(shop, "create-folders")
    assert (result.code, result.err) == (2, "requirements/needs exists and is not a folder.\n")
    assert not (shop / "requirements" / "features").exists()


def test_create_folders_with_file_in_place_of_folder_above_ends_with_2(shop, run):
    (shop / "requirements").write_text("", encoding="utf-8")
    result = run(shop, "create-folders")
    assert (result.code, result.err) == (2, "requirements exists and is not a folder.\n")


def test_create_folders_through_link_outside_ends_with_2(shop, tmp_path, run):
    outside = tmp_path / "outside"
    outside.mkdir()
    (shop / "requirements").mkdir()
    symlink(shop / "requirements" / "needs", outside)
    result = run(shop, "create-folders")
    assert result.code == 2
    assert result.err.startswith("requirements/needs leads to ")
    assert "outside the project folder" in result.err
    assert list(outside.iterdir()) == []
    assert not (shop / "requirements" / "features").exists()


@pytest.mark.parametrize("as_json", [False, True], ids=["text", "json"])
def test_create_folders_with_paths_differing_in_case_names_each_folder_it_created(
    tmp_path, run, as_json
):
    # A file system that ignores case has one folder for Notes and notes, and creates the
    # folder after them
    probe = tmp_path / "Probe"
    probe.mkdir()
    ignores_case = (tmp_path / "probe").exists()
    probe.rmdir()
    (tmp_path / "understander.yml").write_text(
        "iri: {base: 'https://e.org/', vocabulary: 'https://e.org/o#'}\n"
        "document_types:\n  note: {label: Note, path: Notes}\n  memo: {label: Memo, path: notes}\n"
        "  log: {label: Log, path: zettel}\n",
        encoding="utf-8",
    )
    result = run(tmp_path, "create-folders", *(["--json"] if as_json else []))
    assert (result.code, result.err) == (0, "")
    created = ["Notes", "zettel"] if ignores_case else ["Notes", "notes", "zettel"]
    if as_json:
        assert json.loads(result.out) == created
    else:
        assert result.out == "".join(f"created: {name}\n" for name in created)
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_dir()) == created


def test_create_folders_skips_type_without_path_in_import_mode(tmp_path, run):
    (tmp_path / "shared.yml").write_text(
        "iri:\n  vocabulary: https://example.org/o#\ndocument_types:\n"
        "  need: { label: Need }\n  feature: { label: Feature }\n",
        encoding="utf-8",
    )
    (tmp_path / "understander.yml").write_text(
        "iri:\n  base: https://example.org/s/\nimport:\n  ontology: shared.yml\n"
        "paths:\n  need: needs\n",
        encoding="utf-8",
    )
    assert run(tmp_path, "create-folders").out == "created: needs\n"


def test_server_has_no_tool_create_folders(shop):
    from tests.test_mcp import call  # noqa: PLC0415 - the client of mcp starts slowly

    assert call(shop, "create-folders").is_error is True
