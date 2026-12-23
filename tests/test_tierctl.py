"""A tierctl source, a folder named tierctl-<tier>: list entries and restore take the ids of tierctl's backup
manifests and act on each object of an id as the archive the manifest names holds it."""
from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from conftest import TOOL, Sandbox

HEADER = "id\taddress\tsha256\tarchive\ttime\n"


def esc(text: str) -> str:
    """TEXT as tierctl writes a record field: \\\\ \\t \\n \\r, \\xNN for each other control byte."""
    out = []
    for c in text:
        if c in "\\\t\n\r":
            out.append({"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"}[c])
        elif ord(c) < 32 or ord(c) == 127:
            out.append(f"\\x{ord(c):02x}")
        else:
            out.append(c)
    return "".join(out)


def records(text: str) -> list[list[str]]:
    return [line.split("\t") for line in text.removesuffix("\n").split("\n")] if text else []


class Tiered:
    """src stored twice, d/f changed between, and the tierctl source sources/tierctl-results of src with its
    absolute SOURCE_DIR; MANIFEST is the backup manifest of tier results in tierctl's data directory."""

    def __init__(self, box: Sandbox) -> None:
        self.box = box
        box.env.pop("TIERCTL_DATA_DIR", None)
        box.env["ARCHIVECTL_HOST"] = "ha"
        box.initialise()
        (box.source / "d").mkdir()
        (box.source / "d" / "f").write_text("one\n")
        box.run_ok("store")
        (box.source / "d" / "f").write_text("two\n")
        (box.source / "e.txt").write_text("e\n")
        box.run_ok("store")
        self.dir = box.root / "sources" / "tierctl-results"
        self.dir.mkdir(parents=True)
        (self.dir / ".archivectl").write_text(f"SOURCE_DIR = \"{box.source}\"\nBORG_REPO = \"{box.repository()}\"\n")
        self.manifest = box.root / "home" / ".local" / "share" / "tierctl" / "backup" / "results.manifest"
        self.manifest.parent.mkdir(parents=True)

    def record(self, *rows: tuple[str, str, int]) -> None:
        """The manifest with one row per (id, address, archive number)."""
        self.manifest.write_text(HEADER + "".join(f"{esc(i)}\t{a}\t{'0' * 64}\t{n}\t2026-12-22T00:00:00Z\n"
                                                  for i, a, n in rows))

    def run(self, *args: str, stdin: str | None = None, ok: bool = True):
        return (self.box.run_ok if ok else self.box.run)("-C", str(self.dir), *args, stdin=stdin)


@pytest.fixture
def tiered(sandbox: Sandbox) -> Tiered:
    return Tiered(sandbox)


@pytest.fixture(scope="module")
def shared() -> Iterator[Tiered]:
    """One tierctl source for the tests that only read."""
    with Sandbox() as box:
        yield Tiered(box)


def test_list_entries_of_an_id_are_the_files_of_its_objects_in_the_archive_its_manifest_names(
        tiered: Tiered) -> None:
    tiered.record(("run-1", "results/d", 1), ("run-2", "results/d", 2), ("run-2", "results/e.txt", 2),
                  ("other", "reports/d", 1))
    every = records(tiered.run("list", "entries").stdout)
    assert tiered.run("list", "entries", "run-1").stdout.splitlines() == [
        "\t".join(row) for row in every if row[0] == "d/f" and row[1].startswith("1_")]
    two = records(tiered.run("list", "entries", "run-2", "run-1").stdout)
    assert sorted(row[0] for row in two) == ["d/f", "d/f", "e.txt"]
    assert {row[1].split("_")[0] for row in two if row[0] == "d/f"} == {"1", "2"}
    assert hashlib.sha256(b"one\n").hexdigest() in [row[5] for row in two]


