"""archivectl runs at once give what the same runs give one after another: a run that needs the repository, the
configuration or a directory another run holds waits for it, saying so, and fails on no lock of borg's."""
from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import tomllib
import time
from pathlib import Path
from typing import Callable

import pytest

from conftest import CONFIG, Result, Sandbox, TOOL
from test_archivectl import record_names, shim
from test_logical import second_host

# A gate in a shim: a run started with GATE=NAME stops there, marks that it
# has, and goes on once the test opens the gate NAME.
GATE = r'''
gate() {
    touch "$GATES/$GATE.reached"
    while [ ! -e "$GATES/$GATE.open" ]; do [ -d "$GATES" ] || exit 1; sleep 0.05; done
}
'''


def gates(box: Sandbox) -> Path:
    path = box.root / "gates"
    path.mkdir(exist_ok=True)
    return path


def start(box: Sandbox, *args: str, gate: str = "", cwd: Path | None = None,
          env: dict[str, str] | None = None) -> subprocess.Popen[str]:
    """TOOL with ARGS in CWD (src) and the variables ENV, started and left running; GATE names the gate it stops
    at."""
    env = dict(box.env, GATES=str(gates(box)), GATE=gate, **(env or {}))
    return subprocess.Popen([str(TOOL), *args], cwd=cwd or box.source, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="surrogateescape")


def finish(run: subprocess.Popen[str]) -> Result:
    out, err = run.communicate(timeout=300)
    return Result(run.returncode, out, err)


def piped(box: Sandbox, feed: str, verb: str, timeout: float = 60) -> Result | None:
    """TOOL FEED piped into TOOL VERB in src, in a process group of their own; None, the group killed, if they
    have not ended within TIMEOUT seconds."""
    tool = shlex.quote(str(TOOL))
    run = subprocess.Popen(["bash", "-c", f"set -o pipefail; {tool} {feed} | {tool} {verb}"], cwd=box.source,
                           env=box.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True, errors="surrogateescape", start_new_session=True)
    try:
        out, err = run.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(run.pid, signal.SIGKILL)
        run.communicate()
        return None
    return Result(run.returncode, out, err)


def eventually(check: Callable[[], bool], timeout: float = 60) -> bool:
    """Whether CHECK holds within TIMEOUT seconds."""
    end = time.monotonic() + timeout
    while not check():
        if time.monotonic() > end:
            return False
        time.sleep(0.1)
    return True


def reached(box: Sandbox, name: str) -> bool:
    return (gates(box) / f"{name}.reached").exists()


def open_gate(box: Sandbox, name: str) -> None:
    (gates(box) / f"{name}.open").touch()


def settle(runs: list[subprocess.Popen[str]], seconds: float = 4) -> None:
    """Wait until RUNS have ended, or SECONDS for those that wait for a lock."""
    eventually(lambda: all(run.poll() is not None for run in runs), timeout=seconds)


def waited(result: Result, what: str) -> bool:
    return f"{TOOL.name}: waiting for {what}\n" in result.stderr


def outcome(box: Sandbox, args: tuple[str, ...]) -> tuple[int, str]:
    result = box.run(*args)
    return result.returncode, result.stdout


def readers_see_before_or_after(box: Sandbox, writer: list[str], gate: str, readers: list[list[str]],
                                copies: int = 3) -> list[Result]:
    """COPIES of each of READERS at once while WRITER stops at GATE: each exits and prints as it does before the
    writer or after it. Their results."""
    before = {tuple(args): outcome(box, tuple(args)) for args in readers}
    writing = start(box, *writer, gate=gate)
    assert eventually(lambda: reached(box, gate)), "the writer never reached its gate"
    runs = [(tuple(args), start(box, *args)) for args in readers for _ in range(copies)]
    settle([run for _, run in runs])
    open_gate(box, gate)
    written = finish(writing)
    assert written.returncode == 0, written.stderr
    after = {tuple(args): outcome(box, tuple(args)) for args in readers}
    results = []
    for args, run in runs:
        result = finish(run)
        assert (result.returncode, result.stdout) in (before[args], after[args]), (args, result)
        results.append(result)
    return results


