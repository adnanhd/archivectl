"""The logical archive: store, list, restore, release and index across hosts."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from conftest import TOOL, Sandbox


def write(path: Path, text: str, age_days: float = 0) -> None:
    """TEXT into PATH, its mtime AGE_DAYS ago."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    moment = time.time() - age_days * 86400
    os.utime(path, (moment, moment))


def records(text: str) -> list[list[str]]:
    """The fields of each line of TEXT, a line ending at a newline alone, not at a C1 or other separator."""
    return [line.split("\t") for line in text.removesuffix("\n").split("\n")] if text else []


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def as_host(box: Sandbox, host: str, *args: str, cwd: Path | None = None, stdin: str | None = None,
            ok: bool = True):
    box.env["ARCHIVECTL_HOST"] = host
    return box.run_ok(*args, cwd=cwd, stdin=stdin) if ok else box.run(*args, cwd=cwd, stdin=stdin)


def second_host(box: Sandbox, name: str) -> Path:
    """A copy of src at another absolute path, sharing its repository."""
    other = box.root / name / "deep" / "src"
    other.parent.mkdir(parents=True)
    shutil.copytree(box.source, other, symlinks=True)
    return other


@pytest.fixture
def two_hosts(sandbox: Sandbox) -> tuple[Sandbox, Path]:
    """src stored by host ha; a copy at another path stored by hb, with d/f changed."""
    sandbox.initialise()
    write(sandbox.source / "d" / "f", "from ha\n", age_days=2)
    as_host(sandbox, "ha", "store")
    other = second_host(sandbox, "hb")
    write(other / "d" / "f", "from hb\n", age_days=1)
    as_host(sandbox, "hb", "store", cwd=other)
    return sandbox, other


def test_hosts_at_different_paths_store_one_tree(two_hosts: tuple[Sandbox, Path]) -> None:
    box, other = two_hosts
    rows = records(as_host(box, "ha", "list").stdout)
    paths = {row[0] for row in rows}
    assert "d/f" in paths and "a.txt" in paths
    assert not any(row[0].startswith("/") or "deep" in row[0] for row in rows)
    assert {row[1] for row in rows} == {"ha", "hb"}
    assert records(as_host(box, "hb", "list", cwd=other).stdout) != []


def test_list_prints_path_host_archive_mtime_size_sha_local(two_hosts: tuple[Sandbox, Path]) -> None:
    box, _ = two_hosts
    for row in records(as_host(box, "ha", "list").stdout):
        assert len(row) == 7 and row[6] in ("yes", "no") and len(row[5]) == 64
        assert row[2].split("_")[0].isdigit() and row[4].isdigit()


def test_a_collision_restores_the_other_host_as_name_dot_host(two_hosts: tuple[Sandbox, Path]) -> None:
    box, _ = two_hosts
    target = box.root / "out"
    as_host(box, "ha", "restore", "--to", str(target), "d/f")
    assert (target / "d" / "f").read_text() == "from hb\n"
    assert (target / "d" / "f.ha").read_text() == "from ha\n"


def test_list_reads_back_into_restore(two_hosts: tuple[Sandbox, Path]) -> None:
    box, _ = two_hosts
    target = box.root / "out"
    listing = as_host(box, "ha", "list").stdout
    as_host(box, "ha", "restore", "--to", str(target), stdin=listing)
    seen: set[str] = set()
    for row in records(listing):
        name = row[0] if row[0] not in seen else f"{row[0]}.{row[1]}"
        seen.add(row[0])
        assert sha(target / name) == row[5]


def test_list_reads_back_into_release(two_hosts: tuple[Sandbox, Path]) -> None:
    box, _ = two_hosts
    listing = as_host(box, "ha", "list", "a.txt").stdout
    as_host(box, "ha", "release", stdin=listing)
    assert not (box.source / "a.txt").exists()
    assert (box.source / "d" / "f").exists()


