# archivectl list: one record per file of the logical archive, or per archive

show_help() {
    cat <<'HELP'
Usage:
  archivectl list [--host <h>] [--within <days>d] [--older <days>d] [--max <size>] [<path>...]
  archivectl list archives [--human-readable] [--older N] [--newer N] [--first N] [--last N] [--except-last N]
  archivectl list archives --cached
  archivectl list entries
  archivectl list config

One record per file of the logical archive, the newest each host stored:
path, host, archive, mtime, size, sha256, and yes when the file here has
that content, else no. Content one host has twice is shown once. With no
filter, the FILTER lines of this host select, or else every file.
archives prints one record per archive, oldest first: number, date,
size, files, the size deleting it frees, and its comment; with --cached
only number and date, from the cache, running no borg. entries prints
the index: path, archive, host, mtime, size, sha256. config prints one
record per directory archivectl keeps: config, data (the default backup
root), state (logs, archive numbers, the index) and cache (what list
archives --cached prints), its path, and env, xdg or default for where
the path came from.

Options:
  --host <h>        Only the files host <h> stored.
  --within <days>d  Only the files changed in the last <days> days.
  --older <days>d   Only the files unchanged in the last <days> days.
  --max <size>      Only the newest files, by mtime, up to <size>, as 1G.
  --human-readable  Sizes in K, M, G, T instead of bytes.
  --older N  Only the archives older than N days.
  --newer N  Only the archives newer than N days.
  --first N  Then only the oldest N.
  --last N   Then only the newest N.
  --except-last N  Then all but the newest N.
  --cached   Only number and date, read from the cache.
HELP
    exit 0
}

run() {
    local cwd entries kind arg status=0
    cwd=$(pwd)
    case "${1:-}" in
        archives)
            shift
            for arg in "$@"; do
                case "$arg" in
                    --cached) [ $# -eq 1 ] || die "list archives --cached takes no other argument." $EXIT_INVALID_ARGS ;;
                esac
            done
            if [ "${1:-}" = --cached ]; then
                enter_repo BORG_REPO
                # the cache only: no borg runs and no passphrase is asked for
                [ ! -f "$(cache_file)" ] || cat -- "$(cache_file)"
                return
            fi
            LIST_WORDS=(--cached)
            parse_select_options "$@"
            enter_repository BORG_REPO
            archive_entries | select_records | HUMAN="$HUMAN" with_sizes
            return
            ;;
        entries)
            shift
            reject_options "list entries" "$@"
            enter_repository BORG_REPO
            index_entries
            return
            ;;
        config)
            shift
            reject_options "list config" "$@"
            tool_dir config record
            tool_dir data record
            tool_dir state record
            tool_dir cache record
            return
            ;;
    esac
    PROGRESS=list
    parse_filter_options "$@"
    enter_repository SOURCE_DIR BORG_REPO
    this_host
    PATHS=""
    [ ${#FILTER_ARGS[@]} -eq 0 ] || PATHS=$(source_paths "$cwd" "${FILTER_ARGS[@]}")
    entries=$(index_entries)
    if [ -n "$PATHS" ]; then
        # a first word near a kind that names no file is a misspelt kind
        kind=$(spelling_hint "${FILTER_ARGS[0]}" archives entries config)
        [ -z "$kind" ] || has_path "${PATHS%%$'\n'*}" "$entries" ||
            die "list: unknown kind '${FILTER_ARGS[0]}'$kind" $EXIT_INVALID_ARGS
        # a path under which the index has no file is said, and the others are listed
        drop_missing "the archive" "$entries" || status=1
        [ -n "$PATHS" ] || return "$status"
    fi
    given_clause
    [ -n "$entries" ] || return "$status"
    view <<<"$entries" | select_rows "${CLAUSES[@]}" | with_local
    return "$status"
}

# with_local: each view row read on stdin with yes or no after it, yes
# when the file here has the row's content
with_local() {
    local path host archive mtime size sha last="" here=""
    while IFS=$'\t' read -r path host archive mtime size sha; do
        [ "$path" = "$last" ] || { here=$(local_sha256 "$path"); last="$path"; }
        printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$path" "$host" "$archive" "$mtime" "$size" "$sha" \
            "$([ "$here" = "$sha" ] && echo yes || echo no)"
    done
}
