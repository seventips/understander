"""Test data for measurements: copies of the demo project, each in its own namespace.

    uv run bench/generate.py [--documents 8000] [--output FOLDER]

Writes understander.yml and copies of the documents until there are at least as many documents as
asked for, and prints the folder. Without --output the data goes to a new temporary folder. Each
copy gets the entry of the demo namespace under namespaces in understander.yml.
"""

import argparse
import math
import shutil
import tempfile
from pathlib import Path

import yaml

DEMO = Path(__file__).resolve().parents[1] / "testsuite/examples/requirements/documentation"
# Namespace of the IDs and folders in the demo project, such as A11Y/FR-01 in
# discovery/features/A11Y/
NAMESPACE = "A11Y"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--documents", type=int, default=8000, help="documents at least")
    parser.add_argument("--output", type=Path, help="empty or new folder")
    args = parser.parse_args()
    output = args.output or Path(tempfile.mkdtemp(prefix="understander-bench-"))
    output.mkdir(parents=True, exist_ok=True)
    generate(output, args.documents)
    print(output)  # noqa: T201 - the folder for the next command


def generate(output: Path, documents: int) -> None:
    files = sorted(p for p in DEMO.rglob("*.md") if ".understander" not in p.parts)
    # Files outside a namespace folder, such as a concept, get the namespace in their name
    shared = [p.stem for p in files if NAMESPACE not in p.relative_to(DEMO).parts]
    namespaces = [f"N{n:04d}" for n in range(1, math.ceil(documents / len(files)) + 1)]
    write_config(output / "understander.yml", namespaces)
    for namespace in namespaces:
        for path in files:
            parts = path.relative_to(DEMO).parts
            if NAMESPACE in parts:
                target = Path(*(namespace if p == NAMESPACE else p for p in parts))
            else:
                target = Path(*parts[:-1], f"{path.stem}-{namespace}{path.suffix}")
            text = path.read_text(encoding="utf-8").replace(f"{NAMESPACE}/", f"{namespace}/")
            for stem in shared:
                text = text.replace(f"[[{stem}", f"[[{stem}-{namespace}")
            (output / target).parent.mkdir(parents=True, exist_ok=True)
            (output / target).write_text(text, encoding="utf-8", newline="\n")


def write_config(path: Path, namespaces: list[str]) -> None:
    """understander.yml of the demo project, with the namespaces of the copies."""
    text = (DEMO / "understander.yml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if NAMESPACE not in (data.get("namespaces") or {}):
        shutil.copy(DEMO / "understander.yml", path)
        return
    entry = data["namespaces"].pop(NAMESPACE)
    data["namespaces"] |= {namespace: dict(entry or {}) for namespace in namespaces}
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


if __name__ == "__main__":
    main()
