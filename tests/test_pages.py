"""The man and HTML pages are what pandoc makes from docs/archivectl.rst and docs/archivectl.5.rst, docs/man.lua
setting the man page's lists compactly; `make docs` writes them."""

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
# source, man page, site page
PAGES = [("docs/archivectl.rst", "man/archivectl.1", "site/archivectl/index.html"),
         ("docs/archivectl.5.rst", "man/archivectl.5", "site/archivectl/archivectl.5.html")]


def pandoc(source: str, *args: str) -> str:
    """The RST SOURCE as pandoc writes it with ARGS; a warning fails."""
    done = subprocess.run(["pandoc", "-f", "rst", "-s", *args], input=source, capture_output=True, text=True)
    assert done.returncode == 0 and not done.stderr, done.stderr
    return done.stdout


@pytest.mark.parametrize("rst, man, site", PAGES)
def test_the_committed_pages_are_the_ones_pandoc_makes_from_the_rst(rst: str, man: str, site: str) -> None:
    source = (REPO / rst).read_text()
    made = {man: pandoc(source, "-t", "man", "-V", "pandoc-version=", "--lua-filter", str(REPO / "docs/man.lua")),
            site: pandoc(source, "-t", "html5", "--template", str(REPO / "docs/template.html"),
                         "--shift-heading-level-by=1")}
    for rel, wanted in made.items():
        if os.environ.get("ARCHIVECTL_WRITE_DOCS"):
            (REPO / rel).parent.mkdir(parents=True, exist_ok=True)
            (REPO / rel).write_text(wanted)
        assert (REPO / rel).read_text() == wanted, f"{rel} is not what pandoc makes from {rst}; run make docs"
