# archivectl

Keep one encrypted [BorgBackup](https://www.borgbackup.org/) repository as one logical archive that several hosts
store into.

Each host stores its files into the same repository and keeps only a filtered view of them on its disk. `archivectl`
lists the newest version of every file any host stored, restores it, and deletes the local files the archive holds.
The repository is here or on another host over ssh; its passphrase is kept in [pass](https://www.passwordstore.org/).

## Install

```sh
git clone --recurse-submodules <url> archivectl && cd archivectl
make install                            # into ~/.local
make install PREFIX=/usr DESTDIR=pkg    # into a package
```

`make install` puts the command in `PREFIX/bin`, its modules, `libexec/logical.sh` and `lib/common.sh` in
`PREFIX/lib/archivectl`, the bash, fish and zsh completions under `PREFIX/share`, and the man pages `archivectl(1)`
and `archivectl(5)`.

It needs bash, Python 3.11 or later and borg, and pass unless `init --no-pass`. Run from the checkout, `archivectl` uses
`libexec/archivectl/` and `lib/` next to it. `lib` is the backuplib submodule.

## Usage

```sh
archivectl init                                       # make the current directory a source, with a new repository
archivectl init --repo ssh://server1/srv/borg/papers  # the repository on another host
archivectl include notes papers                       # the paths store archives
archivectl exclude papers/tmp                         # and one it leaves out
archivectl store -m "end of term"                     # a new archive of this host
archivectl list --within 30d                          # each file any host changed in the last 30 days
archivectl restore --host laptop --max 1G             # the newest 1G of what host laptop stored
archivectl release -n                                 # what this host's FILTER rules leave out, to delete here
archivectl status                                     # the source, its repository, how many, how big

# a repository reached with its own ssh key; init keeps BORG_RSH in .archivectl
BORG_RSH='ssh -i ~/.ssh/backup_ed25519' archivectl init --repo ssh://backup@server1/./repo
```

Every command that writes takes `-n` and then only reports what it would do. `list` prints one tab-separated record
per line, the path or id first, and `restore`, `release` and `delete` read them back from stdin:

```sh
archivectl list --within 30d | archivectl restore -n          # what would come back
archivectl list --older 180d | archivectl release -n          # the files unchanged for 180 days, to delete here
archivectl list archives --older 90 | archivectl delete -n    # the archives older than 90 days
```

## Commands

| Command | What it does |
| --- | --- |
| `init [-n] [--repo URL] [--no-pass] [--store-passphrase] [PATH]` | Make PATH, or the current directory, a source with an encrypted Borg repository, its passphrase kept in pass |
| `include [-n] PATH...`, `exclude [-n] PATH...` | Add paths to the `INCLUDE` or `EXCLUDE` array of the manifest, `.archivectl`, and drop them from the other |
| `store [-n] [--stats] [-m TEXT] [--human-readable]` | Store what the manifest includes, less what it excludes, as a new archive of this host, and print its record |
| `list [FILTER...] [--human-readable] [PATH...]` | One record per file of the logical archive: path, host, archive, mtime, size, sha256, and `yes` when the file here has that content, else `no` |
| `list archives [--human-readable] [--older N] [--newer N] [--first N] [--last N] [--except-last N]` | One record per archive, oldest first: number, date, size, files, the size deleting it frees, comment |
| `list archives --cached` | The number and date of each archive, from the cache, running no borg |
| `list entries [--human-readable] [ID...]` | The index: path, archive, host, mtime, size, sha256; in a tierctl source, of the objects of the ids only |
| `list config` | The config, data, state and cache directories and `HUMAN_READABLE`, each with where it came from |
| `restore [-n] [--to DIR] [FILTER...] [PATH...]` | Extract the newest version of each file selected, whichever host stored it, into the source or DIR; in a tierctl source, a PATH that is an id puts back its objects |
| `release [-n] [FILTER...] [PATH...]` | Delete the local files the archive holds: those given or piped in, or those this host's view leaves out |
| `index [-n]` | Build the index again from the repository |
| `status [--human-readable]` | One record of the source here: source, repository, number of archives, number and date of the newest, bytes it takes |
| `delete [-n] [ID...]` | Delete the archives named, or else those whose ids begin the lines on stdin |
| `prune [-n] [--keep-within I]` | Delete the archives older than I, a borg interval such as `30d`, else `KEEP_WITHIN`, else `10y` |
| `check [-n] [--max-duration SECONDS]` | Check the repository with `borg check`; the status is borg's. With `--max-duration`, a partial check of the repository alone, for at most that many seconds, which the next run goes on from |
| `export-key [--paper]` | Print the key of the repository, for a copy kept away from it; `--paper` for typing it back by hand |
| `change-passphrase [-n]` | Give the repository a new passphrase, typed twice or `BORG_NEW_PASSPHRASE`, also in the pass entry |

`archivectl -h` fits one screen, `archivectl COMMAND -h` covers one command, and `man archivectl` and
`man 5 archivectl` have the details. `delete` and `prune` leave the space to `borg compact`.

Without a command, `archivectl` prints the status of the source here, then the help. `-C DIR` runs in DIR, and
`initialise` is an alias of `init`; `create` stays a hidden alias of `store` while schlenk runs it.

`-V` prints the version: the newest `v` tag, the commit, `-dirty` for a changed tree, and the commit's date, which
`make install` writes into the installed copy.

## The logical archive

`store` runs borg inside the source, so that every host stores the same relative paths whatever its home directory,
and puts `host=<host>` in the archive's comment, before the `-m` text. Archives are named `N_YYYY-MM-DD_HHMMSS`.

The index holds every regular file of every archive: path, archive, host, mtime, size and SHA-256, from
`borg list --json-lines`. It is cached per archive, and built again when an archive is missing from it or by `index`.

The logical archive is the newest entry of each path for each host. `list` prints it, `restore` extracts from it,
and `release` deletes the local files it holds, each only when its SHA-256 equals an index entry.

A path two hosts stored with different content is restored twice, the newest at its name and the other at
`<name>.<host>`. `restore` keeps a file here whose content the index does not hold, and does not write over it.

A file released here stays in the logical archive only while an archive holding it is kept: deleting or pruning
archives can drop it.

## tierctl sources

`tierctl backup` stores each tier through its own source, a directory named `tierctl-<tier>`, and records each
object it stored in its backup manifest, `$XDG_DATA_HOME/tierctl/backup/*.manifest` (`TIERCTL_DATA_DIR` names
the folder of `backup/` when set): id, address `<tier>/<path>`, sha256, archive number, time. In a tierctl source,
`list entries ID...` prints the files of each object of the ids, and `restore` takes an id given or piped in where
it takes a path, and puts back each object of it, both as the archive the manifest names holds it:

```sh
archivectl -C ~/.config/archivectl/sources/tierctl-results list entries 0_abstract/claim-001
tierctl list items | archivectl -C ~/.config/archivectl/sources/tierctl-results restore -n
```

## Filters

`list`, `restore` and `release` take filters and paths. For `list` and `restore`, with none, this host's `FILTER`
lines select, or else every file.

| Filter | `list` and `restore` | `release` |
| --- | --- | --- |
| `--host H` | Only the files host H stored | Keeps the files host H stored, releases the rest |
| `--within Nd` | Only the files changed in the last N days | Keeps those |
| `--older Nd` | Only the files unchanged in the last N days | Keeps those |
| `--max SIZE` | Only the newest files, by mtime, up to SIZE, as `1G` | Keeps those |

`release` deletes the files at or below the paths given or piped in; else, with filters, what they leave out, or else
what this host's `FILTER` rules leave out. With neither paths nor filters nor `FILTER` rules it does nothing.

## Configuration

`init` writes `.archivectl` into the source, a TOML file that every other command reads from the nearest directory
at or above the current one. Nothing in it is run or expanded.

```toml
SOURCE_DIR = "./"
BORG_REPO = "/srv/backup/borg/srv__data__papers"
BORG_PASSCOMMAND = "pass show 'archivectl/srv__data__papers'"
INCLUDE = ["notes", "papers"]
EXCLUDE = ["papers/tmp"]
FILTER = ["laptop path=papers within=30d max=1G", "server1"]
```

| Key | Effect |
| --- | --- |
| `SOURCE_DIR` | What `store` archives, `restore` extracts into and `release` deletes from, absolute or relative to the file; `init` sets `./` |
| `BORG_REPO` | The repository, a path or an `ssh://` or `user@host:path` URL: `$BORG_BACKUP_ROOT/<name>`, or what `--repo` gave |
| `BORG_PASSCOMMAND` | The command that prints the passphrase, `pass show archivectl/<name>` as `init` writes it |
| `BORG_RSH` | What borg runs instead of ssh; `init` keeps the one set in its environment for a repository on another host |
| `INCLUDE = ["PATH", ...]` | The paths `store` archives, as `include` adds them; with none, the whole source |
| `EXCLUDE = ["PATH", ...]` | The paths `store` leaves out, as `exclude` adds them |
| `FILTER = ["HOST path=P within=Nd max=SIZE", ...]` | The view HOST keeps; every part after the host is optional, and `path=` may come any number of times |
| `KEEP_WITHIN` | The borg interval `prune` keeps, as `10y`, `6m` or `30d`; default `10y` |
| `STORE_WITHIN` | A number of days: `store` then stores only the files changed within them, as `find -mtime` finds them, and does not read `.archivectlignore` |

A path outside the source is written absolute. `store` archives such an `INCLUDE` beside the source, by its absolute
path less the leading `/`, whole but for the `EXCLUDE` paths, since the ignore file is the source's.

A line that sets any other variable, or a `FILTER` word other than these, ends the run with status 3 and names the
nearest key or word. The file is TOML, read by Python 3.11 or later; nothing in it is run or expanded.

The keys of the config file and the directories archivectl keeps, with the default and effect of each, are listed
in the pages Configuration and Environment of the archivectl documentation; `archivectl list config` prints the
keys in force. `<name>` is the source's path with its first `/` left out and the others written `__`.
`ARCHIVECTL_HOST` names this host in archives and filters; by default it is the short host name.

| File | Holds |
| --- | --- |
| `<state directory>/<name>.log` | What every writing command did, readable by you only |
| `$XDG_STATE_HOME/archivectl/<repo>.sequence` | The last archive number, `<repo>` being the repository written as `<name>` is |
| `<state directory>/<repo>.lock` | The lock of the repository, which every command that reads or writes it holds |
| `$XDG_STATE_HOME/archivectl/<repo>.index/<archive>.tsv` | The index entries of an archive; removing them is always safe |
| `<cache directory>/<repo>.tsv` | The number and date of each archive, which `list archives --cached` prints and the completions offer |
| `$XDG_DATA_HOME/tierctl/backup/*.manifest` | What `tierctl backup` stored, which a tierctl source reads ids from |
| `$PASSWORD_STORE_DIR/archivectl/<name>.gpg` | The passphrase, `~/.password-store` being the default store |

Without `BORG_PASSPHRASE` or `BORG_PASSCOMMAND`, here or in `.archivectl`, a command asks for the passphrase once.

## Ignore file

`.archivectlignore` beside `.archivectl` lists what `store` leaves out, one pattern a line, read as `.gitignore` is
read. A line starting with a borg pattern style, `sh:`, `fm:`, `re:`, `pp:` or `pf:`, goes to borg as it is.

```sh
# .archivectlignore
.cache
node_modules
*.log
/build/
```

Without the file, `.cache`, `tmp` and `__pycache__` are left out. `store` and `restore` leave both files out.

## Runs at once

Runs may overlap, and give what the same runs give one after another. A command that reads or writes the
repository holds its lock alone, as borg keeps its own lock only while one of its commands runs and gives up on
it after a second; a run that has to wait for another says `archivectl: waiting for LOCATION` on stderr. A dry
run takes the lock only when another run has made its file. The lock is this host's, so that runs on two hosts
that share a repository still meet borg's own.

`include`, `exclude` and `init` rewrite `.archivectl` under a lock in the state directory named by its path: none
loses a line another wrote, and of two inits of one source the second finds the first's file.

`restore` writes its target alone, under a lock in the state directory named by the target's path, which
`store` takes shared for the source it reads and `release` alone for the files it deletes; `list` and the dry
runs read under it once a run has made it. Each restored file moves in whole from the scratch directory
`.archivectl-restore.*` in the target, which `store` and `release` leave out.

`restore`, `release` and `delete` read what is piped in before they take a lock, which the `list` that writes it
holds until it ends: `archivectl list | archivectl release` ends however much `list` writes.

## Exit status

`0` on success, also when there was nothing to do. `1` on an error: no backup source here, a passphrase needed with
no terminal to ask on, or a wrong one. A path or id given that names nothing is said with the nearest one, the
others still act, and the status is `1`.

`2` on a usage error, such as a misspelt command, option or kind of `list`, a missing value or id, or ids given and
piped in together; the message names the nearest spelling. `3` when `.archivectl` lacks a variable the command
needs, or sets one or has a `FILTER` word that `archivectl(5)` does not name.

Any other status is borg's. In `store`, borg's warnings, 1 and 100 to 127, keep the archive without the files borg
could not read, which it names, and the status is `0`.

## Development

```sh
make test                             # python3 -m pytest tests, with Hypothesis
make docs                             # fill the generated parts of docs/archivectl.rst, then build man/ and site/ from the rst
python3 scripts/gen-docs.py --check   # print where the docs and the code disagree, and write nothing
```

Every test runs with its own `HOME`, state, backup root, Borg base directory and source tree under `$TMPDIR`, a stub
`pass` and, for remote repositories, a fake ssh.

The tests check that `restore`, `release` and `delete` read back what `list` prints, that `-n` writes nothing, that
`release` never deletes a file whose SHA-256 differs or is not in the index, the filters, the two-host name
collision, that a rebuilt index equals the cached one, that `list entries` and `restore` of a tierctl id act on the
archive its manifest names, and that the help matches the code.

`docs/archivectl.rst` is the one source of the man page and the site. `gen-docs.py` writes the synopsis, the commands
and the common options in it from the source, between the `.. @generated` and `.. @end` lines; the rest is by hand.
`make docs` then builds `man/archivectl.1` and `site/archivectl/index.html` from it with pandoc, and
`man/archivectl.5` and `site/archivectl/archivectl.5.html` from the hand-written `docs/archivectl.5.rst`.
`gen-docs.py` also writes the bash, fish and zsh completions from the help and the `OPERANDS` table of the dispatcher,
which names the values of each operand: directories, files, or the records of an archivectl command.

## License

MIT.
