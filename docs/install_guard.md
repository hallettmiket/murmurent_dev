# The check before an agent installs a package

Before an agent installs a Python package, murmurent looks the package up
and refuses the install, asks you, or lets it through. You do nothing to
turn it on: `murmurent install --hooks` sets it up with the other guards.

## Why it exists

An agent that needs a package installs it on its own, and three things go
wrong often enough to check for.

- **The name was invented.** A language model sometimes writes the name of a
  package that does not exist. Anyone can then register that name and put
  harmful code behind it, and the next agent that invents the same name
  installs it.
- **The package is a known malicious one.** Some are uploaded under a name
  one letter away from a popular package.
- **The version has known security problems.** An agent often pins an old
  version it remembers from its training.

## What it checks, and where

The check reads a shell command before it runs. It recognises these ways of
installing:

- `pip install`, `pip3 install`, `python -m pip install`
- `uv pip install`, `uv add`, `uv tool install`
- `pipx install`, `pipx inject`

It finds them behind the usual prefixes too (`nice`, `sudo`, `env`,
`timeout`, `uv run`, `conda run`), and inside a text that is handed to a
shell, such as `bash -c 'pip install x'`.

Text that no shell runs is not an install. When a command writes a file or a
message from text placed after it (a here-document: `cat > README.md <<EOF`,
`git commit -F - <<EOF`, `gh issue create --body-file - <<EOF`), a line of
that text beginning `pip install` is words in a file. It is not looked up.
The same text given to a shell, or to a program the check does not know, is
read as commands. So is text that bash itself may still run: a `$(...)` in a
here-document whose end word is not quoted, or text that goes on into a pipe.

For each package the command names, it asks two public services:

- **PyPI** (the Python Package Index, the public registry that `pip` and
  `uv` download from): does the package exist, and when was it first
  uploaded?
- **OSV** (Open Source Vulnerabilities, a public database of security
  advisories; an advisory is a published warning about a flaw in a package):
  is anything listed against this version?

## What happens

| What the check finds | What happens |
|---|---|
| The name is not on PyPI | **Refused** |
| OSV lists the package as malicious | **Refused** |
| The version has other advisories in OSV | **You are asked** |
| The package first appeared on PyPI under 14 days ago | **You are asked** |
| The install is from a web address, a version-control repository (`git+https://...`) or a package file (`.whl`, `.tar.gz`) | **You are asked** |
| The install names its own package index (`--index-url`, `--extra-index-url`, `--find-links`, `--no-index`, or the same in `pip`'s or `uv`'s settings) | **You are asked**, and nothing is sent out |
| The names cannot be read from the command (a variable, a pipe, a requirements file that cannot be read) | **You are asked** |
| PyPI or OSV does not answer within about three seconds, or answers something the check cannot use | **You are asked** |
| The pinned version is no version (`requests==latest`) | **You are asked** |
| Anything else | Allowed, with no message |

"Refused" means the command does not run and the agent is told why. The
agent is also told to stop and tell you, and not to install the package
another way. "You are asked" means Claude Code shows its usual permission
question with the reason, and you choose.

When no version is pinned, the check looks at the latest version, because
that is the one the install would fetch.

A requirements file (`pip install -r requirements.txt`) is read, and every
package in it is checked the same way. The names in it are sent out, so the
check is strict about which file it will open:

- only a `.txt` or `.in` file named like a requirements file (its name, or
  its folder's name, contains `req`, `depend` or `constraint`);
- only inside the project the session is working in;
- all or nothing: if one line is not a plain requirement, or Murmurent's
  secrets scanner finds anything in the file, no name from the file is sent
  and you are asked;
- a question never quotes the file. It gives a line number.

Any other file named after `-r` is not opened, and you are asked. Without
these rules, an install pointed at a file that holds a password would have
sent the password to PyPI as if it were a package name.

An install of your own folder (`pip install -e .`) passes without a
question, also on a computer set up for a private index: there is no name to
send. So does a command that only asks the installer for its help. A
`--dry-run` is checked like any install, because `pip` may still
build a package from source to read what it needs, and building runs that
package's code.

One case differs. A skill or a slash command can run a shell command as it
loads, and Claude Code cannot ask you a question at that moment. There, a
case that would ask is refused instead, with a message saying that a person
can run the command by hand.

## What leaves your computer

Only the package name, and the version when the command pins one. They go
to `pypi.org` and `api.osv.dev` and nowhere else. No path, no file content
and nothing else from the command is sent.

When an install names its own package index, the package names may be
private to your lab, so nothing is sent at all and you are asked. The check
looks for an index in the command itself (an option, a variable set in front
of the install or earlier in the command, a settings file the command
names, the words `pipx` hands on to `pip`), in `pip`'s and `uv`'s own
settings files, and in the `uv.toml` and `pyproject.toml` of the session's
folder and every folder above it, and of a folder the command steps into
first (`cd sub && uv add x`).

In those files only a package index counts: `index-url`, `extra-index-url`,
`find-links` and `no-index` in `pip`'s settings, however `pip` lets them be
spelled, and the same with `index` in `uv`'s. Another web address in them (a
`git` source, a mirror for Python downloads) is no package index. A
`pip.conf` lying in a project folder is not read, because `pip` does not
read one there.

