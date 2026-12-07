# archivectl restore: extract files of the logical archive

show_help() {
    cat <<'HELP'
Usage:
  archivectl restore [-n] [--to <dir>] [--host <h>] [--within <days>d] [--older <days>d] [--max <size>] [<path>...]

Extract the newest version of each file the filters select, whichever
host stored it, into the source, or the paths given or piped in, as list
prints them. With no filter, the FILTER lines of this host select. A path
two hosts stored with different content is written twice: the newest at
its name, the other at <name>.<host>. A file here whose content the index
does not hold is kept and not written over.

Options:
  -n, --dry-run     Report what would be extracted and write nothing.
  --to <dir>        Extract into <dir> instead.
  --host <h>        Only the files host <h> stored.
  --within <days>d  Only the files changed in the last <days> days.
  --older <days>d   Only the files unchanged in the last <days> days.
  --max <size>      Only the newest files, by mtime, up to <size>, as 1G.
HELP
    exit 0
}

run() {
    local cwd plan status=0
    local -a rest=()
    cwd=$(pwd)
    PROGRESS=restore PIPED=false DRY_RUN=false TARGET=""
    MODULE_OPTIONS=(-n --dry-run --to)
    while [ $# -gt 0 ]; do
        case "$1" in
            -n|--dry-run) DRY_RUN=true ;;
            --to)
                [ $# -gt 1 ] || die "--to needs a directory." $EXIT_INVALID_ARGS
                TARGET=$(realpath -m -- "$2")
                shift
                ;;
            *) rest+=("$1") ;;
        esac
        shift
    done
    set -- "${rest[@]}"
    parse_filter_options "$@"
    read_paths "${FILTER_ARGS[@]}"
    enter_repository SOURCE_DIR BORG_REPO
    this_host
    [ ${#FILTER_ARGS[@]} -eq 0 ] || PATHS=$(source_paths "$cwd" "${FILTER_ARGS[@]}")
    [ "$PIPED" = false ] || [ -n "$PATHS" ] || return 0
    TARGET="${TARGET:-$(realpath -m -- "$REPO_ROOT/$SOURCE_DIR")}"
    # one run writes the target at a time, and no store reads it meanwhile
    if [ "$DRY_RUN" = true ]; then hold_tree "$TARGET" read; else hold_tree "$TARGET"; fi
    ENTRIES=$(index_entries)
    if [ "$PIPED" = false ] && [ -n "$PATHS" ]; then
        # a path under which the index has no file is said, and the others are restored
        drop_missing "the archive" "$ENTRIES" || status=1
        [ -n "$PATHS" ] || return "$status"
    fi
    given_clause
    plan=$(view <<<"$ENTRIES" | select_rows "${CLAUSES[@]}" | targets)
    [ -n "$plan" ] || return "$status"
    [ "$DRY_RUN" = true ] || open_log
    extract_plan "$plan"
    return "$status"
}

# targets: each view row read on stdin as "target<TAB>row": the first row
# of a path goes to the path, each other to <path>.<host>
targets() {
    LC_ALL=C awk -F '\t' -v OFS='\t' '{ print ($1 "" == last "" ? $1 "." $2 : $1), $0; last = $1 }'
}

# known PATH SHA: whether the index holds SHA for PATH
known() {
    P="$1" LC_ALL=C awk -F '\t' -v s="$2" '$1 "" == ENVIRON["P"] "" && $6 "" == s "" { found = 1; exit } END { exit !found }' <<<"$ENTRIES"
}

# extract_plan PLAN: extract each row of PLAN, "target<TAB>path<TAB>host
# <TAB>archive<TAB>mtime<TAB>size<TAB>sha256", into TARGET, an archive at
# a time, into a scratch directory there first, from which each file moves
# in whole
extract_plan() {
    local target path host archive mtime size sha file here archives name
    local -a wanted
    scratch=""
    archives=$(cut -f4 <<<"$1" | LC_ALL=C sort -u)
    if [ "$DRY_RUN" = false ]; then
        mkdir -p -- "$TARGET"
        scratch=$(mktemp -d "$TARGET/.$PROG-restore.XXXXXX")
        trap 'rm -rf -- "$scratch"' EXIT
    fi
    for name in $archives; do
        wanted=()
        while IFS=$'\t' read -r target path host archive mtime size sha; do
            [ "$archive" = "$name" ] || continue
            file="$TARGET/$(raw "$target")"
            here=""
            [ ! -f "$file" ] || here=$(sha256sum <"$file" | cut -c1-64)
            if [ "$here" = "$sha" ]; then
                continue
            elif [ -e "$file" ] && { [ -z "$here" ] || ! known "$target" "$here"; }; then
                say "kept $(raw "$target"): its content here is in no archive"
                continue
            elif [ "$DRY_RUN" = true ]; then
                say "would restore $(raw "$target") from archive $archive of $host"
                continue
            fi
            wanted+=("pp:$(raw "$path")")
        done <<<"$1"
        [ "$DRY_RUN" = false ] && [ ${#wanted[@]} -gt 0 ] || continue
        mkdir -p -- "$scratch/$name"
        ( cd -- "$scratch/$name" && borg extract "$BORG_REPO::$name" "${wanted[@]}" ) >&2
        while IFS=$'\t' read -r target path host archive mtime size sha; do
            [ "$archive" = "$name" ] && [ -f "$scratch/$name/$(raw "$path")" ] || continue
            file="$TARGET/$(raw "$target")"
            [ ! -f "$file" ] || [ "$(sha256sum <"$file" | cut -c1-64)" != "$sha" ] || continue
            mkdir -p -- "$(dirname -- "$file")"
            mv -fT -- "$scratch/$name/$(raw "$path")" "$file"
            say "restored $(raw "$target") from archive $archive of $host"
        done <<<"$1"
    done
}
