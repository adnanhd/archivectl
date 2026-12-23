:title: archivectl
:section: 1
:footer: archivectl 0.4.1
:header: General Commands Manual

.. |lq| unicode:: U+201C
.. |rq| unicode:: U+201D

.. SYNOPSIS, COMMANDS and COMMON OPTIONS between the generated marks: make docs writes them from the source

NAME
====

archivectl - one Borg repository as one logical archive shared by several hosts

SYNOPSIS
========

.. @generated synopsis

**archivectl** [**-C** *<dir>*] [**-h**] [**-V**] *COMMAND* [*ARG* ...]

.. @end synopsis

DESCRIPTION
===========

**archivectl** keeps one encrypted Borg repository as one logical archive that several hosts store into, each keeping
only a filtered view of it on its disk.
**init** makes a directory a source; **include** and **exclude** edit the paths of its manifest, *.archivectl*;
**store** archives what the manifest includes, from inside the source, so that every host stores the same relative
paths whatever its home directory, and records the host in the archive's comment **host=**\ *<host>*; a path included
from outside the source is stored by its absolute path.

The index holds every regular file of every archive: path, archive, host, mtime, size and SHA-256, from **borg list
--json-lines**; it is cached under *$XDG_STATE_HOME* and rebuilt from the repository when an archive is missing from
it, or by **index**.
The logical archive is the newest entry of each path for each host; **list** prints it, **restore** extracts from it,
and **release** deletes the local files it holds, each only when its SHA-256 equals an index entry.
In a tierctl source, a folder named *tierctl-<tier>*, **list entries** and **restore** take the ids of
*$XDG_DATA_HOME/tierctl/backup/<tier>.manifest*, each object as the archive it names holds it.

Records go to standard output, one per line, tab-separated, the id first; messages to standard error.
Every writing command takes **-n** to only report what it would do; run it in the source or below, or name that with
**-C**.
A file released here stays in the logical archive only while an archive holding it is kept, so deleting archives can
drop it.

EXAMPLES
========

::

    archivectl init --repo ssh://host.example/srv/borg/papers
    archivectl include notes papers && archivectl exclude papers/tmp
    archivectl store
    archivectl list --within 30d | archivectl restore -n
    archivectl restore --host host1 --max 1G
    archivectl release -n
    archivectl list --older 180d | archivectl release -n
    archivectl list archives --older 90 | archivectl delete -n

COMMANDS
========

.. @generated commands

.. _init:

archivectl init [-n] [--repo <url>] [--no-pass] [--store-passphrase] [<path>]
-----------------------------------------------------------------------------

Make ``<path>``, or the current directory, a backup source with an encrypted Borg repository under
``$BORG_BACKUP_ROOT``, or at ``<url>``, and keep its passphrase in pass. initialise is an alias.

**-n**, **--dry-run**
   Report what would be written and write nothing.

**--repo** *<url>*
   The repository at ``<url>``, ``ssh://`` or ``user@host:path``.

**--no-pass**
   Keep the passphrase out of pass.

**--store-passphrase**
   Keep the passphrase of an older source in pass.

.. _include:

archivectl include [-n] <path>...
---------------------------------

Add each ``<path>`` to the ``INCLUDE`` array of the manifest, ``.archivectl``, and drop it from its ``EXCLUDE`` array.
Only the manifest is read or written. A path inside the source narrows what store archives to the included paths; one
outside it is written absolute and stored beside the source.

**-n**, **--dry-run**
   Report what would be written and write nothing.

.. _exclude:

archivectl exclude [-n] <path>...
---------------------------------

Add each ``<path>`` to the ``EXCLUDE`` array of the manifest, ``.archivectl``, and drop it from its ``INCLUDE`` array.
Only the manifest is read or written. A path outside the source is written absolute.

**-n**, **--dry-run**
   Report what would be written and write nothing.

.. _store:

archivectl store [-n] [--stats] [-m <text>] [--human-readable]
--------------------------------------------------------------

Store what the manifest includes, less what it excludes, as a new archive of this host, and print its record. borg
runs in the source, so every host stores the same relative paths; a path included from outside the source is stored by
its absolute path, less the leading ``/``, whole but for the ``EXCLUDE`` paths, as ``.archivectlignore`` is the
source's. With ``STORE_WITHIN`` set in the config, only files changed within that many days are stored (find
``-mtime``), and ``.archivectlignore`` is not read.

**-n**, **--dry-run**
   List on standard error what would be stored.

**--stats**
   Also print the statistics borg gives.

**-m**, **--message** *<text>*
   Keep ``<text>`` in the comment, after ``host=<host>``.