def borg_holds(box: Sandbox, command: str, gate: str) -> None:
    """borg COMMAND, in a run started with GATE=GATE, first holds the repository's lock and stops there, as a long
    borg COMMAND would hold it."""
    real = shutil.which("borg")
    shim(box, "borg", f'''if [ "$GATE:$1" = "{gate}:{command}" ]; then
    for arg; do case "$arg" in *::*) repo=${{arg%%::*}} ;; esac; done
    {real} with-lock "$repo" sh -c 'touch "$GATES/$GATE.reached"; while [ ! -e "$GATES/$GATE.open" ]; do [ -d "$GATES" ] || exit 1; sleep 0.05; done'
fi
exec {real} "$@"
''')


def test_readers_wait_for_a_store_and_print_what_it_left(sandbox: Sandbox) -> None:
    """A store stops holding borg's lock, as a long borg create does; lists and statuses meanwhile wait for it,
    saying so, and print what they print after it."""
    sandbox.populate()
    borg_holds(sandbox, "create", "store")
    results = readers_see_before_or_after(sandbox, ["store"], "store",
                                          [["list", "archives"], ["list"], ["status"]])
    assert all(waited(result, sandbox.config_value("BORG_REPO")) for result in results)


def test_stores_at_once_end_as_one_after_another(sandbox: Sandbox) -> None:
    """The first of four stores stops holding borg's lock; the others wait for it, then store in turn."""
    sandbox.initialise()
    borg_holds(sandbox, "create", "store")
    first = start(sandbox, "store", gate="store")
    assert eventually(lambda: reached(sandbox, "store"))
    others = [start(sandbox, "store") for _ in range(3)]
    settle(others)
    open_gate(sandbox, "store")
    results = [finish(first)] + [finish(run) for run in others]
    assert [result.returncode for result in results] == [0] * 4, [result.stderr for result in results]
    assert sorted(int(record_names(result.stdout)[0]) for result in results) == [1, 2, 3, 4]
    assert all(waited(result, sandbox.config_value("BORG_REPO")) for result in results[1:])


@pytest.mark.xfail(strict=True, reason="the lock is this host's: a run on another host meets borg's own lock, "
                                       "which gives up after a second")
def test_stores_on_two_hosts_at_once_end_as_one_after_another(sandbox: Sandbox) -> None:
    """A store on one host stops holding borg's lock; a store on another host, with a state directory of its own,
    meanwhile waits for it."""
    sandbox.initialise()
    far = second_host(sandbox, "far")
    borg_holds(sandbox, "create", "store")
    first = start(sandbox, "store", gate="store")
    assert eventually(lambda: reached(sandbox, "store"))
    second = start(sandbox, "store", cwd=far, env={"XDG_STATE_HOME": str(sandbox.root / "far-state"),
                                                   "ARCHIVECTL_HOST": "far"})
    settle([second])
    open_gate(sandbox, "store")
    assert [finish(first).returncode, finish(second).returncode] == [0, 0]


def test_includes_and_excludes_at_once_keep_every_line(sandbox: Sandbox) -> None:
    """The first of four includes and excludes stops before it moves its new configuration in place; the others
    wait for it, and the configuration keeps the line of each."""
    sandbox.initialise()
    for name in "pqrs":
        (sandbox.source / name).write_text(f"{name}\n")
    shim(sandbox, "mv", GATE + f'case "$GATE:$*" in manifest:*.archivectl.*) gate ;; esac\n'
                        f'exec {shutil.which("mv")} "$@"\n')
    first = start(sandbox, "include", "p", gate="manifest")
    assert eventually(lambda: reached(sandbox, "manifest"))
    others = [start(sandbox, "include", "q"), start(sandbox, "exclude", "r"), start(sandbox, "include", "s")]
    settle(others)
    open_gate(sandbox, "manifest")
    results = [finish(first)] + [finish(run) for run in others]
    assert [result.returncode for result in results] == [0] * 4
    manifest = tomllib.loads((sandbox.source / CONFIG).read_text())
    assert {"p", "q", "s"} == set(manifest["INCLUDE"]) and manifest["EXCLUDE"] == ["r"], manifest
    assert all(waited(result, str(sandbox.source / CONFIG)) for result in results[1:])