def test_within_keeps_only_recent_files(sandbox: Sandbox) -> None:
    sandbox.initialise()
    write(sandbox.source / "old", "old\n", age_days=40)
    write(sandbox.source / "new", "new\n", age_days=1)
    as_host(sandbox, "ha", "store")
    paths = {row[0] for row in records(as_host(sandbox, "ha", "list", "--within", "30d").stdout)}
    assert "new" in paths and "old" not in paths


def test_max_takes_the_newest_files_first(sandbox: Sandbox) -> None:
    sandbox.initialise()
    for age in range(1, 5):
        write(sandbox.source / "m" / f"f{age}", "x" * 1000, age_days=age)
    as_host(sandbox, "ha", "store")
    paths = [row[0] for row in records(as_host(sandbox, "ha", "list", "--max", "2500", "m").stdout)]
    assert sorted(paths) == ["m/f1", "m/f2"]


def test_release_never_deletes_a_changed_or_unindexed_file(two_hosts: tuple[Sandbox, Path]) -> None:
    box, _ = two_hosts
    write(box.source / "a.txt", "changed\n")
    write(box.source / "unindexed", "new\n")
    result = as_host(box, "ha", "release", "a.txt", "unindexed")
    assert (box.source / "a.txt").read_text() == "changed\n"
    assert (box.source / "unindexed").exists()
    assert result.stdout == ""


def test_release_deletes_a_file_whose_content_another_host_stored(two_hosts: tuple[Sandbox, Path]) -> None:
    box, _ = two_hosts
    write(box.source / "d" / "f", "from hb\n")
    as_host(box, "ha", "release", "d/f")
    assert not (box.source / "d" / "f").exists()


TWINS = (("6910e5404744", "1234e5678901"), ("100000000000", "0001e0000011"), ("012345678901", "12345678901"), ("1.0", "1"), ("+1", "1"))


@pytest.mark.parametrize(("one", "two"), TWINS)
def test_paths_that_read_as_one_number_are_two_paths(sandbox: Sandbox, one: str, two: str) -> None:
    """list, restore and release take two paths that are one number written two ways as two paths."""
    sandbox.initialise()
    write(sandbox.source / two, "two\n")
    as_host(sandbox, "ha", "store")
    lacking = as_host(sandbox, "ha", "list", one, ok=False)
    assert (lacking.returncode, lacking.stdout) == (1, "")
    write(sandbox.source / one, "one\n")
    as_host(sandbox, "ha", "store")
    assert [row[0] for row in records(as_host(sandbox, "ha", "list", one).stdout)] == [one]
    target = sandbox.root / "out"
    as_host(sandbox, "ha", "restore", "--to", str(target), one, two)
    assert [(target / one).read_text(), (target / two).read_text()] == ["one\n", "two\n"]
    write(target / one, "two\n")
    as_host(sandbox, "ha", "restore", "--to", str(target), one)
    assert (target / one).read_text() == "two\n"  # two's content is in no archive of one
    write(sandbox.source / one, "two\n")
    as_host(sandbox, "ha", "release", one)
    assert (sandbox.source / one).read_text() == "two\n"


@pytest.mark.parametrize(("one", "two"), [twin for twin in TWINS if twin[0][0] != "+"])  # a host name starts with a letter or digit
def test_hosts_that_read_as_one_number_are_two_hosts(sandbox: Sandbox, one: str, two: str) -> None:
    sandbox.initialise()
    for host in (one, two):
        write(sandbox.source / "f", f"{host}\n")
        as_host(sandbox, host, "store")
    assert {row[1] for row in records(as_host(sandbox, one, "list", "--host", one).stdout)} == {one}


