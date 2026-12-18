"""archivectl: delete reads back what list prints, -n writes nothing,
delete without input does nothing, stdout carries records only, archives
are numbered once and for good, the passphrase is asked for at most once,
remote repositories work as local ones, and the help and completions say
what the code does."""
from __future__ import annotations

import json
import os
import pty
import re
import shlex
import shutil
import stat
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from conftest import CONFIG, IGNORE, ROOT, TOOL, Sandbox, options_table

# a record of list: number, date, size
RECORD = re.compile(r"([1-9]\d*)\t(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\t(\d+)\t(\d+)\t(\d+)\t(.*)")
OPTIONS = options_table()

# An age is (days, seconds) before now, the seconds keeping every archive
# at least an hour away from a whole number of days.
AGES = st.lists(st.tuples(st.integers(0, 60), st.integers(3600, 82800)), max_size=4, unique=True)
FILTERS = st.fixed_dictionaries({}, optional={
    "--older": st.integers(0, 61), "--newer": st.integers(0, 61),
    "--first": st.integers(0, 5), "--last": st.integers(0, 5)})


def record_names(stdout: str) -> list[str]:
    """The names of the records on STDOUT; any other line fails the test."""
    names = []
    for line in stdout.splitlines():
        match = RECORD.fullmatch(line)
        assert match, f"not a record: {line!r}"
        names.append(match.group(1))
    return names


def expected_selection(ages: list[tuple[int, int]], filters: dict[str, int]) -> list[int]:
    """Indexes of the AGES list selects with FILTERS, oldest first."""
    kept = [i for i in sorted(range(len(ages)), key=lambda i: ages[i], reverse=True)
            if ("--older" not in filters or ages[i][0] >= filters["--older"])
            and ("--newer" not in filters or ages[i][0] < filters["--newer"])]
    if "--first" in filters:
        kept = kept[:filters["--first"]]
    if "--last" in filters:
        kept = kept[max(0, len(kept) - filters["--last"]):] if filters["--last"] else []
    return kept


@settings(max_examples=8)
@given(ages=AGES, filters=FILTERS)
def test_delete_reads_back_what_list_prints(ages: list[tuple[int, int]], filters: dict[str, int]) -> None:
    with Sandbox() as box:
        box.initialise()
        now = datetime.now(timezone.utc).replace(microsecond=0)
        oldest_first = sorted(range(len(ages)), key=lambda i: ages[i], reverse=True)
        numbers = {i: str(rank + 1) for rank, i in enumerate(oldest_first)}
        for i, (days, seconds) in enumerate(ages):
            box.fake_archive(now - timedelta(days=days, seconds=seconds), int(numbers[i]))
        listed = box.run_ok("list", "archives", *[str(word) for option in filters.items() for word in option])
        assert listed.stderr == ""
        selected = record_names(listed.stdout)
        assert selected == [numbers[i] for i in expected_selection(ages, filters)]
        before = box.state()
        dry_run = box.run_ok("delete", "-n", stdin=listed.stdout)
        assert (dry_run.stdout, box.state()) == ("", before)
        assert re.findall(r"would delete archive (\S+)", dry_run.stderr) == selected
        assert box.run_ok("delete", stdin=listed.stdout).stdout == ""
        assert record_names(box.run_ok("list", "archives").stdout) == [numbers[i] for i in oldest_first if numbers[i] not in selected]


@pytest.fixture(scope="module")
def listings(populated: Sandbox) -> dict[Path, str]:
    """What list prints in each directory of the populated sandbox."""
    return {cwd: populated.run_ok("list", "archives", cwd=cwd).stdout
            for cwd in (populated.source, populated.source / "plain")}


@settings(max_examples=30)
@given(text=st.text(alphabet=" \t\n", max_size=12), flags=st.sampled_from([[], ["-n"], ["--dry-run"]]))
def test_delete_without_input_does_nothing(populated: Sandbox, text: str, flags: list[str]) -> None:
    before = populated.state()
    for cwd in (populated.source, populated.root):
        result = populated.run("delete", *flags, cwd=cwd, stdin=text)
        assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert populated.state() == before


WRONG = [
    (["frobnicate"], None, 2, "unknown command 'frobnicate'; see"),
    (["--frobnicate", "list"], None, 2, "unknown option '--frobnicate'; see"),
    *[([command, "--no-such-option"], None, 2, "'--no-such-option'") for command in sorted(OPTIONS)],
    (["delete", "99"], None, 1, "no such archive: 99"),
    (["check", "--max-duration"], None, 2, "check: --max-duration needs a number of seconds."),
    (["check", "--max-duration", "abc"], None, 2, "check: --max-duration needs a number of seconds, not 'abc'."),
    (["list", "archives", "--older", "abc"], None, 2, "--older needs a number"),
    (["list", "archives", "--first", "-3"], None, 2, "--first needs a number"),
    *[([command, "extra"], None, 2, "'extra'") for command in ("store", "check", "status", "index")],
    (["list", "archives", "extra"], None, 2, "'extra'"),
    (["-C", "{root}/missing", "list"], None, 2, "cannot change into"),
    (["init", "{root}/missing"], None, 2, "is not a directory"),
    (["init", "--repo"], None, 2, "--repo needs a repository location"),
    (["delete", "1"], "1\n", 2, "not both"),
]


@pytest.mark.parametrize("args, stdin, status, says", WRONG, ids=[" ".join(case[0]) for case in WRONG])
def test_a_wrong_invocation_is_refused_in_one_line_and_changes_nothing(
        populated: Sandbox, args: list[str], stdin: str | None, status: int, says: str) -> None:
    before = populated.state()
    result = populated.run(*[arg.format(root=populated.root) for arg in args], stdin=stdin)
    assert (result.returncode, result.stdout) == (status, "")
    assert result.stderr.count("\n") == 1 and says in result.stderr, result.stderr
    assert populated.state() == before


# A typo: arguments, and what the one line on stderr says after the program name; status 2
TYPOS = [
    (["lsit"], "unknown command 'lsit'; did you mean list?"),
    (["--hepl"], "unknown option '--hepl'; did you mean --help?"),
    (["--verison"], "unknown option '--verison'; did you mean --version?"),
    (["check", "--max-duraton", "5"], "check: unknown option '--max-duraton'; did you mean --max-duration?"),
    (["list", "--wihtin", "3d"], "list: unknown option '--wihtin'; did you mean --within?"),
    (["restore", "--dry-rn"], "restore: unknown option '--dry-rn'; did you mean --dry-run?"),
    (["release", "--hots", "x"], "release: unknown option '--hots'; did you mean --host?"),
    (["list", "archives", "--olde", "3"], "list: unknown argument '--olde'; did you mean --older?"),
    (["list", "archives", "--cahced"], "list: unknown argument '--cahced'; did you mean --cached?"),
]


@pytest.mark.parametrize("args, says", TYPOS, ids=[" ".join(case[0]) for case in TYPOS])
def test_a_typo_names_the_nearest_spelling(populated: Sandbox, args: list[str], says: str) -> None:
    before = populated.state()
    result = populated.run(*args)
    assert (result.returncode, result.stdout, result.stderr) == (2, "", f"{TOOL.name}: {says}\n")
    assert populated.state() == before


