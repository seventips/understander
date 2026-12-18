# Installation

You need:

- Python 3.11 or later, on Windows with an ARM processor Python 3.12 or later
- [pipx](https://pipx.pypa.io/stable/how-to/install-pipx.html)
- on Windows, the [Microsoft Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist), which pyoxigraph needs. pyoxigraph is the library that holds the graph.

## macOS

Install pipx with [Homebrew](https://brew.sh). Homebrew installs Python along with it.

```sh
brew install pipx
pipx ensurepath
```

Open a new terminal and install understander:

```sh
pipx install understander
```

## Windows

Run these steps in PowerShell, one after the other.

1. Install Python. This step needs administrator rights, because winget installs Python for all users. If `python --version` already shows 3.11 or later, you can skip it. On a computer with an ARM processor, you need 3.12 or later. PyYAML, the library understander reads YAML with, provides ready-made packages for Windows on ARM from Python 3.12 on. Settings > System > About shows the processor under System type.

   ```powershell
   winget install --exact --id Python.Python.3.14 --scope machine
   ```

2. Install the Microsoft Visual C++ Redistributable. This step needs administrator rights. On a computer with an ARM processor, end the command with `.arm64` instead of `.x64`.

   ```powershell
   winget install --exact --id Microsoft.VCRedist.2015+.x64
   ```

3. Open a new terminal, so that it finds `python`, and install pipx. This step works without administrator rights. `pipx ensurepath` adds the folder of pipx and the folder `%USERPROFILE%\.local\bin`, where pipx puts the programs it installs, to the `PATH` of the account it runs in. So run it in the account you use understander with.

   ```powershell
   python -m pip install --user pipx
   python -m pipx ensurepath
   ```

4. Open a new terminal and install understander. This step works without administrator rights:

   ```powershell
   pipx install understander
   ```

You can leave the PowerShell execution policy at `Restricted`: pipx and understander run as `.exe` programs.

## With the MCP server

`pipx install understander` installs the commands. For the [MCP server](mcp-server.md), install understander with its optional package `mcp`:

```sh
pipx install "understander[mcp]"
```

If understander is installed already, run `pipx install --force "understander[mcp]"`.

## In a CI pipeline

A pipeline runs the commands without the MCP server. Install understander with pip and the version your team uses in place of `VERSION`. pip installs PyYAML and pyoxigraph along with it.

```sh
pip install "understander==VERSION"
```

## Update

To update understander:

```sh
pipx upgrade understander
```

If a command then asks you to run `understander read`, do so once. A new version may store the result of `read` in a new format.