def test_inits_of_one_source_at_once_end_as_one_after_another(sandbox: Sandbox) -> None:
    """The first of four inits of src stops before borg init; the others wait for it, then find src a source
    already, and the passphrase stays in pass."""
    real = shutil.which("borg")
    shim(sandbox, "borg", GATE + f'case "$GATE:$1" in init:init) gate ;; esac\nexec {real} "$@"\n')
    first = start(sandbox, "init", gate="init")
    assert eventually(lambda: reached(sandbox, "init"))
    others = [start(sandbox, "init") for _ in range(3)]
    settle(others)
    open_gate(sandbox, "init")
    results = [finish(first)] + [finish(run) for run in others]
    assert [result.returncode for result in results] == [0] * 4, [result.stderr for result in results]
    assert "initialised" in results[0].stderr
    for result in results[1:]:
        assert f"holds a {CONFIG} already" in result.stderr and waited(result, str(sandbox.source / CONFIG))
    sandbox.borg("config", str(sandbox.repository()), "max_segment_size", "1048576")
    del sandbox.env["BORG_PASSPHRASE"]
    sandbox.run_ok("store")


def archive_name(box: Sandbox, number: str) -> str:
    """The name of archive NUMBER of the repository of src."""
    names = subprocess.run(["borg", "list", "--short", str(box.repository())], env=box.env, capture_output=True,
                           text=True, check=True).stdout.split()
    return next(name for name in names if name.startswith(f"{number}_"))


def contents(box: Sandbox, number: str, paths: tuple[str, ...]) -> tuple[str | None, ...]:
    """What archive NUMBER of the repository of src holds at each of PATHS, None where it holds nothing."""
    repository, name = box.repository(), archive_name(box, number)
    held = []
    for path in paths:
        result = subprocess.run(["borg", "extract", "--stdout", f"{repository}::{name}", path], env=box.env,
                                cwd=box.source, capture_output=True, text=True)
        held.append(result.stdout if result.returncode == 0 else None)
    return tuple(held)


def test_stores_during_a_restore_into_their_source_store_it_before_or_after(sandbox: Sandbox) -> None:
    """A restore from the repository of another source into src stops with x/f written and y/g not; four stores of
    src meanwhile wait for it, then store x/f and y/g both, and no scratch file of the restore."""
    other = sandbox.root / "other"
    for path in ("x/f", "y/g"):
        (other / path).parent.mkdir(parents=True)
        (other / path).write_text(f"{path}\n")
    sandbox.initialise(other)
    sandbox.run_ok("store", cwd=other)
    sandbox.initialise()
    shim(sandbox, "mkdir", GATE + f'case "$GATE:$*" in half:*/src/y) gate ;; esac\n'
                           f'exec {shutil.which("mkdir")} "$@"\n')
    restoring = start(sandbox, "restore", "--to", str(sandbox.source), gate="half", cwd=other)
    assert eventually(lambda: reached(sandbox, "half"))
    stores = [start(sandbox, "store") for _ in range(4)]
    settle(stores)
    open_gate(sandbox, "half")
    assert finish(restoring).returncode == 0
    results = [finish(run) for run in stores]
    assert [result.returncode for result in results] == [0] * 4, [result.stderr for result in results]
    for result in results:
        number = record_names(result.stdout)[0]
        assert contents(sandbox, number, ("x/f", "y/g")) == ("x/f\n", "y/g\n")
        listed = subprocess.run(["borg", "list", "--short", f"{sandbox.repository()}::{archive_name(sandbox, number)}"],
                                env=sandbox.env, capture_output=True, text=True, check=True).stdout
        assert ".archivectl-restore." not in listed, listed
    assert any(waited(result, str(sandbox.source)) for result in results)


def test_a_verb_reads_what_a_list_pipes_in_before_it_waits_for_the_locks_the_list_holds(sandbox: Sandbox) -> None:
    """A list writes more than a pipe holds while it holds the repository, and the verb it feeds ends all the same."""
    many = sandbox.source / "many"
    many.mkdir()
    for n in range(400):
        (many / f"{n:03d}-{'x' * 200}").write_text(f"{n}\n")
    sandbox.initialise()
    for n in range(3):
        sandbox.run_ok("store", "-m", f"{n} {'y' * 30000}")
    hung = []
    for feed, verb in [("list", "restore -n"), ("list entries", "restore -n"), ("list", "restore"),
                       ("list", "release -n"), ("list entries", "release -n"), ("list archives", "delete -n"),
                       ("list", "release")]:
        result = piped(sandbox, feed, verb)
        if result is None:
            hung.append(f"{feed} | {verb}")
        else:
            assert result.returncode == 0, f"{feed} | {verb}: {result.stderr}"
    assert not hung, f"these pipes did not end: {hung}"
    assert not list(many.iterdir())
