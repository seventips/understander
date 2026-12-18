"""Mutation tests for the functions under src/ that changed since a git reference.

    uv run --group mutation tools/mutate_changed.py [REF]

REF is a commit, branch or tag and defaults to the nearest tag v* in the history of HEAD, the
version last uploaded to PyPI. A function counts as changed if its code in the working tree
differs from REF, compared like mutmut compares functions between two runs. The script runs
mutmut for the mutants of these functions and writes those of them that no test detects to
mutants/results.txt.
"""

import fnmatch
import shutil
import subprocess
import sys
from pathlib import Path

from mutmut.mutation.file_mutation import compute_function_hashes

SOURCE = Path("src")
RESULTS = Path("mutants/results.txt")
MUTMUT = [sys.executable, "-m", "mutmut"]
# mutmut ends with this assertion if no pattern matches a mutant, for example when each changed
# function has a decorator that mutmut skips (mutmut/__main__.py, _run).
NOTHING_MATCHES = "Filtered for specific mutants, but nothing matches"


def git(*args: str) -> subprocess.CompletedProcess[str]:
    """Run git in the current folder. The caller checks the exit code."""
    program = shutil.which("git")
    if program is None:
        sys.exit("git is not installed.")
    return subprocess.run(  # noqa: S603 - git with a reference from the caller
        [program, *args], capture_output=True, text=True, encoding="utf-8", check=False
    )


def reference(argv: list[str]) -> str:
    """The reference from the command line, otherwise the nearest tag v* in the history of HEAD."""
    if argv:
        return argv[0]
    result = git("describe", "--tags", "--abbrev=0", "--match", "v*")
    if result.returncode != 0:
        sys.exit(
            "No tag v* in the history of HEAD. Name a reference with SINCE=, or run make mutate."
        )
    return result.stdout.strip()


def changed_files(ref: str) -> list[Path]:
    """Python files under src/ that differ from ref, and new ones that git does not track yet."""
    diff = git("diff", "--name-only", ref, "--", SOURCE.as_posix())
    if diff.returncode != 0:
        sys.exit(diff.stderr.strip())
    new = git("ls-files", "--others", "--exclude-standard", "--", SOURCE.as_posix())
    names = {*diff.stdout.splitlines(), *new.stdout.splitlines()}
    return sorted(Path(n) for n in names if n.endswith(".py") and Path(n).is_file())


def patterns(ref: str) -> list[str]:
    """A pattern for the mutant names of each changed function, such as pkg.mod.x_f__mutmut_*."""
    found = []
    for path in changed_files(ref):
        parts = path.relative_to(SOURCE).with_suffix("").parts
        # mutmut leaves __init__ out of the names of mutants in a package's __init__.py
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        old = git("show", f"{ref}:{path.as_posix()}")
        before = compute_function_hashes(old.stdout) if old.returncode == 0 else {}
        after = compute_function_hashes(path.read_text(encoding="utf-8"))
        found += [
            f"{module}.{name}__mutmut_*"
            for name, digest in sorted(after.items())
            if before.get(name) != digest
        ]
    return found


def main() -> int:
    ref = reference(sys.argv[1:])
    names = patterns(ref)
    if not names:
        print(f"No function under src/ changed since {ref}.")  # noqa: T201 - the result
        return 0
    # flush before mutmut writes to the same output
    print(f"{len(names)} functions under src/ changed since {ref}.", flush=True)  # noqa: T201
    # mutmut shows its progress on stdout, so only stderr is captured
    run = subprocess.run(  # noqa: S603 - mutmut of this environment
        [*MUTMUT, "run", *names], stderr=subprocess.PIPE, text=True, encoding="utf-8", check=False
    )
    if run.returncode != 0 and NOTHING_MATCHES in run.stderr:
        RESULTS.write_text("", encoding="utf-8")
        print(f"The functions changed since {ref} have no mutants.")  # noqa: T201 - the result
        return 0
    sys.stderr.write(run.stderr)
    if run.returncode != 0:
        return run.returncode
    listed = subprocess.run(  # noqa: S603 - mutmut of this environment
        [*MUTMUT, "results"], capture_output=True, text=True, encoding="utf-8", check=True
    )
    lines = [
        line
        for line in listed.stdout.splitlines()
        if any(fnmatch.fnmatchcase(line.strip().partition(":")[0], n) for n in names)
    ]
    text = "".join(f"{line}\n" for line in lines)
    RESULTS.write_text(text, encoding="utf-8")
    print(text, end="")  # noqa: T201 - the list for the review
    return 0


if __name__ == "__main__":
    sys.exit(main())