def test_restore_of_an_id_puts_back_its_version_into_the_absolute_source_and_reads_ids_piped_in(
        tiered: Tiered) -> None:
    tiered.record(("run-1", "results/d", 1))
    target = tiered.box.source / "d" / "f"
    target.unlink()
    result = tiered.run("restore", "-n", "run-1")
    assert result.stdout == "" and "would restore d/f from archive 1_" in result.stderr
    assert not target.exists()
    tiered.run("restore", "run-1")
    assert target.read_text() == "one\n"
    target.unlink()
    tiered.run("restore", stdin="run-1\tid of a list items record\n")
    assert target.read_text() == "one\n"
    # a word no manifest records is a path, restored at its newest version
    tiered.run("restore", stdin="d/f\n")
    assert target.read_text() == "two\n"


def test_list_entries_reads_back_into_restore(tiered: Tiered) -> None:
    tiered.record(("run-1", "results/d", 1))
    listed = tiered.run("list", "entries", "run-1").stdout
    out = tiered.box.root / "out"
    tiered.run("restore", "--to", str(out), stdin=listed)
    assert (out / "d" / "f").read_text() == "two\n"


def test_an_id_no_manifest_records_is_said_with_the_nearest_and_the_others_listed(shared: Tiered) -> None:
    shared.record(("run-1", "results/d", 1))
    listed = shared.run("list", "entries", "run-1").stdout
    result = shared.run("list", "entries", "run-2", "run-1", ok=False)
    assert (result.returncode, result.stdout) == (1, listed)
    assert result.stderr == (f"{TOOL.name}: list entries: no object of id run-2 in the tierctl manifests of "
                             f"results; did you mean run-1?\n")


def test_an_object_its_archive_lacks_is_said(shared: Tiered) -> None:
    shared.record(("run-1", "results/d", 1), ("gone", "results/d", 7))
    for args in (["list", "entries", "gone", "run-1"], ["restore", "-n", "gone"]):
        result = shared.run(*args, ok=False)
        assert result.returncode == 1, args
        assert f"{TOOL.name}: gone: archive 7, which its manifest names, holds no file at d\n" in result.stderr


def test_a_source_not_named_for_tierctl_takes_no_ids(shared: Tiered) -> None:
    shared.record(("run-1", "results/d", 1))
    result = shared.box.run("list", "entries", "run-1")
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr.endswith("is no tierctl source, a folder named tierctl-<tier>\n")
    result = shared.box.run("restore", "-n", "run-1")
    assert (result.returncode, result.stderr) == (1, f"{TOOL.name}: the archive has no file at run-1\n")


def test_a_file_that_is_no_manifest_is_said_and_left_out(shared: Tiered) -> None:
    shared.record(("run-1", "results/d", 1))
    stray = shared.manifest.parent / "notes.manifest"
    stray.write_text("path\tkind\nrun-1\tx\n")
    try:
        result = shared.run("list", "entries", "run-1")
        assert len(records(result.stdout)) == 1 and f"{stray}: no tierctl backup manifest" in result.stderr
    finally:
        stray.unlink()


@pytest.mark.parametrize("args", [("restore", "-n", "run-1"), ("restore", "-n", "--to", "elsewhere", "run-1"),
                                  ("list", "entries", "run-1")])
def test_dry_run_and_list_entries_of_an_id_write_nothing(tiered: Tiered, args: tuple[str, ...]) -> None:
    tiered.record(("run-1", "results/d", 1))
    (tiered.box.source / "d" / "f").unlink()
    tiered.run("list", "entries")
    before = tiered.box.state()
    tiered.run(*args)
    assert tiered.box.state() == before


@settings(max_examples=12)
@given(name=st.text(st.characters(blacklist_categories=("Cs",), blacklist_characters="\0"), min_size=1,
                    max_size=12).filter(lambda s: not s.startswith("-") and s.strip(" ")))
def test_an_id_given_or_piped_in_as_tierctl_writes_it_names_its_object(shared: Tiered, name: str) -> None:
    shared.record((name, "results/e.txt", 2), ("run-1", "results/d", 1))
    given_ = records(shared.run("list", "entries", name).stdout)
    assert [row[0] for row in given_] == ["e.txt"] and given_[0][1].startswith("2_")
    result = shared.run("restore", "-n", "--to", str(shared.box.root / "none"), stdin=f"{esc(name)}\tx\n")
    assert "would restore e.txt from archive 2_" in result.stderr
