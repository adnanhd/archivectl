PROG := archivectl

PREFIX ?= $(HOME)/.local
BINDIR ?= $(PREFIX)/bin
LIBDIR ?= $(PREFIX)/lib/$(PROG)
BASH_COMPLETIONS_DIR ?= $(PREFIX)/share/bash-completion/completions
FISH_COMPLETIONS_DIR ?= $(PREFIX)/share/fish/vendor_completions.d
ZSH_COMPLETIONS_DIR ?= $(PREFIX)/share/zsh/site-functions
MAN1DIR ?= $(PREFIX)/share/man/man1
MAN5DIR ?= $(PREFIX)/share/man/man5
# The recipes read these paths from the environment, so a path is never part of a command's text
export DESTDIR PREFIX BINDIR LIBDIR BASH_COMPLETIONS_DIR FISH_COMPLETIONS_DIR ZSH_COMPLETIONS_DIR MAN1DIR MAN5DIR
# An awk function: S in single quotes, as sh and bash read it back
QUOTED = function quoted(s, n, p, i, o) { n = split(s, p, "\047"); o = p[1]; for (i = 2; i <= n; i++) o = o "\047\\\047\047" p[i]; return "\047" o "\047" }

install: $(PROG)
	install -d "$$DESTDIR$$BINDIR" "$$DESTDIR$$LIBDIR"
	version=$$(./$(PROG) -V | cut -d' ' -f2-) && \
	VERSION=$$version awk '$(QUOTED) /^INSTALLED_MODULE_DIR=/ { $$0 = "INSTALLED_MODULE_DIR=" quoted(ENVIRON["LIBDIR"]) } \
	    /^INSTALLED_VERSION=/ { $$0 = "INSTALLED_VERSION=" quoted(ENVIRON["VERSION"]) } 1' $(PROG) >"$$DESTDIR$$BINDIR/.$(PROG).new"
	chmod 755 "$$DESTDIR$$BINDIR/.$(PROG).new"
	mv -f "$$DESTDIR$$BINDIR/.$(PROG).new" "$$DESTDIR$$BINDIR/$(PROG)"
	install -m644 lib/common.sh libexec/logical.sh libexec/$(PROG)/*.sh "$$DESTDIR$$LIBDIR"
	install -Dm644 completions/bash/$(PROG).bash "$$DESTDIR$$BASH_COMPLETIONS_DIR/$(PROG)"
	install -Dm644 completions/fish/$(PROG).fish "$$DESTDIR$$FISH_COMPLETIONS_DIR/$(PROG).fish"
	install -Dm644 completions/zsh/_$(PROG) "$$DESTDIR$$ZSH_COMPLETIONS_DIR/_$(PROG)"
	install -Dm644 man/$(PROG).1 "$$DESTDIR$$MAN1DIR/$(PROG).1"
	install -Dm644 man/$(PROG).5 "$$DESTDIR$$MAN5DIR/$(PROG).5"

uninstall:
	rm -f "$$DESTDIR$$BINDIR/$(PROG)"
	rm -rf "$$DESTDIR$$LIBDIR"
	rm -f "$$DESTDIR$$BASH_COMPLETIONS_DIR/$(PROG)"
	rm -f "$$DESTDIR$$FISH_COMPLETIONS_DIR/$(PROG).fish"
	rm -f "$$DESTDIR$$ZSH_COMPLETIONS_DIR/_$(PROG)"
	rm -f "$$DESTDIR$$MAN1DIR/$(PROG).1"
	rm -f "$$DESTDIR$$MAN5DIR/$(PROG).5"

test:
	python3 -m pytest tests

# The generated parts of docs/archivectl.rst from the source, then the man pages and the site from the rst
docs:
	python3 scripts/gen-docs.py
	ARCHIVECTL_WRITE_DOCS=1 python3 -m pytest -q tests/test_pages.py

.PHONY: install uninstall test docs