**--human-readable**
   Sizes in IEC units in a pipe too, as 822G.

.. _list:

archivectl list [--human-readable] [--host <h>] [--within <days>d] [--older <days>d] [--max <size>] [<path>...]
---------------------------------------------------------------------------------------------------------------

| **archivectl list archives** [**--human-readable**] [**--older** *N*] [**--newer** *N*] [**--first** *N*] [**--last** *N*] [**--except-last** *N*]
| **archivectl list archives** **--cached**
| **archivectl list entries** [**--human-readable**] [*<id>*...]
| **archivectl list config**

One record per file of the logical archive, the newest each host stored: path, host, archive, mtime, size, sha256, and
yes when the file here has that content, else no. Content one host has twice is shown once. With no filter, this
host's ``FILTER`` rules select, else every file.

archives prints one record per archive, oldest first: number, date, size, files, the size deleting it frees, and its
comment. entries prints the index: path, archive, host, mtime, size, sha256; with ids, in a tierctl source, their
objects' files. config prints one record per directory archivectl keeps: config, data (the default backup root), state
(logs, archive numbers, the index) and cache (what list archives ``--cached`` prints), its path, and env, sdmr (cache
only), xdg or default for its source, then ``HUMAN_READABLE``, its value and source.

**--host** *<h>*
   Only the files host ``<h>`` stored.

**--within** *<days>*\ d
   Only the files changed in the last ``<days>`` days.

**--older** *<days>*\ d
   Only the files unchanged in the last ``<days>`` days.

**--max** *<size>*
   Only the newest files, by mtime, up to ``<size>``, as 1G.

**--human-readable**
   Sizes in IEC units in a pipe too, as 822G.

**--older** *N*
   Only the archives older than N days.

**--newer** *N*
   Only the archives newer than N days.

**--first** *N*
   Then only the oldest N.

**--last** *N*
   Then only the newest N.

**--except-last** *N*
   Then all but the newest N.

**--cached**
   Only number and date, from the cache, without borg.

.. _restore:

archivectl restore [-n] [--to <dir>] [--host <h>] [--within <days>d] [--older <days>d] [--max <size>] [<path>...]
-----------------------------------------------------------------------------------------------------------------

Extract the newest version of each file the filters select, whichever host stored it, into the source, or the paths
given or piped in, as list prints them. With no filter, this host's ``FILTER`` rules select. A path two hosts stored
with different content is written twice, the newest at its name and the other at ``<name>.<host>``; a file here whose
content the index does not hold is kept and not overwritten. In a tierctl source, a ``<path>`` that is a tierctl id
restores its objects.

**-n**, **--dry-run**
   Report what would be extracted and write nothing.

**--to** *<dir>*
   Extract into ``<dir>`` instead.

**--host** *<h>*
   Only the files host ``<h>`` stored.

**--within** *<days>*\ d
   Only the files changed in the last ``<days>`` days.

**--older** *<days>*\ d
   Only the files unchanged in the last ``<days>`` days.

**--max** *<size>*
   Only the newest files, by mtime, up to ``<size>``, as 1G.

.. _release:

archivectl release [-n] [--host <h>] [--within <days>d] [--older <days>d] [--max <size>] [<path>...]
----------------------------------------------------------------------------------------------------

Delete the files here at or below the paths given or piped in, as list prints them, or with none, the files the
``FILTER`` rules of this host leave out; with filter options, those they leave out. A file is deleted only when its
SHA-256 equals one the index holds for its path; any other is kept. With neither paths nor filters nor ``FILTER``
rules it does nothing.

**-n**, **--dry-run**
   Report what would be deleted and delete nothing.

**--host** *<h>*
   Keep the files host ``<h>`` stored, release the rest.

**--within** *<days>*\ d
   Keep the files changed in the last ``<days>`` days.

**--older** *<days>*\ d
   Keep the files unchanged in the last ``<days>`` days.

**--max** *<size>*
   Keep the newest files, by mtime, up to ``<size>``, as 1G.

.. _index:

archivectl index [-n]
---------------------

Drop the cached index of the repository and build it again from borg list; it prints nothing. list entries prints it.

**-n**, **--dry-run**
   Report what would be rebuilt and write nothing.

.. _status:

archivectl status [--human-readable]
------------------------------------

Print one record of the backup source here: source, repository, number of archives, number and date of the newest, and
the bytes it takes.

**--human-readable**
   Sizes in IEC units in a pipe too, as 822G.

.. _delete:

archivectl delete [-n] [<id>...]
--------------------------------

Delete the archives given by number or name, or else those whose ids begin the lines on standard input, as list
archives prints them. Ids and piped input together are refused. borg compact frees the space.