@pytest.mark.parametrize("name", ["a\tb", "a\\b"])
def test_restore_and_release_find_an_entry_whose_path_holds_an_escape(sandbox: Sandbox, name: str) -> None:
    """A tab or a backslash in a name is \\t or \\\\ in the index; restore and release read that entry as it is written."""
    sandbox.initialise()
    write(sandbox.source / name, "one\n")
    as_host(sandbox, "ha", "store")
    write(sandbox.source / name, "two\n")
    as_host(sandbox, "ha", "store")
    target = sandbox.root / "out"
    write(target / name, "one\n")
    as_host(sandbox, "ha", "restore", "--to", str(target), name)
    assert (target / name).read_text() == "two\n"  # one's content is in an archive of the path, so the newest replaces it
    as_host(sandbox, "ha", "release", name)
    assert not (sandbox.source / name).exists()


@pytest.mark.parametrize(("name", "written"), [("a\tb", "a\\tb"), ("a\\b", "a\\\\b")])
def test_a_lacking_path_next_to_a_name_holding_an_escape_gets_that_name(sandbox: Sandbox, name: str,
                                                                        written: str) -> None:
    """The hint weighs a path and its neighbours as the index writes them, \\t or \\\\ as two characters."""
    sandbox.initialise()
    write(sandbox.source / name, "one\n")
    as_host(sandbox, "ha", "store")
    result = as_host(sandbox, "ha", "list", name + "x", ok=False)
    said = f"{TOOL.name}: the archive has no file at {written}x; did you mean {written}?\n"
    assert (result.returncode, result.stdout, result.stderr) == (1, "", said)


# A name, and the path field list prints for it in folder d: tierctl's escapes, \\ \t \n \r and \xNN for each other
# control byte; a dot, star, bracket and C1 character stay as they are
WRITTEN = [("a.b*c[d", "a.b*c[d"), ("a\\b", "a\\\\b"), ("a\tb", "a\\tb"), ("a\nb", "a\\nb"), ("a\rb", "a\\rb"),
           ("a\x01b\x7f", "a\\x01b\\x7f"), ("\x85", "\x85")]


@pytest.mark.parametrize(("name", "written"), WRITTEN)
def test_list_writes_a_path_as_tierctl_writes_a_field_and_restore_reads_it_back(sandbox: Sandbox, name: str,
                                                                                 written: str) -> None:
    sandbox.initialise()
    write(sandbox.source / "d" / name, "one\n")
    as_host(sandbox, "ha", "store")
    assert f"d/{written}" in [row[0] for row in records(as_host(sandbox, "ha", "list").stdout)]
    target = sandbox.root / "out"
    as_host(sandbox, "ha", "restore", "--to", str(target), stdin=f"d/{written}\n")
    assert (target / "d" / name).read_text() == "one\n"


def test_list_restore_and_release_say_a_path_they_lack_and_act_on_the_others(sandbox: Sandbox) -> None:
    sandbox.populate()
    listed = sandbox.run_ok("list", "a.txt").stdout
    before = sandbox.state()
    for args, says in [(["list", "nosuch"], "the archive has no file at nosuch"),
                       (["list", "a.tx"], "the archive has no file at a.tx; did you mean a.txt?"),
                       (["restore", "-n", "nosuch"], "the archive has no file at nosuch"),
                       (["release", "-n", "nosuch"], "the source has no file at nosuch")]:
        result = sandbox.run(*args)
        assert (result.returncode, result.stdout, result.stderr) == (1, "", f"{TOOL.name}: {says}\n"), args
    result = sandbox.run("list", "archivse")
    assert (result.returncode, result.stdout) == (2, "")
    assert result.stderr == f"{TOOL.name}: list: unknown kind 'archivse'; did you mean archives?\n"
    assert sandbox.state() == before
    near = f"{TOOL.name}: the archive has no file at plain/pp.txt; did you mean plain/p.txt?\n"
    result = sandbox.run("list", "plain/pp.txt", "a.txt")
    assert (result.returncode, result.stdout, result.stderr) == (1, listed, near)
    result = sandbox.run("release", "-n", "plain/pp.txt", "a.txt")
    assert result.returncode == 1
    assert f"{TOOL.name}: the source has no file at plain/pp.txt; did you mean plain/p.txt?\n" in result.stderr
    assert "would release a.txt" in result.stderr
    (sandbox.source / "a.txt").unlink()
    result = sandbox.run("restore", "plain/pp.txt", "a.txt")
    assert (result.returncode, result.stdout) == (1, "") and near in result.stderr
    assert (sandbox.source / "a.txt").read_text() == "outer\n"


