# archivectl release: delete local files the logical archive holds

show_help() {
    cat <<'HELP'
Usage:
  archivectl release [-n] [--host <h>] [--within <days>d] [--older <days>d] [--max <size>] [<path>...]

Delete the files here at or below the paths given or piped in, as list
prints them, or with none, the files the FILTER lines of this host leave
out; with filter options, those they leave out. A file is deleted only
when its SHA-256 equals one the index holds for its path; any other is
kept. With neither paths nor filters nor FILTER lines it does nothing.

Options:
  -n, --dry-run     Report what would be deleted and delete nothing.
  --host <h>        Keep the files host <h> stored, release the rest.
  --within <days>d  Keep the files changed in the last <days> days.
  --older <days>d   Keep the files unchanged in the last <days> days.
  --max <size>      Keep the newest files, by mtime, up to <size>, as 1G.
HELP
    exit 0
}

run() {
    local cwd candidates kept path sha arg files status=0
    local -a rest=()
    cwd=$(pwd)
    PROGRESS=release PIPED=false DRY_RUN=false
    MODULE_OPTIONS=(-n --dry-run)
    for arg in "$@"; do
        case "$arg" in
            -n|--dry-run) DRY_RUN=true ;;
            *) rest+=("$arg") ;;
        esac
    done
    set -- "${rest[@]}"
    parse_filter_options "$@"
    read_paths "${FILTER_ARGS[@]}"
    enter_repository SOURCE_DIR BORG_REPO
    # no restore writes the source, and no store reads it, while files go
    if [ "$DRY_RUN" = true ]; then hold_tree "$SOURCE_DIR" read; else hold_tree "$SOURCE_DIR"; fi
    this_host
    [ ${#FILTER_ARGS[@]} -eq 0 ] || PATHS=$(source_paths "$cwd" "${FILTER_ARGS[@]}")
    ENTRIES=$(index_entries)
    if [ -n "$PATHS" ]; then
        files=$(local_files)
        if [ "$PIPED" = false ]; then
            # a path given under which the source has no file is said, and the others are released
            drop_missing "the source" "$files" || status=1
            [ -n "$PATHS" ] || return "$status"
        fi
        candidates=$(printf '%s' "$files" | LC_ALL=C awk -F '\t' 'NR == FNR { p[$0] = 1; next }
            { for (q in p) if (q == "." || $0 == q || index($0, q "/") == 1) { print; next } }' <(printf '%s\n' "$PATHS") -)
    elif [ "$PIPED" = true ]; then
        return 0
    else
        PATHS=""
        if [ -n "$FILTER_HOST$FILTER_WITHIN$FILTER_OLDER$FILTER_MAX" ]; then
            given_clause
        else
            host_clauses "$HOST"
            [ ${#CLAUSES[@]} -gt 0 ] || return 0
        fi
        kept=$(view <<<"$ENTRIES" | select_rows "${CLAUSES[@]}" | cut -f1)
        candidates=$(local_files | LC_ALL=C awk 'NR == FNR { k[$0] = 1; next } !($0 in k)' <(printf '%s\n' "$kept") -)
    fi
    [ -n "$candidates" ] || return "$status"
    [ "$DRY_RUN" = true ] || open_log
    while IFS= read -r path; do
        sha=$(local_sha256 "$path")
        if [ -z "$sha" ] || ! P="$path" LC_ALL=C awk -F '\t' -v s="$sha" \
                '$1 "" == ENVIRON["P"] "" && $6 "" == s "" { found = 1; exit } END { exit !found }' <<<"$ENTRIES"; then
            say "kept $(raw "$path"): the index holds no entry with its SHA-256"
        elif [ "$DRY_RUN" = true ]; then
            say "would release $(raw "$path")"
        else
            rm -f -- "$REPO_ROOT/$SOURCE_DIR/$(raw "$path")"
            say "released $(raw "$path")"
        fi
    done <<<"$candidates"
    return "$status"
}

# local_files: the regular files of the source, relative to it, as esc
# writes them, but the configuration and ignore files and what a restore
# extracts into its scratch directory
local_files() {
    ( cd -- "$REPO_ROOT/$SOURCE_DIR" && find . -name '.archivectl-restore.*' -prune -o -type f -print0 ) |
        LC_ALL=C awk -v RS='\0' "$AWK_ESCAPE"'{ sub(/^\.\//, ""); if ($0 !~ /(^|\/)\.archivectl(ignore)?$/) print esc($0) }'
}
