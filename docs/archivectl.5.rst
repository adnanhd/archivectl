:title: archivectl
:section: 5
:footer: archivectl 0.0.0
:header: File Formats Manual

.. |lq| unicode:: U+201C
.. |rq| unicode:: U+201D

.. Written by hand from lib/common.sh (require_config, ignore_pattern, build_exclude_params) and libexec/archivectl/*.sh;
   keep it in step with them.

NAME
====

.archivectl, .archivectlignore - backup source configuration and ignore file for archivectl

SYNOPSIS
========

| *<directory>/.archivectl*
| *<directory>/.archivectlignore*

DESCRIPTION
===========

**archivectl init** writes *.archivectl* into the directory it is to back up.
Every other command of **archivectl**\ (1) finds the nearest one in the current directory or its parents, changes into
the directory that holds it, and reads it with the shell's **source** builtin: the file is a bash script, run with the
user's rights.
A line that sets a variable other than the ones below ends the command with status 3 and names the nearest of them.

These variables are read:

**BORG_REPO**
   The Borg repository, a local path or an **ssh://** or scp-style URL.
   Required by every command but **init**, which sets it to *$BORG_BACKUP_ROOT/<name>* or the location **--repo**
   gives.

**BORG_PASSCOMMAND**
   The command that prints the passphrase, **pass show archivectl/<name>** as **init** writes it when it keeps the
   passphrase in **pass**\ (1); every command exports it for its borg calls.

**BORG_RSH**
   The command borg reaches another host with, exported for borg when set; **init** writes the one set in its
   environment for a repository on another host.

**SOURCE_DIR**
   What **store** archives, **restore** extracts into and **release** deletes from, relative to the directory of the
   file.
   Required by those; **init** sets it to **./**.

**KEEP_WITHIN**
   The borg interval, as **10y**, **6m** or **30d**, past which **prune** deletes an archive when given no
   **--keep-within**; default **10y**.

**STORE_WITHIN**
   A number of days: when set, **store** stores only the files changed within that many days, as **find -mtime**
   finds them, and does not read *.archivectlignore*.
   It refuses a changed file whose name holds a carriage return, which borg would read as a newline.

When no directory at or above the current one holds the file, the command ends with status 1; a file that leaves a
required variable empty ends it with status 3.
**init** writes every value quoted for the shell (**printf %q**), so that a **$**, a backquote or a space in a path
stays part of it.

MANIFEST
========

Three arrays of the file make the manifest.

**INCLUDE**
   The paths, relative to the source, **store** archives, one line **INCLUDE+=(<path>)** each, as **archivectl
   include** writes it; with none, the whole source.
   A path outside the source is written absolute and archived beside the source, by its absolute path less the leading
   **/**, whole but for the **EXCLUDE** paths: the ignore file is the source's.

**EXCLUDE**
   The paths **store** leaves out, **EXCLUDE+=(<path>)** each, as **archivectl exclude** writes it; one outside the
   source is written absolute.

**FILTER**
   The view each host keeps, one line **FILTER+=('<host> path=<path> within=<days>d max=<size>')** per rule, every
   part after the host optional and **path=** given any number of times; any other word ends the command with status 3
   and names the nearest.
   A file is in a host's view when one of its rules selects it; **list** and **restore** select by them when given no
   filter, and **release** deletes what they leave out.

The lines are plain bash, so that the file stays one any shell can source.

IGNORE FILE
===========

*.archivectlignore* beside *.archivectl* lists what **store** leaves out, one pattern a line, read as **gitignore**\ (5)
reads it: a blank line or one starting with **#** is skipped; a name with no **/** matches at any depth; a pattern with
a **/** at the start or inside matches from the source's top; a trailing **/** is dropped.
A line starting with a borg pattern style (**sh:**, **fm:**, **re:**, **pp:**, **pf:**) goes to borg as it is.
Without the file the patterns are **.cache**, **tmp** and **\_\_pycache\_\_**.
**store** and **restore** leave both files out.

EXAMPLES
========

::

    # Backup repository configuration for /srv/data/papers
    SOURCE_DIR=./
    BORG_REPO=/srv/borg/srv__data__papers
    BORG_PASSCOMMAND=pass\ show\ \'archivectl/srv__data__papers\'
    INCLUDE+=(notes)
    INCLUDE+=(papers)
    EXCLUDE+=(papers/tmp)
    FILTER+=('host1 path=papers within=30d max=1G')
    FILTER+=('host2')

::

    # .archivectlignore
    .cache
    node_modules
    *.log
    /build/

SEE ALSO
========

**archivectl**\ (1), **borg**\ (1), **pass**\ (1)
