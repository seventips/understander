import builtins
import io
import json
import shutil
import subprocess
import sys

import pytest

import understander
from tests.conftest import DOCUMENTATION, REQUIREMENTS
from understander import cli, core, mcp, start
from understander.cli import application, main


# Without a command the help of understander --help, with exit code 2
def test_main_without_command_prints_help_on_stdout_and_ends_with_2(capsys):
    assert main([]) == 2
    without = capsys.readouterr()
    with pytest.raises(SystemExit) as info:
        main(["--help"])
    assert info.value.code == 0
    assert without.out == capsys.readouterr().out
    assert without.out.startswith("usage: understander")
    assert without.err == ""


def test_main_without_arguments_reads_them_from_command_line(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["understander", "--version"])
    with pytest.raises(SystemExit) as info:
        main()
    assert info.value.code == 0
    assert capsys.readouterr().out.startswith("understander ")


def test_main_with_ctrl_c_ends_with_130_without_traceback(tmp_path, monkeypatch, capsys):
    def interrupted(*_args):
        raise KeyboardInterrupt

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("understander.core.load_config", interrupted)
    assert main(["read"]) == 130
    assert capsys.readouterr().err == "Interrupted.\n"


def test_utf8_output_switches_text_streams_to_utf8(monkeypatch):
    # The encoding of a console under Windows with a Western European code page
    streams = [io.TextIOWrapper(io.BytesIO(), encoding="cp1252") for _ in range(2)]
    monkeypatch.setattr(sys, "stdout", streams[0])
    monkeypatch.setattr(sys, "stderr", streams[1])
    application._utf8_output()  # noqa: SLF001 - pytest captures the output in streams without encoding
    assert [s.encoding for s in streams] == ["utf-8", "utf-8"]


def fail_import(monkeypatch, error: ImportError) -> None:
    """Let the import of pyoxigraph fail with error, as a missing DLL does under Windows."""
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "pyoxigraph":
            raise error
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


