# archivectl include: add paths that store archives

show_help() {
    cat <<'HELP'
Usage:
  archivectl include [-n] <path>...

Add each <path> to the INCLUDE lines of the manifest, .archivectl, and drop
it from its EXCLUDE lines. Only the manifest is read or written. A path
inside the source narrows what store archives to the included paths; one
outside it is written absolute and stored beside the source.

Options:
  -n, --dry-run  Report what would be written and write nothing.
HELP
    exit 0
}

run() {
    local cwd
    local -a paths=()
    cwd=$(pwd)
    DRY_RUN=false
    while [ $# -gt 0 ]; do
        case "$1" in
            -n|--dry-run) DRY_RUN=true ;;
            -h|--help) show_help ;;
            -*) die "include: unknown option '$1'" $EXIT_INVALID_ARGS ;;
            *) paths+=("$1") ;;
        esac
        shift
    done
    [ ${#paths[@]} -gt 0 ] || die "include needs a path." $EXIT_INVALID_ARGS
    enter_repo SOURCE_DIR
    [ "$DRY_RUN" = true ] || open_log
    set_manifest INCLUDE EXCLUDE "$cwd" "${paths[@]}"
}
