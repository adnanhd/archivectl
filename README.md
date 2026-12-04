# archivectl

One encrypted [BorgBackup](https://www.borgbackup.org/) repository as one logical archive that several hosts store into, each keeping a filtered view of it on its disk, the repository here or on another host over ssh, the passphrase kept in [pass](https://www.passwordstore.org/). The shared shell code is the `lib` submodule, [backuplib](https://github.com/adnanhd/backuplib).

## Install

```bash
git clone --recurse-submodules git@github.com:adnanhd/archivectl.git
cd archivectl
make install        # into ~/.local; PREFIX=/usr DESTDIR=pkg for a package
make test           # pytest and Hypothesis, in scratch directories
```

`make install` puts the command in `PREFIX/bin`, its modules, `libexec/logical.sh` and `lib/common.sh` in `PREFIX/lib/archivectl`, the bash, fish and zsh completions under `PREFIX/share` and the manual pages `archivectl(1)` and `archivectl(5)`. Run from the checkout, `archivectl` uses `libexec/archivectl/` and `lib/` next to it.

## Commands

```
archivectl [-C <dir>] <command> [<options>]

init [-n] [--repo <url>] [--no-pass] [--store-passphrase] [<path>]
include [-n] <path>...
exclude [-n] <path>...
store [-n] [--stats]
list [--host <h>] [--within <days>d] [--max <size>] [<path>...]
list archives [--human-readable] [--older N] [--newer N] [--first N] [--last N]
list archives --cached
list entries
restore [-n] [--to <dir>] [--host <h>] [--within <days>d] [--max <size>] [<path>...]
release [-n] [--host <h>] [--within <days>d] [--max <size>] [<path>...]
index [-n]
status
delete [-n] [<id>...]
prune [-n] [--keep-within <i>]
check
export-key [--paper]
change-passphrase [-n]
```

`store` runs borg inside the source, so every host stores the same relative paths, and puts `host=<host>` in the archive's comment (`ARCHIVECTL_HOST`, else the short host name). The index (path, archive, host, mtime, size, sha256 of every file of every archive) comes from `borg list --json-lines`, is cached per archive in `~/.local/state/archivectl/<repository>.index/` and is built again by `index`. `list` prints the newest entry of each path for each host with a last field yes or no for whether the file here has that content; `restore` extracts those, a path two hosts stored with different content written as `<name>` and `<name>.<host>`; `release` deletes a local file only when its sha256 equals an index entry. Both read the paths `list` prints on stdin. `list archives` and `delete` work on archives, named `N_YYYY-MM-DD_HHMMSS`; `list archives --cached` prints the number and date of each from a cache in `~/.cache/archivectl/` that every command listing the archives keeps, running no borg, and the completions offer those numbers to `delete`. `prune` deletes the archives older than `--keep-within <i>`, else `KEEP_WITHIN`, else `10y`, with `borg prune --keep-within`; `borg compact` frees the space. `initialise` is an alias of `init`; `create` stays as a hidden alias of `store` while schlenk runs it. `-n` reports and writes nothing. `-V` prints the version: the newest `v` tag, the commit, `-dirty` for a changed tree, and the commit's date, which `make install` writes into the installed copy. A misspelt command, option or kind of `list` ends the run with status 2 and names the nearest spelling. A path or id given that names nothing is said with the nearest one, the others still act, and the status is 1.

## Configuration

`init` writes `.archivectl` into the source, a bash file the other commands source from the nearest directory at or above the current one: `SOURCE_DIR`, `BORG_REPO` (`$BORG_BACKUP_ROOT/<path as a name>`, or the `--repo` location), `BORG_PASSCOMMAND` (`pass show archivectl/<name>`), for a repository on another host the `BORG_RSH` set at init, and the manifest: `INCLUDE+=(<path>)` and `EXCLUDE+=(<path>)` lines that `include` and `exclude` write (a path outside the source written absolute; `store` archives an absolute `INCLUDE` beside the source, by its absolute path less the leading `/`, whole but for the `EXCLUDE` paths, since the ignore file is the source's), and `FILTER+=('<host> path=<path> within=30d max=1G')` lines, the view each host keeps; and, if set, `KEEP_WITHIN` (the borg interval `prune` keeps, default `10y`) and `STORE_WITHIN` (a number of days: `store` then stores only the files changed within them, as `find -mtime` finds them, and does not read `.archivectlignore`). A line that sets any other variable, or a `FILTER` word other than these, ends the command with status 3 and names the nearest key or word. `BORG_BACKUP_ROOT` defaults to `/data/backup/borg` when `/data` is a mount point, else `~/.borg_backups`.

`.archivectlignore` beside it lists what `store` leaves out, one gitignore-style pattern a line; without it `.cache`, `tmp` and `__pycache__` are left out. Logs go to `~/.local/state/archivectl/`.

## Examples

```bash
archivectl init && archivectl include notes && archivectl store
archivectl list --within 30d | archivectl restore -n  # what would come back
archivectl release -n                                 # what this host's FILTER lines leave out
archivectl list archives --older 90 | archivectl delete -n
BORG_RSH='ssh -i ~/.ssh/borgbase_ed25519' archivectl init --repo ssh://xxxx@xxxx.repo.borgbase.com/./repo
```

`archivectl --help` fits one screen, `archivectl <command> --help` covers one command, and `man archivectl` and `man 5 archivectl` cover the rest. `scripts/gen-docs.py` writes `man/archivectl.1` from the source and `man/archivectl.1.in`, and the bash, fish and zsh completions from the help and the `OPERANDS` table of the dispatcher, which names the values of each operand: directories, files, or the records of an archivectl command; `man/archivectl.5` is written by hand.

## Tests

`make test` runs `python3 -m pytest tests`: every run gets its own `HOME`, state, backup root, Borg base directory and source tree under `$TMPDIR`, with a stub `pass` and, for remote repositories, a fake ssh. The tests check that `restore`, `release` and `delete` read back what `list` prints, that `-n` writes nothing, that `release` never deletes a file whose sha256 differs or is not in the index, the filters, the two-host name collision, that a rebuilt index equals the cached one, and that the help matches the code.

## On this machine

The checkout is `~/src/misc/backup/archivectl`, installed with `make install` into `~/.local`. No systemd unit or timer runs it. `/data`, `~/.claude`, `~/Documents`, `~/.local/share/.tokens`, `~/org`, `~/.password-store`, `~/src` and `~/Zotero` are sources, each with its repository on cengaver at `ssh://cengaver-borg/mnt/data/adnan/backup/borg/<name>` (`cengaver-borg` is a host in `~/.ssh/config`).

## License

MIT.