def test_release_with_nothing_selected_does_nothing(two_hosts: tuple[Sandbox, Path]) -> None:
    box, _ = two_hosts
    as_host(box, "ha", "list")
    before = box.state()
    as_host(box, "ha", "release", stdin="")
    as_host(box, "ha", "release")
    assert box.state() == before


@pytest.mark.parametrize("args", [
    ("include", "-n", "d"), ("include", "-n", "../outside"), ("exclude", "-n", "d"), ("store", "-n"),
    ("restore", "-n"),
    ("restore", "-n", "--to", "elsewhere"), ("release", "-n", "a.txt"), ("release", "-n", "--max", "1"),
    ("index", "-n"), ("delete", "-n", "1"), ("change-passphrase", "-n"),
])
def test_dry_run_writes_nothing(two_hosts: tuple[Sandbox, Path], args: tuple[str, ...]) -> None:
    box, _ = two_hosts
    for path in (box.source / "a.txt", box.source / "d" / "f"):
        path.unlink()
    as_host(box, "ha", "list")
    before = box.state()
    as_host(box, "ha", *args, ok=False)
    assert box.state() == before


def test_init_dry_run_writes_nothing(sandbox: Sandbox) -> None:
    before = sandbox.state()
    sandbox.run_ok("init", "-n")
    assert sandbox.state() == before


def test_a_rebuilt_index_equals_the_cached_one(two_hosts: tuple[Sandbox, Path]) -> None:
    box, _ = two_hosts
    state = Path(box.env["XDG_STATE_HOME"]) / "archivectl"
    entries = as_host(box, "ha", "list", "entries").stdout

    def cache() -> dict[str, bytes]:
        return {str(p.relative_to(state)): p.read_bytes() for p in state.rglob("*.tsv")}

    cached = cache()
    assert cached and entries
    as_host(box, "ha", "index")
    assert cache() == cached
    shutil.rmtree(next(state.glob("*.index")))
    assert as_host(box, "ha", "list", "entries").stdout == entries
    assert cache() == cached


def test_include_and_exclude_edit_the_manifest_and_it_still_sources(sandbox: Sandbox) -> None:
    sandbox.initialise()
    write(sandbox.source / "keep" / "k", "k\n")
    write(sandbox.source / "keep" / "tmp" / "t", "t\n")
    as_host(sandbox, "ha", "include", "keep")
    as_host(sandbox, "ha", "exclude", "keep/tmp")
    script = 'source .archivectl && printf "%s\\n" "${INCLUDE[@]}" "--" "${EXCLUDE[@]}"'
    out = subprocess.run(["bash", "-c", script], cwd=sandbox.source, capture_output=True, text=True,
                         check=True).stdout
    assert out == "keep\n--\nkeep/tmp\n"
    as_host(sandbox, "ha", "store")
    paths = {row[0] for row in records(as_host(sandbox, "ha", "list").stdout)}
    assert paths == {"keep/k"}