@pytest.mark.parametrize(
    ("language", "cause", "hint"),
    [
        (
            "en",
            "understander cannot load pyoxigraph: ",
            "Under Windows, pyoxigraph needs the Microsoft Visual C++ Redistributable: ",
        ),
        (
            "de",
            "understander kann pyoxigraph nicht laden: ",
            "Unter Windows braucht pyoxigraph das Microsoft Visual C++ Redistributable: ",
        ),
    ],
)
def test_start_without_pyoxigraph_under_windows_ends_with_2_and_names_redistributable(
    tmp_path, monkeypatch, language, cause, hint
):
    (tmp_path / "understander.yml").write_text(f"language: {language}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    # None in sys.modules makes the import fail, as a missing DLL does under Windows
    error = ImportError("DLL load failed while importing pyoxigraph: module not found")
    fail_import(monkeypatch, error)
    monkeypatch.setattr(sys, "platform", "win32")
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stderr", stream)
    assert start.main() == 2
    stream.flush()
    assert stream.encoding == "utf-8"
    lines = stream.buffer.getvalue().decode("utf-8").splitlines()  # ty: ignore[unresolved-attribute]
    assert len(lines) == 2
    assert lines[0] == cause + str(error)
    assert lines[1] == hint + start.VC_REDIST_URL


def test_start_without_pyoxigraph_writes_in_language_of_project_that_config_names(
    tmp_path, monkeypatch
):
    # Only the project that --config names sets a language, the current folder has none
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "understander.yml").write_text("language: de\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["understander", "--config", "sub/understander.yml", "read"])
    fail_import(monkeypatch, ImportError("DLL load failed while importing pyoxigraph"))
    monkeypatch.setattr(sys, "platform", "win32")
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stderr", stream)
    assert start.main() == 2
    stream.flush()
    text = stream.buffer.getvalue().decode("utf-8")
    assert text.startswith("understander kann pyoxigraph nicht laden: ")


@pytest.mark.parametrize(
    ("platform", "error"),
    [
        ("darwin", ImportError("cannot load pyoxigraph")),
        # the package is missing, so the Redistributable is not the cause
        ("win32", ModuleNotFoundError("No module named 'pyoxigraph'")),
    ],
)
def test_start_with_other_system_or_missing_package_raises_error(monkeypatch, platform, error):
    fail_import(monkeypatch, error)
    monkeypatch.setattr(sys, "platform", platform)
    with pytest.raises(type(error)):
        start.main()


def test_start_with_pyoxigraph_returns_exit_code_of_cli(monkeypatch):
    monkeypatch.setattr(cli, "main", lambda: 7)
    assert start.main() == 7


def test_start_of_server_with_pyoxigraph_returns_exit_code_of_server(monkeypatch):
    monkeypatch.setattr(mcp, "main", lambda: 7)
    assert start.mcp_main() == 7


# understander-mcp without the optional package mcp
NO_MCP = {
    "en": (
        "understander-mcp needs the optional package mcp of understander. Install it with pipx: "
        'pipx install --force "understander[mcp]"'
    ),
    "de": (
        "understander-mcp braucht das optionale Paket mcp von understander. Installieren mit "
        'pipx: pipx install --force "understander[mcp]"'
    ),
}


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("args", [[], ["--version"], ["--help"]], ids=["none", "version", "help"])
def test_server_without_package_mcp_ends_with_2_and_names_extra(
    tmp_path, monkeypatch, capsys, language, args
):
    (tmp_path / "understander.yml").write_text(f"language: {language}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["understander-mcp", *args])
    # None in sys.modules: find_spec finds no package mcp, as in an installation without the extra
    monkeypatch.setitem(sys.modules, "mcp", None)
    monkeypatch.setattr(mcp, "main", lambda: pytest.fail("the server started"))
    assert start.mcp_main() == 2
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", NO_MCP[language] + "\n")


def test_server_with_package_mcp_and_missing_dependency_raises_error(monkeypatch):
    # The package mcp is there and anyio, which it needs, is missing: a broken installation
    monkeypatch.setitem(sys.modules, "anyio", None)
    monkeypatch.delitem(sys.modules, "understander.mcp")
    monkeypatch.delattr(understander, "mcp")
    with pytest.raises(ModuleNotFoundError) as info:
        start.mcp_main()
    assert info.value.name == "anyio"


# The packages that only the extra mcp installs; None in sys.modules stops their import
WITHOUT_EXTRA = """
import sys
for name in ("mcp", "mcp_types", "anyio", "cryptography"):
    sys.modules[name] = None
from understander import start
sys.argv = sys.argv[1:]
entry = start.mcp_main if sys.argv[0] == "understander-mcp" else start.main
raise SystemExit(entry())
"""


def test_commands_run_without_packages_of_extra_mcp(tmp_path):
    # A command that imports mcp ends here with ModuleNotFoundError
    root = tmp_path / "demo"
    shutil.copytree(DOCUMENTATION, root, ignore=shutil.ignore_patterns("local"))

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-c", WITHOUT_EXTRA, *args]
        return subprocess.run(  # noqa: S603 - the Python of the tests with a fixed script
            command, cwd=root, capture_output=True, text=True, encoding="utf-8", check=False
        )

    for command in ("read", "check"):
        result = run("understander", command)
        assert (result.returncode, result.stderr) == (0, ""), command
    server = run("understander-mcp")
    assert (server.returncode, server.stderr) == (2, NO_MCP["en"] + "\n")


EXPECTED_FILES = sorted((REQUIREMENTS / "expected").glob("*.json"))


@pytest.mark.parametrize(
    "data",
    [
        *(json.loads(path.read_text(encoding="utf-8")) for path in EXPECTED_FILES),
        {},
        [],
        {"a": [], "b": {}, "c": [[], {}], "d": None, "e": True, "f": 1},
        ['Größe \x1b \u2028 "quoted" \\'],
    ],
    ids=[*(path.name for path in EXPECTED_FILES), "dict", "list", "empty", "text"],
)
def test_json_text_writes_like_json_dumps(data):
    assert core.json_text(data) == json.dumps(data, ensure_ascii=False, indent=2)


def test_json_text_writes_nesting_deeper_than_recursion_limit():
    data: dict = {"steps": []}
    inner = data
    for _ in range(sys.getrecursionlimit() + 100):
        inner["steps"].append({"steps": []})
        inner = inner["steps"][0]
    text = core.json_text(data)
    # Each level and the outer object, the innermost list as []
    assert text.count('"steps": [') == sys.getrecursionlimit() + 101


def test_invalid_yaml_date_keeps_help_available_and_reports_config_error(project, run):
    (project / "understander.yml").write_text("language: 2026-02-31\n", encoding="utf-8")
    with pytest.raises(SystemExit) as help_exit:
        run(project, "--help")
    assert help_exit.value.code == 0
    result = run(project, "read")
    assert result.code == 2
    assert "understander.yml is not valid YAML" in result.err