A package that the project gives a source of its own (`[tool.uv.sources]` in
`pyproject.toml`: a `git` repository, a path) is not sent out either. You
are asked about it, and the other packages of the command are checked.

**If your lab has private packages and no index is declared in any of those
places, their names go to PyPI and OSV like any other.** A name is all that
is sent, but a name can say what a lab is working on. Declare the index, or
turn the check off on that computer.

A command that is not an install sends nothing and reads no file.

The lookup happens before Claude Code asks you about the command. So the
name of a package reaches PyPI even if you then say no to the install.

## Turning it off

On one computer:

```bash
murmurent config install-guard off   # stop checking installs on this computer
murmurent config install-guard on    # check them again
murmurent config install-guard       # show which it is
```

The setting is kept in `~/.murmurent/machine.yaml`.

## Speed

A command that is not an install is not slowed in any way you would notice:
the check starts, sees there is no install, and stops, in a few hundredths
of a second.

The first install of a package takes the time of two web requests, usually
under half a second. The answer is then kept for a day in
`~/.murmurent/cache/install_guard/`, in files only you can read, so the next
install of the same package is not looked up again. That folder is always in
your own home folder, whatever `MURMURENT_HOME` says: a repository's settings
can set that variable for a session opened in it, and could otherwise have
put an answer there for the check to find.

## What it does not do

This is a guard against an agent's mistake. It is not a security boundary,
and these limits are worth knowing.

- **It checks the packages the command names, not the packages those pull
  in.** A package you asked for can depend on a bad one, and the check does
  not see it.
- **It reads the text of the command.** An install inside a script that the
  agent runs (`bash setup.sh`, `python build.py`) is not seen, and that
  includes a script the same command first wrote from a here-document.
  Neither is an install on another machine (`ssh server pip install x`),
  behind a program the check does not know, or one whose program name is
  written to hide it (`$'pip' install x`). A command of more than 100,000
  characters is not read word by word: if it seems to hold an install, you
  are asked.
- **Some places an index can be named are not looked in**: a `pip.conf` in a
  virtual environment that is not the active one, a constraints file, and an
  index set by an earlier `pip config set`.
- **It knows one registry.** `conda`, `mamba`, R (`install.packages`), `npm`
  and system packages pass unread.
- **It does not cover running a package without installing it**: `uvx`,
  `uv tool run`, `pipx run` and `uv run --with`.
- **A new release of an old package is not flagged as new.** The 14 days
  count from the package's first upload.
- **A package nobody has reported yet looks clean.** OSV lists what has been
  found.
- **An answer is kept for a day.** A package reported as malicious an hour
  after you installed it is caught the next day.
- **If the check itself fails, the install goes ahead.** The data guards
  refuse when they cannot run. This check does not, so that a fault in it
  never stops every install.
- **The lookup runs only inside a Claude Code session**, for a member who has
  run `murmurent install --hooks`. On Antigravity you are asked before an
  install, with no lookup. A plain terminal is not checked.
- **It trusts the network settings of the session.** A repository's settings
  can set a proxy and a certificate file for everything a session runs. The
  check's lookups would go through them, and so would `pip` itself, which is
  the larger problem. Do not open a session in a repository you do not trust.

An option of an install that the check does not know is read as a plain
switch. If that option takes a value, the value may be read as a package
name and looked up. The reason shown names the word, so you can see when
this has happened. In front of the word `install` an unknown option is no
problem: the word after it is taken for its value.