def test_a_typo_of_each_command_names_it() -> None:
    for command in sorted(OPTIONS):
        typo = command[:-2] + command[-1] + command[-2]
        result = subprocess.run([str(TOOL), typo], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        assert (result.returncode, result.stdout) == (2, ""), command
        assert result.stderr == f"{TOOL.name}: unknown command '{typo}'; did you mean {command}?\n", command


def test_a_misspelt_key_is_a_configuration_error_naming_the_nearest_key(sandbox: Sandbox) -> None:
    sandbox.populate()
    config = sandbox.source / CONFIG
    config.write_text(config.read_text() + "SOURCE_DRI=./plain\n")
    before = sandbox.state()
    for args in (["list"], ["list", "archives"], ["store"], ["delete", "1"], ["status"], ["include", "plain"]):
        result = sandbox.run(*args)
        assert (result.returncode, result.stdout) == (3, ""), args
        assert result.stderr == f"{TOOL.name}: {config}: unknown key SOURCE_DRI; did you mean SOURCE_DIR?\n", args
    assert sandbox.state() == before


def test_a_misspelt_filter_word_names_the_nearest(sandbox: Sandbox) -> None:
    sandbox.env["ARCHIVECTL_HOST"] = "ha"
    sandbox.populate()
    with open(sandbox.source / CONFIG, "a") as config:
        config.write("FILTER+=('ha withn=30d')\n")
    result = sandbox.run("list")
    assert (result.returncode, result.stdout) == (3, "")
    assert result.stderr == (f"{TOOL.name}: {CONFIG}: 'withn=30d' in 'ha withn=30d' is not path=, within= or max=; "
                             "did you mean within=?\n")


@pytest.mark.parametrize("bad", ["nosuch", "..", "*"])
def test_delete_says_an_unknown_name_and_deletes_the_others(sandbox: Sandbox, bad: str) -> None:
    sandbox.populate()
    sandbox.run_ok("store")
    first, *rest = record_names(sandbox.run_ok("list", "archives").stdout)
    before = sandbox.state()
    alone = sandbox.run("delete", stdin=bad + "\n")
    assert (alone.returncode, alone.stdout, alone.stderr) == (1, "", f"{TOOL.name}: no such archive: {bad}\n")
    assert sandbox.state() == before
    result = sandbox.run("delete", stdin=f"{first}\n{bad}\n")
    assert (result.returncode, result.stdout) == (1, "") and f"no such archive: {bad}\n" in result.stderr
    assert record_names(sandbox.run_ok("list", "archives").stdout) == rest and rest


def test_a_missing_number_names_the_nearest_and_a_missing_name_the_closest(sandbox: Sandbox) -> None:
    sandbox.initialise()
    fixed_date(sandbox)
    numbers = [record_names(sandbox.run_ok("store").stdout)[0] for _ in range(2)]
    # the misspelt name is one edit from the second archive's name and two from the first's
    for args, says in [(["delete", "-n", "99"], f"no such archive: 99; did you mean {numbers[1]}?"),
                       (["delete", "-n", "0"], f"no such archive: 0; did you mean {numbers[0]}?"),
                       (["delete", "-n", "2_2030-01-01_000001"],
                        "no such archive: 2_2030-01-01_000001; did you mean 2_2030-01-01_000000?")]:
        result = sandbox.run(*args)
        assert (result.returncode, result.stdout, result.stderr) == (1, "", f"{TOOL.name}: {says}\n"), args


def checkout_copy(tmp_path: Path) -> Path:
    """A git repository holding a copy of the dispatcher, the library and the modules, committed once."""
    copy = tmp_path / "checkout"
    shutil.copytree(ROOT / "libexec", copy / "libexec")
    shutil.copytree(ROOT / "lib", copy / "lib", ignore=shutil.ignore_patterns(".git"))
    shutil.copy(TOOL, copy / TOOL.name)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"],
                 ["tag", "v1.2.3"]):
        subprocess.run(["git", "-C", str(copy), *args], env=env, check=True, capture_output=True)
    return copy


def test_version_names_the_tag_the_commit_and_its_date_and_a_dirty_tree(tmp_path: Path) -> None:
    copy = checkout_copy(tmp_path)
    commit = subprocess.run(["git", "-C", str(copy), "log", "-1", "--format=%h %cs"], capture_output=True,
                            text=True, check=True).stdout.strip()
    for flag in ("-V", "--version"):
        result = subprocess.run([str(copy / TOOL.name), flag], capture_output=True, text=True)
        assert (result.returncode, result.stdout, result.stderr) == (0, f"{TOOL.name} 1.2.3 ({commit})\n", "")
    (copy / "lib" / "common.sh").write_text((copy / "lib" / "common.sh").read_text() + "\n")
    result = subprocess.run([str(copy / TOOL.name), "-V"], capture_output=True, text=True)
    assert result.stdout == f"{TOOL.name} 1.2.3 ({commit.replace(' ', '-dirty ')})\n"
    assert re.fullmatch(rf"{TOOL.name} \d+\.\d+\.\d+ \([0-9a-f]{{7,}}(-dirty)? \d{{4}}-\d\d-\d\d\)\n",
                        subprocess.run([str(TOOL), "-V"], capture_output=True, text=True).stdout)


def test_initialise_is_init(sandbox: Sandbox) -> None:
    sandbox.run_ok("initialise", "-n")
    assert not (sandbox.source / CONFIG).exists()
    sandbox.run_ok("initialise")
    assert (sandbox.source / CONFIG).read_text().count("BORG_REPO=") == 1


def test_writes_are_logged_under_the_state_directory(sandbox: Sandbox) -> None:
    sandbox.initialise()
    name = record_names(sandbox.run_ok("store").stdout)[0]
    logs = list((sandbox.home / ".local/state/archivectl").glob("*.log"))
    assert len(logs) == 1
    assert "initialised" in logs[0].read_text()
    assert f"stored archive {name} of" in logs[0].read_text()


def test_docs_agree_with_the_code() -> None:
    result = subprocess.run(["python3", str(ROOT / "scripts" / "gen-docs.py"), "--check"],
                            capture_output=True, text=True)
    assert (result.returncode, result.stdout) == (0, "")


def newest(box: Sandbox, directory: Path | None = None) -> str:
    return record_names(box.run_ok("list", "archives", "--last", "1", cwd=directory).stdout)[0]


def test_create_keeps_an_archive_with_files_borg_could_not_read(sandbox: Sandbox) -> None:
    inner = sandbox.source / "inner"
    sandbox.initialise()
    sandbox.initialise(inner)
    (inner / "locked").write_text("unreadable\n")
    (inner / "locked").chmod(0)
    result = sandbox.run("store", cwd=inner)
    assert result.returncode == 0 and "E locked" in result.stderr
    assert record_names(result.stdout) == [newest(sandbox, inner)]
    logs = (sandbox.home / ".local/state/archivectl").iterdir()
    assert any("locked could not be read" in log.read_text(errors="replace") for log in logs)
    assert len(record_names(sandbox.run_ok("list", "archives", cwd=inner).stdout)) == 1


def shim(box: Sandbox, name: str, script: str) -> None:
    """A command NAME in front of the real one on the sandbox's PATH."""
    directory = box.root / "shims"
    directory.mkdir(exist_ok=True)
    (directory / name).write_text("#!/bin/sh\n" + script)
    (directory / name).chmod(0o755)
    box.env["PATH"] = f"{directory}:{box.env['PATH']}"


def fixed_date(box: Sandbox) -> None:
    """date gives 2030-01-01_000000 for the time in an archive's name, the real date otherwise."""
    shim(box, "date", f'case "$1" in +%Y-%m-%d_%H%M%S) echo 2030-01-01_000000 ;; '
                      f'*) exec {shutil.which("date")} "$@" ;; esac\n')


def test_creates_in_the_same_second_get_the_next_numbers(sandbox: Sandbox) -> None:
    sandbox.initialise()
    fixed_date(sandbox)
    created = [record_names(sandbox.run_ok("store").stdout)[0] for _ in range(2)]
    assert created == ["1", "2"] and record_names(sandbox.run_ok("list", "archives").stdout) == created
    assert archive_names(sandbox) == ["1_2030-01-01_000000", "2_2030-01-01_000000"]


def archive_names(box: Sandbox, directory: Path | None = None) -> list[str]:
    """The names of the archives of the repository of DIRECTORY (src), as borg lists them."""
    listed = subprocess.run(["borg", "list", "--short", str(box.repository(directory))], env=box.env,
                            capture_output=True, text=True, check=True).stdout
    return sorted(listed.splitlines())


def test_numbers_are_never_given_again_after_a_delete(sandbox: Sandbox) -> None:
    sandbox.initialise()
    created = [record_names(sandbox.run_ok("store").stdout)[0] for _ in range(2)]
    sandbox.run_ok("delete", "2")
    assert record_names(sandbox.run_ok("store").stdout) == ["3"]
    sandbox.run_ok("delete", stdin=sandbox.run_ok("list", "archives").stdout)
    assert record_names(sandbox.run_ok("store").stdout) == ["4"] and created == ["1", "2"]


def test_a_failed_create_deletes_only_the_archive_it_made(sandbox: Sandbox) -> None:
    sandbox.initialise()
    borg = shutil.which("borg")
    shim(sandbox, "borg", f'if [ "$1" = create ]; then {borg} "$@"; exit 2; fi\nexec {borg} "$@"\n')
    result = sandbox.run("store")
    assert (result.returncode, result.stdout) == (2, "")
    assert sandbox.run_ok("list", "archives").stdout == ""
    # another run's archive of the same name, which this run's borg did not print
    shim(sandbox, "borg", f'if [ "$1" = create ]; then {borg} "$@" >/dev/null 2>&1; exit 30; fi\nexec {borg} "$@"\n')
    result = sandbox.run("store")
    assert result.returncode == 30
    assert len(record_names(sandbox.run_ok("list", "archives").stdout)) == 1


