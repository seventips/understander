"""Output directory handling in the standalone benchmark generator."""

from pathlib import Path

import pytest
from bench.generate import generate, prepare_output


@pytest.mark.parametrize("existing", [True, False])
def test_generate_in_empty_or_new_folder(tmp_path: Path, *, existing: bool) -> None:
    output = tmp_path / "nested" / "benchmark"
    if existing:
        output.mkdir(parents=True)
    generate(prepare_output(output), 1)
    assert (output / "understander.yml").is_file()
    assert any(output.rglob("*.md"))
    config = (output / "understander.yml").read_bytes()
    with pytest.raises(ValueError, match="must be empty"):
        prepare_output(output)
    assert (output / "understander.yml").read_bytes() == config


def test_reject_output_symlink(tmp_path: Path) -> None:
    target = tmp_path / "empty"
    target.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks are unavailable")
    with pytest.raises(ValueError, match="selected parent"):
        prepare_output(link)
    assert not list(target.iterdir())