def test_a_path_included_from_outside_is_stored_beside_the_source(sandbox: Sandbox) -> None:
    sandbox.initialise()
    outside = (sandbox.root / "outside").resolve()
    write(outside / "cipher", "c\n")
    write(outside / "skip" / "s", "s\n")
    as_host(sandbox, "ha", "include", "../outside")
    as_host(sandbox, "ha", "exclude", str(outside / "skip"))
    script = 'source .archivectl && printf "%s\\n" "${INCLUDE[@]}" "--" "${EXCLUDE[@]}"'
    out = subprocess.run(["bash", "-c", script], cwd=sandbox.source, capture_output=True, text=True,
                         check=True).stdout
    assert out == f"{outside}\n--\n{outside / 'skip'}\n"
    assert "outside/cipher" in as_host(sandbox, "ha", "store", "-n").stderr
    assert sandbox.run_ok("list", "archives").stdout == ""
    as_host(sandbox, "ha", "store")
    stored = str(outside).lstrip("/")
    paths = {row[0] for row in records(as_host(sandbox, "ha", "list").stdout)}
    assert {f"{stored}/cipher", "a.txt", "inner/b.txt"} <= paths
    assert not any(path.startswith(f"{stored}/skip") for path in paths)


def test_filter_lines_select_this_hosts_view(two_hosts: tuple[Sandbox, Path]) -> None:
    box, _ = two_hosts
    with (box.source / ".archivectl").open("a") as config:
        config.write("FILTER+=('ha path=d')\n")
    as_host(box, "ha", "release")
    assert not (box.source / "a.txt").exists()
    assert (box.source / "d" / "f").exists()


def test_the_hidden_create_does_what_store_does(sandbox: Sandbox) -> None:
    sandbox.initialise()
    first = as_host(sandbox, "ha", "store").stdout
    second = as_host(sandbox, "ha", "create").stdout
    assert int(second.split("\t")[0]) == int(first.split("\t")[0]) + 1
    assert "create" not in sandbox.run_ok("--help").stdout.split()
    archives = records(sandbox.run_ok("list", "archives").stdout)
    assert len(archives) == 2


@settings(max_examples=6)
@given(ages=st.lists(st.integers(0, 400), min_size=1, max_size=5), cut=st.integers(1, 399),
       changed=st.sets(st.integers(0, 4)))
def test_list_older_reads_back_into_release(ages: list[int], cut: int, changed: set[int]) -> None:
    with Sandbox() as box:
        box.initialise()
        for i, age in enumerate(ages):
            write(box.source / "o" / f"f{i}", f"{i}\n", age_days=age + 0.5)
        as_host(box, "ha", "store")
        listing = as_host(box, "ha", "list", "--older", f"{cut}d", "o").stdout
        old = {f"o/f{i}" for i, age in enumerate(ages) if age >= cut}
        assert {row[0] for row in records(listing)} == old
        for i in changed & set(range(len(ages))):
            write(box.source / "o" / f"f{i}", "changed\n", age_days=ages[i] + 0.5)
        before = box.state()
        assert as_host(box, "ha", "release", "-n", stdin=listing).stdout == ""
        assert box.state() == before
        as_host(box, "ha", "release", stdin=listing)
        for i in range(len(ages)):
            path = f"o/f{i}"
            gone = path in old and i not in changed
            assert (box.source / path).exists() != gone


def test_store_within_leaves_older_files_out(sandbox: Sandbox) -> None:
    sandbox.initialise()
    with (sandbox.source / ".archivectl").open("a") as config:
        config.write("STORE_WITHIN=30\n")
    write(sandbox.source / "old", "old\n", age_days=40)
    write(sandbox.source / "new", "new\n", age_days=1)
    as_host(sandbox, "ha", "store")
    paths = {row[0] for row in records(as_host(sandbox, "ha", "list").stdout)}
    assert "new" in paths and "old" not in paths


def test_prune_dry_run_keeps_every_archive(sandbox: Sandbox) -> None:
    sandbox.initialise()
    as_host(sandbox, "ha", "store")
    before = as_host(sandbox, "ha", "list", "archives").stdout
    result = as_host(sandbox, "ha", "prune", "-n", "--keep-within", "1d")
    assert "keep-within 1d" in result.stderr
    assert as_host(sandbox, "ha", "list", "archives").stdout == before