**-n**, **--dry-run**
   Report what would be deleted and delete nothing.

.. _prune:

archivectl prune [-n] [--keep-within <i>]
-----------------------------------------

Delete the archives older than ``<i>``; borg compact frees the space.

**-n**, **--dry-run**
   List what borg would prune and delete nothing.

**--keep-within** *<i>*
   A borg interval, as 30d; else ``KEEP_WITHIN``, else 10y.

.. _check:

archivectl check [-n] [--max-duration <seconds>]
------------------------------------------------

Check the repository with borg check; the status is borg's.

**-n**, **--dry-run**
   Print the borg command and run nothing.

**--max-duration** *<seconds>*
   Check only the repository, for at most that long; the next run goes on from where this one stopped.

.. _export-key:

archivectl export-key [--paper]
-------------------------------

Print the key of the source's repository, for a copy kept away from it.

**--paper**
   The form borg gives for typing the key back by hand.

.. _change-passphrase:

archivectl change-passphrase [-n]
---------------------------------

Give the repository a new passphrase, typed twice or ``BORG_NEW_PASSPHRASE``, in the pass entry the configuration
reads too.

**-n**, **--dry-run**
   Report what would change and change nothing.

.. @end commands

COMMON OPTIONS
==============

.. @generated options

**-C** *<dir>*
   Run in ``<dir>``.

**-h**, **--help**
   Print this help.

**-V**, **--version**
   Print the version.

.. @end options

EXIT STATUS
===========

**0**
   Success, also when there was nothing to do.

**1**
   An error: no backup source here, a passphrase needed with no terminal to ask on, or a wrong one; or a path or id
   given that names nothing, said with the nearest one while the others still act.

**2**
   A wrong invocation: an unknown command, option or kind of list, a missing value or id, or ids given and piped in
   together; a misspelt one is named with the nearest spelling.

**3**
   The *.archivectl* lacks a variable the command needs, or sets one or has a **FILTER** word that **archivectl**\ (5)
   does not name; the nearest one is named.

Any other status is borg's.
In **store**, borg's warnings, 1 and 100 to 127, keep the archive without the files borg could not read, which it
names, and the status is 0.

ENVIRONMENT
===========

**BORG_BACKUP_ROOT**
   Where **init** puts repositories, here or on another host; default that of *<config dir>/config*, else the data
   dir.
   The keys of that file are listed by **list config** and on the Configuration page of the documentation.

**BORG_PASSPHRASE**, **BORG_PASSCOMMAND**
   The passphrase, or a command that prints it; without either, here or in *.archivectl*, a command asks for it once.

**BORG_RSH**
   What borg runs instead of ssh; **init** keeps it in *.archivectl*.

**XDG_STATE_HOME**
   Logs, archive numbers and the index; default *~/.local/state*.

**SDMR_CACHE_HOME**
   The base of every SDM&R tool's cache folder, an absolute path: the cache directory is *$SDMR_CACHE_HOME/archivectl*
   unless **ARCHIVECTL_CACHE_DIR** names it, and a relative value is ignored; **list config** gives it the origin sdmr.

**ARCHIVECTL_HOST**
   This host's name in archives and filters; default **hostname -s**.

FILES
=====

*.archivectl*
   The configuration of a backup source, in its directory; see **archivectl**\ (5).

*$BORG_BACKUP_ROOT/<name>/*
   The repository of a source, its archives named *<N>_<YYYY-MM-DD_HHMMSS>*, the host in the comment.
   *<name>* is the source's path with its leading **/** left out and every other one written **__**, so */srv/data/test*
   is kept in *srv__data__test*.

*$XDG_STATE_HOME/archivectl/<name>.log*, *$XDG_STATE_HOME/archivectl/<repo>.sequence*
   What every writing command did, readable by you only, and the last number in the repository, <repo> written as
   <name> is.

*$XDG_STATE_HOME/archivectl/<repo>.index/<archive>.tsv*
   The index entries of an archive; removing them is always safe.

*$SDMR_CACHE_HOME/archivectl/<repo>.tsv*, *$XDG_CACHE_HOME/archivectl/<repo>.tsv*
   The number and date of each archive, which **list archives --cached** prints and the completions offer; the first of
   the two variables that is set gives the folder.

*$PASSWORD_STORE_DIR/archivectl/<name>.gpg*
   The passphrase of a repository, as **pass show archivectl/<name>** prints it; **PASSWORD_STORE_DIR** defaults to
   *~/.password-store*.

SEE ALSO
========

**archivectl**\ (5), **borg**\ (1), **pass**\ (1), **snapshotctl**\ (1)