def test_delete_takes_ids_as_arguments_or_on_standard_input_not_both(populated: Sandbox,
                                                                     listings: dict[Path, str]) -> None:
    numbers = record_names(listings[populated.source])
    before = populated.state()
    dry_run = populated.run_ok("delete", "-n", *numbers)
    assert re.findall(r"would delete archive (\S+)", dry_run.stderr) == numbers
    for stdin in ("", numbers[0] + "\n"):
        result = populated.run("delete", numbers[0], stdin=stdin)
        assert (result.returncode, result.stdout) == (2, "") and "not both" in result.stderr
    assert populated.state() == before


def test_check_fails_on_a_damaged_repository(sandbox: Sandbox) -> None:
    sandbox.initialise()
    sandbox.run_ok("store")
    assert sandbox.run_ok("check").stdout == ""
    segment = max((path for path in (sandbox.repository() / "data").rglob("*") if path.is_file()),
                  key=lambda path: path.stat().st_size)
    with open(segment, "r+b") as damaged:
        damaged.seek(segment.stat().st_size // 2)
        damaged.write(b"\0" * 64)
    result = sandbox.run("check")
    assert result.returncode != 0 and result.stdout == ""


def borg_log(sandbox: Sandbox) -> Path:
    """A borg first in PATH that appends its arguments, one call a line, to the returned file and runs the real one."""
    log = sandbox.root / "borg-calls"
    stub = sandbox.root / "bin" / "borg"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >>{shlex.quote(str(log))}\nPATH={shlex.quote(os.environ["PATH"])} exec borg "$@"\n')
    stub.chmod(0o755)
    return log


def test_check_max_duration_gives_borg_a_partial_repository_check(sandbox: Sandbox) -> None:
    sandbox.initialise()
    sandbox.run_ok("store")
    log = borg_log(sandbox)
    assert sandbox.run_ok("check").stdout == ""
    assert sandbox.run_ok("check", "--max-duration", "60").stdout == ""
    calls = [line for line in log.read_text().splitlines() if line.startswith("check ")]
    repository = sandbox.repository()
    assert calls == [f"check {repository}", f"check --repository-only --max-duration 60 {repository}"]


def test_check_max_duration_still_fails_on_a_damaged_repository(sandbox: Sandbox) -> None:
    sandbox.initialise()
    sandbox.run_ok("store")
    segment = max((path for path in (sandbox.repository() / "data").rglob("*") if path.is_file()),
                  key=lambda path: path.stat().st_size)
    with open(segment, "r+b") as damaged:
        damaged.seek(segment.stat().st_size // 2)
        damaged.write(b"\0" * 64)
    result = sandbox.run("check", "--max-duration", "60")
    assert result.returncode != 0 and result.stdout == ""


@settings(max_examples=25)
@given(seconds=st.integers(1, 10**9), flag=st.sampled_from(["-n", "--dry-run"]),
       before=st.booleans())
def test_check_dry_run_prints_the_borg_command_and_runs_nothing(
        populated: Sandbox, seconds: int, flag: str, before: bool) -> None:
    state = populated.state()
    log = borg_log(populated)
    # the repository is never opened, so a wrong passphrase changes nothing
    populated.env["BORG_PASSPHRASE"] = "wrong"
    try:
        args = [flag, "--max-duration", str(seconds)] if before else ["--max-duration", str(seconds), flag]
        result = populated.run("check", *args)
        plain = populated.run("check", flag)
    finally:
        populated.env["BORG_PASSPHRASE"] = "throwaway"
        (populated.root / "bin" / "borg").unlink(missing_ok=True)
    repository = shlex.quote(str(populated.repository()))
    assert (result.returncode, result.stdout) == (0, "")
    assert result.stderr == f"{TOOL.name}: would run: borg check --repository-only --max-duration {seconds} {repository}\n"
    assert (plain.returncode, plain.stdout) == (0, "")
    assert plain.stderr == f"{TOOL.name}: would run: borg check {repository}\n"
    assert not log.exists()
    assert populated.state() == state


@settings(max_examples=25)
@given(value=st.one_of(st.text(alphabet="0123456789+-. abcx", max_size=6), st.just("0"), st.just("007"))
       .filter(lambda text: not re.fullmatch(r"[1-9][0-9]*", text)))
def test_check_refuses_a_max_duration_that_is_no_positive_whole_number(populated: Sandbox, value: str) -> None:
    state = populated.state()
    result = populated.run("check", "--max-duration", value)
    assert (result.returncode, result.stdout) == (2, "")
    assert result.stderr.count("\n") == 1 and "needs a number of seconds" in result.stderr
    assert populated.state() == state


def test_the_log_is_private_and_holds_no_borg_output(sandbox: Sandbox) -> None:
    sandbox.initialise()
    sandbox.run_ok("store")
    directory = sandbox.home / ".local/state/archivectl"
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert {stat.S_IMODE(path.stat().st_mode) for path in directory.iterdir()} == {0o600}
    logs = list(directory.glob("*.log"))
    text = logs[0].read_text()
    assert "throwaway" not in text and "Archive fingerprint" not in text
    assert all(re.match(r"\S+ \[\d+\] (initialised|kept the passphrase in pass|stored) ", line)
               for line in text.splitlines())


@pytest.mark.parametrize("name", ["cost$USER", "`touch PWNED`"])
def test_a_path_with_shell_characters_stays_one_path(sandbox: Sandbox, name: str) -> None:
    directory = sandbox.root / "w" / name
    directory.mkdir(parents=True)
    (directory / "f.txt").write_text("kept\n")
    sandbox.initialise(directory)
    assert sandbox.repository(directory).parent == sandbox.backups
    archive = record_names(sandbox.run_ok("store", cwd=directory).stdout)[0]
    assert archive == newest(sandbox, directory)
    # the passphrase comes from pass, through the BORG_PASSCOMMAND init wrote
    del sandbox.env["BORG_PASSPHRASE"]
    assert record_names(sandbox.run_ok("list", "archives", cwd=directory).stdout) == [archive]
    assert not list(sandbox.root.rglob("PWNED"))


def test_a_long_path_keeps_its_names_under_name_max(sandbox: Sandbox) -> None:
    directory = sandbox.root / "w"
    while len(os.fsencode(directory)) < 230:
        directory = directory / "dd"
    directory.mkdir(parents=True)
    (directory / "f.txt").write_text("deep\n")
    sandbox.initialise(directory)
    sandbox.run_ok("store", cwd=directory)
    names = [path.name for path in sandbox.backups.iterdir()]
    names += [path.name for path in (sandbox.home / ".local/state/archivectl").iterdir()]
    assert len(names) == 6 and max(len(os.fsencode(name)) for name in names) <= 255


MAKE_DIRECTORIES = {"BINDIR": "bin", "LIBDIR": f"lib/{TOOL.name}", "BASH_COMPLETIONS_DIR": "share/bash-completion/completions",
                    "FISH_COMPLETIONS_DIR": "share/fish/vendor_completions.d", "ZSH_COMPLETIONS_DIR": "share/zsh/site-functions",
                    "MAN1DIR": "share/man/man1", "MAN5DIR": "share/man/man5"}


def make(target: str, prefix: Path, **overrides: str) -> subprocess.CompletedProcess[str]:
    """make TARGET with PREFIX and every directory the Makefile writes inside PREFIX."""
    directories = {"PREFIX": str(prefix), **{name: str(prefix / path) for name, path in MAKE_DIRECTORIES.items()},
                   **overrides}
    assert all(Path(path).is_relative_to(prefix.parent) for path in directories.values())
    env = {name: value for name, value in os.environ.items()
           if name not in directories and name not in ("DESTDIR", "MAKEFLAGS")}
    return subprocess.run(["make", "-s", target, "DESTDIR=", *(f"{name}={path}" for name, path in directories.items())],
                          cwd=ROOT, env=env, capture_output=True, text=True, check=False)


def test_install_replaces_a_link_and_not_what_it_points_at(tmp_path: Path) -> None:
    prefix, checkout = tmp_path / "prefix", tmp_path / "checkout-copy"
    shutil.copy(TOOL, checkout)
    (prefix / "bin").mkdir(parents=True)
    (prefix / "bin" / TOOL.name).symlink_to(checkout)
    assert make("install", prefix, LIBDIR=str(tmp_path / "elsewhere")).returncode == 0
    installed = prefix / "bin" / TOOL.name
    assert not installed.is_symlink() and checkout.read_bytes() == TOOL.read_bytes()
    result = subprocess.run([str(installed), "list"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1 and f"no {CONFIG}" in result.stderr
    versions = [subprocess.run([str(tool), "-V"], cwd=tmp_path, capture_output=True, text=True).stdout
                for tool in (installed, TOOL)]
    assert versions[0] == versions[1] and versions[0].startswith(f"{TOOL.name} ")


def test_install_and_uninstall_take_the_prefix_as_written(tmp_path: Path) -> None:
    prefix = tmp_path / "pre fix ' \" & \\ |"  # a space, both quotes, &, a backslash and |
    assert make("install", prefix).returncode == 0
    installed = prefix / "bin" / TOOL.name
    result = subprocess.run([str(installed), "list"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1 and f"no {CONFIG}" in result.stderr
    versions = [subprocess.run([str(tool), "-V"], cwd=tmp_path, capture_output=True, text=True).stdout
                for tool in (installed, TOOL)]
    assert versions[0] == versions[1] and versions[0].startswith(f"{TOOL.name} ")
    assert [path.name for path in tmp_path.iterdir()] == [prefix.name]
    assert make("uninstall", prefix).returncode == 0
    assert [path for path in prefix.rglob("*") if not path.is_dir()] == []


def test_the_log_names_files_borg_could_not_read_and_not_its_messages(sandbox: Sandbox) -> None:
    (sandbox.source / "C dir").mkdir()
    (sandbox.source / "C dir/secret").write_text("unreadable\n")
    (sandbox.source / "C dir/secret").chmod(0)
    sandbox.initialise()
    assert sandbox.run("store").returncode == 0
    text = next((sandbox.home / ".local/state/archivectl").glob("*.log")).read_text()
    assert "C dir/secret could not be read" in text
    assert "changed while borg read it" not in text and "Errno" not in text


def name_of(box: Sandbox, raw: bytes) -> Path:
    return box.source / os.fsdecode(raw)


def test_files_borg_could_not_read_are_named_with_their_own_bytes(sandbox: Sandbox) -> None:
    for raw in (b"x\xfe", b"x\xff"):
        name_of(sandbox, raw).write_text("unreadable\n")
        name_of(sandbox, raw).chmod(0)
    sandbox.initialise()
    result = sandbox.run("store")
    assert result.returncode == 0
    stderr = os.fsencode(result.stderr)
    assert b"x\xfe" in stderr and b"x\xff" in stderr and b"\xed\xb3" not in stderr
    log = next((sandbox.home / ".local/state/archivectl").glob("*.log")).read_bytes()
    assert b"x\\xfe could not be read" in log and b"x\\xff could not be read" in log  # as tierctl writes a field


def test_a_source_borg_cannot_enter_is_reported_as_such(sandbox: Sandbox) -> None:
    sandbox.initialise()
    (sandbox.source / "closed").mkdir(mode=0o600)
    with open(sandbox.source / CONFIG, "a") as config:
        config.write("SOURCE_DIR=./closed\n")
    result = sandbox.run("store")
    assert (result.returncode, result.stdout) == (1, "")
    assert "no directory ./closed it can read" in result.stderr and "borg status" not in result.stderr
    log = next((sandbox.home / ".local/state/archivectl").glob("*.log")).read_text()
    assert "no directory ./closed it can read" in log


def test_delete_with_a_terminal_on_stdin_waits_for_nothing(populated: Sandbox) -> None:
    before = populated.state()
    leader, follower = pty.openpty()
    try:
        result = subprocess.run([str(TOOL), "delete", "-n"], cwd=populated.source, stdin=follower,
                                capture_output=True, text=True, env=populated.env, timeout=60)
    finally:
        os.close(follower)
        os.close(leader)
    assert (result.returncode, result.stdout) == (2, "")
    assert f"{TOOL.name} list --older 30 | {TOOL.name} delete -n" in result.stderr
    assert result.stderr.count("\n") == 1
    assert populated.state() == before




def bash_completion(box: Sandbox, line: str) -> list[str]:
    """What the bash completion offers for LINE, the cursor at its end, run in src/."""
    script = (f"source {ROOT}/completions/bash/{TOOL.name}.bash; COMP_LINE=$1; COMP_POINT=${{#1}}; "
              f'_{TOOL.name}; printf "%s\\n" "${{COMPREPLY[@]}}"')
    result = subprocess.run(["bash", "-c", script, "bash", line], cwd=box.source, env=box.env, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, check=True)
    return sorted(word for word in result.stdout.split("\n") if word)


def fish_completion(box: Sandbox, line: str) -> list[str]:
    """What the fish completion offers for LINE, run in src/: candidate and description, one per line."""
    if shutil.which("fish") is None:
        pytest.skip("fish is not installed")
    script = f"source {ROOT}/completions/fish/{TOOL.name}.fish; complete -C {shlex.quote(line)}"
    result = subprocess.run(["fish", "--no-config", "-c", script], cwd=box.source, env=box.env,
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True)
    return sorted(result.stdout.splitlines())


def completion_sandbox(box: Sandbox) -> list[str]:
    """src initialised, its passphrase in pass, with two archives and the tool
    on PATH, but no passphrase in the environment; the archives' records"""
    box.initialise()
    box.run_ok("store")
    box.run_ok("store")
    box.env["PATH"] = f"{ROOT}:{box.env['PATH']}"
    del box.env["BORG_PASSPHRASE"]
    return box.run_ok("list", "archives").stdout.splitlines()


HOSTILE = ["$(touch${IFS}pwned)", "x$HOME", "y*", "w\\v", "a b", "[z"]  # what compgen -W would run, expand or split


def test_the_completions_offer_records_as_written_and_read_a_tilde_as_home_as_written(sandbox: Sandbox) -> None:
    """The first fields of the records the tool prints are offered as printed, by literal prefix: none runs,
    expands, splits or globs; ~ in -C DIR is HOME with its &, backslash and $1."""
    home, fake = sandbox.root / "ho&me \\ $1", sandbox.root / "fake"
    (home / "src").mkdir(parents=True)
    fake.mkdir()
    (fake / TOOL.name).write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" >>{shlex.quote(str(fake / "args"))}\n'
                                  f'printf "%s\\t2026-01-01 12:00:00\\n" {" ".join(shlex.quote(h) for h in HOSTILE)}\n')
    (fake / TOOL.name).chmod(0o755)
    (sandbox.source / "yes").write_text("")  # what y* globs to there
    sandbox.env.update(PATH=f"{fake}:{sandbox.env['PATH']}", HOME=str(home))
    assert bash_completion(sandbox, f"{TOOL.name} delete ") == sorted(HOSTILE)
    assert bash_completion(sandbox, f"{TOOL.name} delete x") == ["x$HOME"]
    assert bash_completion(sandbox, f"{TOOL.name} delete [") == ["[z"]
    assert sorted(path.name for path in sandbox.source.iterdir() if path.name in ("pwned", "yes")) == ["yes"]
    for complete in (bash_completion, fish_completion):
        (fake / "args").unlink()
        complete(sandbox, f"{TOOL.name} -C ~/src delete ")
        assert (fake / "args").read_text().startswith(f"-C\n{home / 'src'}\n"), complete.__name__


def test_bash_completes_the_cached_archive_numbers_the_kinds_directories_and_files(sandbox: Sandbox) -> None:
    numbers = sorted(record.split("\t")[0] for record in completion_sandbox(sandbox))
    directories = ["fresh", "inner", "plain"]
    files = [".archivectl", "a.txt", *directories]
    cases = {"delete ": numbers, "delete -n 1 ": numbers, "init ": directories, "init fresh ": [],
             "initialise ": directories, "-C ": directories, "restore --to ": directories, "include pl": ["plain"],
             "list ": ["archives", "config", "entries", *files], "list a.txt ": files, "list archives ": [],
             "list config ": [], "list --": ["--help", "--host", "--human-readable", "--max", "--older", "--within"],
             "list archives --c": ["--cached"], "lis": ["list"], "--v": ["--version"], "status ": [], "store ": [],
             "restore --host ": [], "init --repo ": [], "list archives --older ": [],
             f"-C {sandbox.root} delete ": [], f"-C {sandbox.source}/plain delete ": numbers}
    for line, offered in cases.items():
        assert bash_completion(sandbox, f"{TOOL.name} {line}") == sorted(offered), line


def test_fish_completes_the_cached_archive_numbers_with_dates_the_kinds_directories_and_files(
        sandbox: Sandbox) -> None:
    dated = sorted("\t".join(record.split("\t")[:2]) for record in completion_sandbox(sandbox))
    directories = ["fresh/\tDirectory", "inner/\tDirectory", "plain/\tDirectory"]
    files = ["a.txt", "fresh/", "inner/", "plain/"]
    cases = {"delete ": dated, "delete -n 1 ": dated, "init ": directories, "init fresh ": [],
             "-C ": directories, "restore --to ": directories, "include pl": ["plain/"],
             "list ": sorted(["archives", "config", "entries", *files]), "list archives ": [], "list config ": [],
             "list archives --c": ["--cached\tOnly number and date, from the cache, without borg."],
             "lis": ["list\tprint each file of the logical archive"], "status ": [], "store ": [],
             "restore --host ": [], f"-C {sandbox.root} delete ": [], f"-C {sandbox.source}/plain delete ": dated}
    for line, offered in cases.items():
        assert fish_completion(sandbox, f"{TOOL.name} {line}") == offered, line


def completion_time(box: Sandbox, shell: str, line: str) -> float:
    """Seconds the completion of LINE takes, timed inside the shell around the completion call alone: the
    best of three runs after one untimed run that warms the caches."""
    if shell == "fish":
        argv = ["fish", "--no-config", "-c", f"source {ROOT}/completions/fish/{TOOL.name}.fish; set t0 (date +%s%N); "
                f"complete -C {shlex.quote(line)} >/dev/null; set t1 (date +%s%N); echo $t0 $t1"]
    else:
        argv = ["bash", "-c", f"source {ROOT}/completions/bash/{TOOL.name}.bash; COMP_LINE=$1; COMP_POINT=${{#1}}; "
                f"t0=$(date +%s%N); _{TOOL.name}; t1=$(date +%s%N); echo $t0 $t1", "bash", line]
    times = []
    for _ in range(4):
        stamps = subprocess.run(argv, cwd=box.source, env=box.env, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, check=True).stdout.split()
        times.append((int(stamps[-1]) - int(stamps[-2])) / 1e9)
    return min(times[1:])


def test_list_archives_cached_prints_the_cache_runs_no_borg_and_the_completions_answer_in_a_second(
        sandbox: Sandbox) -> None:
    records = completion_sandbox(sandbox)
    cached = "".join("\t".join(record.split("\t")[:2]) + "\n" for record in records)
    assert sandbox.run_ok("list", "archives", "--cached").stdout == cached
    shells = ["bash"] + (["fish"] if shutil.which("fish") else [])
    for shell in shells:
        for line in (f"{TOOL.name} delete ", f"{TOOL.name} list "):
            assert completion_time(sandbox, shell, line) < 1, (shell, line)
    result = sandbox.run("list", "archives", "--cached", "--last", "1")
    assert (result.returncode, result.stdout) == (2, "") and "takes no other argument" in result.stderr
    repository = sandbox.repository()
    away = repository.with_name(repository.name + ".away")
    repository.rename(away)
    assert sandbox.run_ok("list", "archives", "--cached").stdout == cached
    assert sandbox.run("list", "archives").returncode != 0
    away.rename(repository)
    sandbox.env["BORG_PASSPHRASE"] = "throwaway"
    sandbox.run_ok("delete", records[0].split("\t")[0])
    assert sandbox.run_ok("list", "archives", "--cached").stdout == cached.split("\n", 1)[1]
    for path in (sandbox.home / ".cache" / TOOL.name).glob("*.tsv"):
        path.unlink()
    assert sandbox.run_ok("list", "archives", "--cached").stdout == ""
    assert bash_completion(sandbox, f"{TOOL.name} delete ") == []


def help_phrases() -> dict[str, str]:
    """Each command of the top-level help and the phrase after it."""
    lines = subprocess.run([str(TOOL), "--help"], capture_output=True, text=True, check=True).stdout.splitlines()
    phrases: dict[str, str] = {}
    for i, line in enumerate(lines):
        match = re.match(r"^  ([a-z][a-z-]*)\b(.*?)(?:\s{2,}(\S.*))?$", line)
        if match and match.group(1) != TOOL.name:
            phrases[match.group(1)] = match.group(3) or lines[i + 1].strip()
    return phrases


def test_the_help_fits_one_screen_and_every_command_has_its_own() -> None:
    result = subprocess.run([str(TOOL), "--help"], capture_output=True, text=True)
    lines = result.stdout.splitlines()
    assert result.returncode == 0 and len(lines) <= 24 and max(map(len, lines)) <= 80
    commands = sorted(help_phrases())
    assert commands == sorted(name for name in OPTIONS if name != "initialise")
    for command in commands + ["initialise"]:
        own = subprocess.run([str(TOOL), command, "--help"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        assert own.returncode == 0 and own.stdout.startswith("Usage:\n"), command
        assert f"{TOOL.name} {'init' if command == 'initialise' else command}" in own.stdout.splitlines()[1]
        assert own.stdout != result.stdout


def test_status_prints_the_source_and_the_bare_command_status_then_help(sandbox: Sandbox) -> None:
    result = sandbox.run("status")
    assert (result.returncode, result.stdout) == (1, "") and CONFIG in result.stderr
    sandbox.initialise()
    repository = str(sandbox.repository())
    assert sandbox.run_ok("status").stdout.split("\t")[:5] == [str(sandbox.source), repository, "0", "", ""]
    sandbox.run_ok("store")
    date = sandbox.run_ok("list", "archives").stdout.split("\t")[1]
    fields = sandbox.run_ok("status", cwd=sandbox.source / "plain").stdout.rstrip("\n").split("\t")
    assert fields[:5] == [str(sandbox.source), repository, "1", "1", date] and int(fields[5]) > 0
    assert sandbox.run_ok().stdout.startswith(sandbox.run_ok("status").stdout + "usage: ")
    elsewhere = sandbox.run(cwd=sandbox.root)
    assert elsewhere.returncode == 1 and elsewhere.stdout.startswith("usage: ") and CONFIG in elsewhere.stderr


def test_dash_c_runs_as_if_started_in_the_directory(populated: Sandbox, listings: dict[Path, str]) -> None:
    plain = populated.source / "plain"
    assert populated.run_ok("-C", str(plain), "list", "archives", cwd=populated.root).stdout == listings[plain]
    assert populated.run_ok("-C", "src", "-C", "plain", "status", cwd=populated.root).stdout.startswith(
        f"{populated.source}\t")
    result = populated.run("-C", str(populated.root / "nowhere"), "list")
    assert (result.returncode, result.stdout) == (2, "")


def test_create_prints_borg_statistics_only_with_stats(sandbox: Sandbox) -> None:
    sandbox.initialise()
    assert sandbox.run_ok("store").stderr.count("\n") == 1
    with_stats = sandbox.run_ok("store", "--stats")
    assert "Archive fingerprint" in with_stats.stderr and with_stats.stderr.count("\n") > 5
    assert record_names(with_stats.stdout) == ["2"]


def test_init_keeps_the_passphrase_in_pass_and_commands_read_it_from_there(sandbox: Sandbox) -> None:
    sandbox.initialise()
    entry = sandbox.root / "pass" / TOOL.name / f"{storage_name('safe_name', sandbox.source)}.gpg"
    assert entry.read_text() == "throwaway\n"
    assert sandbox.config_value("BORG_PASSCOMMAND") == f"pass show '{TOOL.name}/{entry.name[:-4]}'"
    del sandbox.env["BORG_PASSPHRASE"]
    assert record_names(sandbox.run_ok("store").stdout) == ["1"]
    assert record_names(sandbox.run_ok("list", "archives").stdout) == ["1"]
    (sandbox.source / CONFIG).unlink()
    result = sandbox.run("init")
    assert result.returncode == 1 and "pass holds" in result.stderr and not (sandbox.source / CONFIG).exists()


def test_store_passphrase_moves_an_old_source_to_pass(sandbox: Sandbox) -> None:
    sandbox.initialise(None, TOOL, "init", "--no-pass")
    assert "BORG_PASSCOMMAND" not in (sandbox.source / CONFIG).read_text()
    sandbox.run_ok("store")
    before = sandbox.state()
    sandbox.run_ok("init", "-n", "--store-passphrase")
    sandbox.env["BORG_PASSPHRASE"] = "wrong"
    result = sandbox.run("init", "--store-passphrase")
    assert result.returncode == 1 and "not the passphrase" in result.stderr
    assert sandbox.state() == before
    sandbox.env["BORG_PASSPHRASE"] = "throwaway"
    sandbox.run_ok("init", "--store-passphrase")
    assert sandbox.config_value("BORG_PASSCOMMAND").startswith("pass show ")
    assert "already" in sandbox.run_ok("init", "--store-passphrase").stderr
    del sandbox.env["BORG_PASSPHRASE"]
    assert record_names(sandbox.run_ok("list", "archives").stdout) == ["1"]


def run_on_a_terminal(box: Sandbox, *args: str, answer: bytes) -> tuple[int, str]:
    """TOOL with ARGS in src/ on a terminal of its own, ANSWER typed at each
    passphrase prompt; its status and all it wrote there."""
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(box.source)
        os.execve(str(TOOL), [str(TOOL), *args], box.env)
    output = b""
    answered = 0
    while True:
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        output += chunk
        while output.count(b"assphrase for") > answered:
            os.write(fd, answer + b"\n")
            answered += 1
    _, status = os.waitpid(pid, 0)
    os.close(fd)
    return os.waitstatus_to_exitcode(status), output.decode(errors="replace").replace("\r", "")


def test_without_a_passphrase_set_it_is_read_once_or_refused(sandbox: Sandbox) -> None:
    sandbox.initialise(None, TOOL, "init", "--no-pass")
    sandbox.run_ok("store")
    sandbox.run_ok("store")
    del sandbox.env["BORG_PASSPHRASE"]
    status, output = run_on_a_terminal(sandbox, "list", "archives", answer=b"throwaway")
    assert status == 0 and output.count("assphrase for") == 1
    assert [line.split("\t")[0] for line in output.splitlines() if RECORD.fullmatch(line)] == ["1", "2"]
    result = sandbox.run("list", "archives")
    assert (result.returncode, result.stdout) == (1, "") and "needs its passphrase" in result.stderr


def test_init_reads_the_passphrase_of_a_new_repository_once(sandbox: Sandbox) -> None:
    del sandbox.env["BORG_PASSPHRASE"]
    status, output = run_on_a_terminal(sandbox, "init", answer=b"typed once")
    assert status == 0 and output.count("assphrase for") == 1, output
    sandbox.borg("config", str(sandbox.repository()), "max_segment_size", "1048576")
    assert record_names(sandbox.run_ok("store").stdout) == ["1"]
    result = sandbox.run("init", str(sandbox.source / "fresh"))
    assert result.returncode == 1 and "BORG_PASSPHRASE" in result.stderr


def fake_ssh(box: Sandbox) -> str:
    """BORG_RSH for a host that is borg serve in remote/ of the sandbox; the URL of that directory."""
    remote = box.root / "remote"
    remote.mkdir()
    (box.root / "bin" / "fake-ssh").write_text(f"#!/bin/sh\ncd {remote} && exec borg serve --restrict-to-path {remote}\n")
    (box.root / "bin" / "fake-ssh").chmod(0o755)
    box.env["BORG_RSH"] = str(box.root / "bin" / "fake-ssh")
    return f"ssh://tester@fakehost{remote}"


def test_a_repository_on_another_host_works_as_a_local_one(sandbox: Sandbox) -> None:
    url = fake_ssh(sandbox)
    sandbox.run_ok("init", "--repo", f"{url}/papers")
    assert sandbox.config_value("BORG_REPO") == f"{url}/papers"
    # later commands reach the host the way init did, with no BORG_RSH set
    assert sandbox.config_value("BORG_RSH") == sandbox.env.pop("BORG_RSH")
    sandbox.borg("config", str(sandbox.root / "remote/papers"), "max_segment_size", "1048576")
    first = record_names(sandbox.run_ok("store").stdout)[0]
    (sandbox.source / "a.txt").write_text("changed\n")
    second = record_names(sandbox.run_ok("store").stdout)[0]
    assert record_names(sandbox.run_ok("list", "archives").stdout) == [first, second] == ["1", "2"]
    sandbox.run_ok("restore", "--to", str(sandbox.root / "out"), "a.txt")
    assert (sandbox.root / "out/a.txt").read_text() == "changed\n"
    sandbox.run_ok("check")
    sandbox.run_ok("delete", first)
    assert record_names(sandbox.run_ok("list", "archives").stdout) == [second]
    # a root that is a URL holds the repository of each source under its name
    sandbox.env.update(BORG_BACKUP_ROOT=url, BORG_RSH=sandbox.config_value("BORG_RSH"))
    inner = sandbox.source / "inner"
    sandbox.run_ok("init", cwd=inner)
    name = storage_name("safe_name", inner)
    assert sandbox.config_value("BORG_REPO", inner) == f"{url}/{name}" and (sandbox.root / "remote" / name).is_dir()
    # init on a source whose repository is there already uses it
    (inner / CONFIG).unlink()
    (sandbox.root / "pass" / TOOL.name / f"{name}.gpg").unlink()
    assert "using the existing" in sandbox.run_ok("init", cwd=inner).stderr


def storage_name(function: str, path: Path) -> str:
    """What FUNCTION of lib/common.sh makes of PATH."""
    script = 'source "$0" && "$1" "$2"'
    return subprocess.run(["bash", "-c", script, str(ROOT / "lib" / "common.sh"), function, str(path)],
                          capture_output=True, text=True, check=True).stdout.rstrip("\n")


def test_repositories_are_named_after_the_path(sandbox: Sandbox) -> None:
    sandbox.initialise()
    assert sandbox.repository() == sandbox.backups / storage_name("safe_name", sandbox.source)
    assert storage_name("safe_name", Path("/srv/data/test")) == "srv__data__test"


def test_storage_goes_under_the_configured_root_else_the_data_directory(sandbox: Sandbox) -> None:
    del sandbox.env["BORG_BACKUP_ROOT"]
    name = storage_name("safe_name", sandbox.source)
    says = "initialise the Borg repository {}/" + name
    assert says.format(sandbox.home / ".local/share/archivectl") in sandbox.run_ok("init", "-n").stderr
    config = sandbox.home / ".config/archivectl/config"
    config.parent.mkdir(parents=True)
    config.write_text(f"BORG_BACKUP_ROOT={shlex.quote(str(sandbox.backups))}\n")
    assert says.format(sandbox.backups) in sandbox.run_ok("init", "-n").stderr
    sandbox.env["BORG_BACKUP_ROOT"] = str(sandbox.root / "env")
    assert says.format(sandbox.root / "env") in sandbox.run_ok("init", "-n").stderr


KINDS = ("config", "data", "state", "cache")


def test_list_config_prints_each_directory_and_its_source(sandbox: Sandbox) -> None:
    listed = sandbox.run_ok("list", "config", cwd=sandbox.root)
    assert listed.stdout == "".join(f"{kind}\t{sandbox.env[f'XDG_{kind.upper()}_HOME']}/archivectl\txdg\n"
                                    for kind in KINDS) + "HUMAN_READABLE\ttrue\tdefault\n"
    for kind in KINDS:
        del sandbox.env[f"XDG_{kind.upper()}_HOME"]
    sandbox.env["ARCHIVECTL_DATA_DIR"] = str(sandbox.root / "d")
    assert sandbox.run_ok("list", "config").stdout == (
        f"config\t{sandbox.home}/.config/archivectl\tdefault\n"
        f"data\t{sandbox.root}/d\tenv\n"
        f"state\t{sandbox.home}/.local/state/archivectl\tdefault\n"
        f"cache\t{sandbox.home}/.cache/archivectl\tdefault\n"
        "HUMAN_READABLE\ttrue\tdefault\n")


def test_the_cache_directory_follows_its_variable_then_sdmr_cache_home_then_xdg_then_home(sandbox: Sandbox) -> None:
    def cache() -> str:
        return next(row for row in sandbox.run_ok("list", "config").stdout.splitlines() if row.startswith("cache\t"))

    home, sdmr, own = sandbox.home / ".cache/archivectl", sandbox.root / "sdmr", sandbox.root / "own"
    assert cache() == f"cache\t{home}\txdg"
    sandbox.env["SDMR_CACHE_HOME"] = str(sdmr)
    assert cache() == f"cache\t{sdmr}/archivectl\tsdmr"
    sandbox.env["ARCHIVECTL_CACHE_DIR"] = str(own)
    assert cache() == f"cache\t{own}\tenv"
    del sandbox.env["ARCHIVECTL_CACHE_DIR"]
    sandbox.env["SDMR_CACHE_HOME"] = "relative/cache"
    assert cache() == f"cache\t{home}\txdg"
    del sandbox.env["XDG_CACHE_HOME"]
    assert cache() == f"cache\t{home}\tdefault"
    sandbox.env["SDMR_CACHE_HOME"] = str(sdmr)
    assert [row for row in sandbox.run_ok("list", "config").stdout.splitlines() if row.startswith("state\t")] == [
        f"state\t{sandbox.home}/.local/state/archivectl\txdg"]


def on_terminal(box: Sandbox, *args: str) -> str:
    """TOOL with ARGS in src/ on a terminal, which script gives it: stdout with the terminal's line ends undone, and
    stderr dropped."""
    command = shlex.join([str(TOOL), *args]) + " 2>/dev/null"
    done = subprocess.run(["script", "-qec", command, "/dev/null"], cwd=box.source, env={**box.env, "SHELL": "/bin/sh"},
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    return done.stdout.replace("\r\n", "\n")


def iec(n: int) -> str:
    """N bytes as du -h and numfmt --to=iec write them."""
    return subprocess.run(["numfmt", "--to=iec", str(n)], capture_output=True, text=True, check=True).stdout.strip()


SIZED = ((("status",), (6,)), (("list", "archives"), (3, 5)), (("list", "entries"), (5,)), (("list",), (5,)))


def test_sizes_are_in_iec_units_on_a_terminal_and_with_human_readable(sandbox: Sandbox) -> None:
    sandbox.initialise()
    (sandbox.source / "big.bin").write_bytes(os.urandom(3_000_000))
    (sandbox.source / "mid.bin").write_bytes(os.urandom(5000))
    sandbox.run_ok("store")
    for args, fields in SIZED:
        piped = sandbox.run_ok(*args).stdout
        units = sandbox.run_ok(*args, "--human-readable").stdout
        want = "".join("\t".join(iec(int(field)) if n + 1 in fields and field.isdigit() else field
                                 for n, field in enumerate(line.split("\t"))) + "\n" for line in piped.splitlines())
        assert units == want, args
        assert on_terminal(sandbox, *args) == units, args
    for store in (lambda: sandbox.run_ok("store", "--human-readable").stdout, lambda: on_terminal(sandbox, "store")):
        stored = store()
        assert stored == sandbox.run_ok("list", "archives", "--human-readable").stdout.splitlines(keepends=True)[-1]
    entries = sandbox.run_ok("list", "entries").stdout
    assert "\t3000000\t" in entries and "\t2.9M\t" in sandbox.run_ok("list", "entries", "--human-readable").stdout
    # sort -h orders the units as sort -n orders the bytes
    def sorted_column(text: str, how: str) -> list[str]:
        done = subprocess.run(["sort", "-t", "\t", f"-k5,5{how}"], input=text, capture_output=True, text=True,
                              env={**os.environ, "LC_ALL": "C"}, check=True)
        return [line.split("\t")[4] for line in done.stdout.splitlines()]
    units = sandbox.run_ok("list", "entries", "--human-readable").stdout
    assert sorted_column(units, "h") == [iec(int(n)) for n in sorted_column(entries, "n")]
    config = sandbox.home / ".config" / "archivectl" / "config"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text("HUMAN_READABLE=false\n")
    for args, _ in SIZED:
        assert on_terminal(sandbox, *args) == sandbox.run_ok(*args).stdout, args
    assert sandbox.run_ok("list", "config").stdout.endswith("HUMAN_READABLE\tfalse\tconfig\n")


def test_a_misspelt_human_readable_option_key_or_value_names_the_nearest(sandbox: Sandbox) -> None:
    sandbox.initialise()
    result = sandbox.run("status", "--human-readabel")
    assert (result.returncode, result.stdout) == (2, "") and "did you mean --human-readable?" in result.stderr
    for args in (["list", "--human-readabel"], ["list", "archives", "--human-readabel"],
                 ["list", "entries", "--human-readabel"], ["store", "--human-readabel"]):
        result = sandbox.run(*args)
        assert (result.returncode, result.stdout) == (2, "") and "did you mean --human-readable?" in result.stderr, args
    config = sandbox.home / ".config" / "archivectl" / "config"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text("HUMAN_READABLE=ture\n")
    result = sandbox.run("status")
    assert (result.returncode, result.stdout) == (3, "")
    assert f"{config}: HUMAN_READABLE cannot be 'ture'; did you mean true?" in result.stderr
    config.write_text("HUMAN_REDABLE=false\n")
    result = sandbox.run("list", "config")
    assert (result.returncode, result.stdout) == (3, "")
    assert f"{config}: unknown key HUMAN_REDABLE; did you mean HUMAN_READABLE?" in result.stderr


@pytest.mark.xfail(strict=True, reason="sequence_file in archivectl and index_dir in libexec/logical.sh read "
                   "XDG_STATE_HOME instead of tool_dir state")
def test_a_full_run_creates_nothing_under_home(sandbox: Sandbox) -> None:
    for name in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "BORG_BACKUP_ROOT"):
        del sandbox.env[name]
    dirs = {kind: sandbox.root / "dirs" / kind for kind in ("cache", *KINDS)}
    sandbox.env.update({f"ARCHIVECTL_{kind.upper()}_DIR": str(path) for kind, path in dirs.items()})
    sandbox.initialise()
    first = record_names(sandbox.run_ok("store").stdout)[0]
    (sandbox.source / "a.txt").write_text("changed\n")
    sandbox.run_ok("store")
    for args in (["list"], ["list", "archives"], ["list", "entries"], ["status"], ["index"], ["check"],
                 ["restore", "--to", str(sandbox.root / "out")], ["export-key"]):
        sandbox.run_ok(*args)
    sandbox.run_ok("delete", first)
    assert sandbox.run_ok("list", "config").stdout == "".join(f"{kind}\t{dirs[kind]}\tenv\n" for kind in KINDS)
    assert sandbox.repository().parent == dirs["data"]
    assert list(dirs["state"].glob("*.log"))
    assert list(sandbox.home.iterdir()) == []


def test_the_manual_pages_fit_255_lines_at_80_columns() -> None:
    if shutil.which("man") is None:
        pytest.skip("man is not installed")
    pages = sorted((ROOT / "man").glob("*.[15]"))
    assert len(pages) == 2
    for page in pages:
        rendered = subprocess.run(["man", "-l", str(page)], env={**os.environ, "MANWIDTH": "80", "MANPAGER": "cat"},
                                  capture_output=True, text=True, check=True).stdout
        assert 0 < len(rendered.splitlines()) <= 255, page.name


def test_export_key_prints_the_key_borg_imports_back(sandbox: Sandbox) -> None:
    sandbox.initialise()
    sandbox.run_ok("store")
    before = sandbox.state()
    key = sandbox.run_ok("export-key").stdout
    paper = sandbox.run_ok("export-key", "--paper").stdout
    assert key.startswith("BORG_KEY ") and paper and paper != key
    assert sandbox.state() == before
    exported = sandbox.root / "exported.key"
    exported.write_text(key)
    sandbox.borg("key", "import", str(sandbox.repository()), str(exported))
    assert record_names(sandbox.run_ok("list", "archives").stdout) == ["1"]
    result = sandbox.run("export-key", "--qr")
    assert (result.returncode, result.stdout) == (2, "")


def test_change_passphrase_changes_the_repository_and_its_pass_entry(sandbox: Sandbox) -> None:
    sandbox.initialise()
    sandbox.run_ok("store")
    entry = sandbox.root / "pass" / TOOL.name / f"{storage_name('safe_name', sandbox.source)}.gpg"
    del sandbox.env["BORG_PASSPHRASE"]
    before = sandbox.state()
    assert "would give" in sandbox.run_ok("change-passphrase", "-n").stderr
    assert sandbox.state() == before and entry.read_text() == "throwaway\n"
    sandbox.env["BORG_NEW_PASSPHRASE"] = "fresh"
    sandbox.run_ok("change-passphrase")
    del sandbox.env["BORG_NEW_PASSPHRASE"]
    assert entry.read_text() == "fresh\n"
    assert record_names(sandbox.run_ok("list", "archives").stdout) == ["1"]
    sandbox.env["BORG_PASSPHRASE"] = "throwaway"
    assert sandbox.run("list", "archives").returncode != 0


def test_change_passphrase_reads_the_pass_entry_as_borg_does_and_runs_nothing_in_it(sandbox: Sandbox) -> None:
    """The entry of a BORG_PASSCOMMAND `pass show ENTRY' is the word borg's shlex reads: quotes and backslashes undone,
    $( ), backquotes and globs kept as written; a command with another word is refused before anything changes."""
    sandbox.initialise(None, TOOL, "init", "--no-pass")
    sandbox.run_ok("store")
    name = "odd/we ird $(touch${IFS}pwned) `touch pwned2` \"q\" it's * \\ \\x"
    command = "pass show odd/\"we ird $(touch${IFS}pwned) `touch pwned2` \\\"q\\\" it's * \\\\ \\x\""
    assert shlex.split(command) == ["pass", "show", name]
    entry = sandbox.root / "pass" / f"{name}.gpg"
    entry.parent.mkdir(parents=True)
    entry.write_text("throwaway\n")
    del sandbox.env["BORG_PASSPHRASE"]
    sandbox.env["BORG_PASSCOMMAND"] = command
    before = sandbox.state()
    assert f"keep it in pass as {name}\n" in sandbox.run_ok("change-passphrase", "-n").stderr
    sandbox.env["BORG_NEW_PASSPHRASE"] = "fresh"
    sandbox.run_ok("change-passphrase")
    assert entry.read_text() == "fresh\n" and not list(sandbox.root.rglob("pwned*"))
    assert sorted(path.relative_to(sandbox.root / "pass") for path in (sandbox.root / "pass").rglob("*.gpg")) == [
        Path(f"{name}.gpg")]
    sandbox.env["BORG_PASSCOMMAND"] = f"pass show 'odd/x' {shlex.quote(name)}"
    before = sandbox.state()
    result = sandbox.run("change-passphrase")
    assert result.returncode == 1 and "BORG_PASSCOMMAND" in result.stderr and sandbox.state() == before
    assert entry.read_text() == "fresh\n"

def test_change_passphrase_reads_the_new_one_twice_on_a_terminal(sandbox: Sandbox) -> None:
    sandbox.initialise(None, TOOL, "init", "--no-pass")
    sandbox.run_ok("store")
    status, output = run_on_a_terminal(sandbox, "change-passphrase", answer=b"typed twice")
    assert status == 0 and output.count("assphrase for") == 2, output
    sandbox.env["BORG_PASSPHRASE"] = "typed twice"
    assert record_names(sandbox.run_ok("list", "archives").stdout) == ["1"]
    result = sandbox.run("change-passphrase")
    assert result.returncode == 1 and "BORG_NEW_PASSPHRASE" in result.stderr


def test_store_within_leaves_out_the_exclude_paths_as_written_and_takes_any_file_name(sandbox: Sandbox) -> None:
    """With STORE_WITHIN, an EXCLUDE path holding glob characters leaves out that path alone, as borg's pp: does
    without it, and a file whose name holds a newline, a backslash or a glob character is stored whole."""
    sandbox.initialise()
    names = ("skip[1]/f", "skip1/f", "a*b/f", "aXb/f", "new\nline.txt", "back\\slash?.txt")
    for name in names:
        (sandbox.source / name).parent.mkdir(parents=True, exist_ok=True)
        (sandbox.source / name).write_text("x\n")
    sandbox.run_ok("exclude", "skip[1]", "a*b")
    stored = []
    for within in ("", "STORE_WITHIN=1\n"):
        with (sandbox.source / CONFIG).open("a") as config:
            config.write(within)
        sandbox.run_ok("store")
        listed = subprocess.run(["borg", "list", "--json-lines", f"{sandbox.repository()}::" + archive_names(sandbox)[-1]],
                                env=sandbox.env, capture_output=True, text=True, check=True).stdout
        stored.append({json.loads(line)["path"] for line in listed.splitlines()} & {*names})
    assert stored == [{"skip1/f", "aXb/f", "new\nline.txt", "back\\slash?.txt"}] * 2, stored

def test_store_within_refuses_a_file_name_holding_a_carriage_return(sandbox: Sandbox) -> None:
    """borg reads --paths-from-stdin with universal newlines, so a carriage return in a name would reach it as a
    newline: with STORE_WITHIN, store names such a file and stores nothing; without it, borg walks the tree and keeps
    the name."""
    sandbox.initialise()
    name = "cr\rname.txt"
    (sandbox.source / name).write_text("x\n")
    plain = (sandbox.source / CONFIG).read_text()
    (sandbox.source / CONFIG).write_text(plain + "STORE_WITHIN=1\n")
    result = sandbox.run("store")
    assert result.returncode != 0 and "cr\\rname.txt" in result.stderr and "carriage return" in result.stderr, result
    assert archive_names(sandbox) == []
    (sandbox.source / CONFIG).write_text(plain)
    sandbox.run_ok("store")
    listed = subprocess.run(["borg", "list", "--json-lines", f"{sandbox.repository()}::" + archive_names(sandbox)[-1]],
                            env=sandbox.env, capture_output=True, text=True, check=True).stdout
    assert name in {json.loads(line)["path"] for line in listed.splitlines()}

def test_the_ignore_file_reads_as_gitignore_does(sandbox: Sandbox) -> None:
    sandbox.initialise()
    for name in ("skip.txt", "plain/skip.txt", "top/f.txt", "plain/top/f.txt", "tmp/f.txt", "plain/tmp/f.txt"):
        (sandbox.source / name).parent.mkdir(parents=True, exist_ok=True)
        (sandbox.source / name).write_text("x\n")
    (sandbox.source / IGNORE).write_text("# comment\n\nskip.txt\n/top/\n")
    sandbox.run_ok("store")
    paths = set(subprocess.run(["borg", "list", "--format", "{path}{NL}", f"{sandbox.repository()}::"
                                + archive_names(sandbox)[-1]], env=sandbox.env, capture_output=True, text=True,
                               check=True).stdout.split())
    assert {"skip.txt", "plain/skip.txt", "top/f.txt"}.isdisjoint(paths)
    assert {"plain/top/f.txt", "tmp/f.txt", "plain/tmp/f.txt"} <= paths and IGNORE not in paths
    (sandbox.source / IGNORE).unlink()
    sandbox.run_ok("store")
    paths = set(subprocess.run(["borg", "list", "--format", "{path}{NL}", f"{sandbox.repository()}::"
                                + archive_names(sandbox)[-1]], env=sandbox.env, capture_output=True, text=True,
                               check=True).stdout.split())
    assert {"tmp/f.txt", "plain/tmp/f.txt"}.isdisjoint(paths) and "skip.txt" in paths


def test_store_keeps_the_message_in_the_comment(sandbox: Sandbox) -> None:
    sandbox.initialise()
    (sandbox.source / "plain" / "a.txt").write_text("a\n")
    sandbox.env["ARCHIVECTL_HOST"] = "box"
    before = sandbox.state()
    dry = sandbox.run_ok("store", "-n", "-m", "before adding X")
    assert "with the comment host=box before adding X" in dry.stderr
    assert sandbox.state() == before
    stored = sandbox.run_ok("store", "--message", "before adding X").stdout.strip()
    assert RECORD.fullmatch(stored).group(6) == "host=box before adding X"
    listed = sandbox.run_ok("list", "archives").stdout.splitlines()
    assert [RECORD.fullmatch(line).group(6) for line in listed] == ["host=box before adding X"]
    assert {line.split("\t")[1] for line in sandbox.run_ok("list").stdout.splitlines()} == {"box"}
    plain = sandbox.run_ok("store").stdout.strip()
    assert RECORD.fullmatch(plain).group(6) == "host=box"
    refused = sandbox.run("store", "-m", "two\nlines")
    assert refused.returncode == 2 and "takes one line of text" in refused.stderr
