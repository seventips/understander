# Security policy

## Supported versions

Security fixes go into the latest version of understander on PyPI. Where possible, confirm the issue with that version. Backports to older releases are not guaranteed.

## Report a vulnerability

Use [GitHub private vulnerability reporting](https://github.com/seventips/understander/security/advisories/new) to contact the maintainers. Only you and the maintainers see the report until a fix is published. Please name the version of understander, the operating system, the steps that show the problem and what an attacker gains with it. Include a minimal example with credentials and confidential project data removed. Keep vulnerability details private while the maintainers investigate and coordinate a fix.

## What understander protects

understander reads the documents of a project, and a cloned repository can come from someone else. understander keeps to these limits:

- It reads only files whose resolved path lies in the project folder. A symbolic link or, on Windows, a junction that leads outside is skipped or ends the command with exit code 2.
- It writes only in the project folder, except for a file you name with `visualize --output`. `join` writes `understander.yml`, `create-folders` the folders of the document types, `teach-agents` the folder `.agents/skills/understander/`, `AGENTS.md` and with `--claude-code` also `CLAUDE.md` and `.claude/skills/understander`, and `read` the folder `.understander/local/`.
- `ask` and the commands of your team run only on the graph of the project. A query with `SERVICE`, which would fetch data from another server, ends with exit code 2.
- `understander-mcp` talks to the agent over standard input and output. It runs each tool except `read` and `explain` in a child process with a time limit and a limit of 4 MiB for the result.

A way around one of these limits is a vulnerability.

## Known vulnerabilities in dependencies

On a Mac with an Intel processor, the optional package `mcp` installs cryptography 48, because cryptography 49 and later has no package for this platform. Version 48.0.1 has three known vulnerabilities:

- [GHSA-g6cj-pr64-35w5](https://github.com/advisories/GHSA-g6cj-pr64-35w5) affects decrypting PKCS#7 EnvelopedData.
- [GHSA-m2h6-j472-rp4c](https://github.com/advisories/GHSA-m2h6-j472-rp4c) affects checking wildcard DNS names against name constraints when verifying X.509 certificates.
- [GHSA-jwv3-5hgf-82ww](https://github.com/advisories/GHSA-jwv3-5hgf-82ww) affects building certificate chains when verifying X.509 certificates.

Neither understander nor its dependencies call these functions. On all other platforms, `mcp` installs cryptography 49 or later.
