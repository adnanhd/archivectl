# archivectl exclude: add paths that store leaves out

show_help() {
    cat <<'HELP'
Usage:
  archivectl exclude [-n] <path>...

Add each <path> to the EXCLUDE lines of the manifest, .archivectl, and drop
it from its INCLUDE lines. Only the manifest is read or written. A path
outside the source is written absolute.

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
            -*) die "exclude: unknown option '$1'" $EXIT_INVALID_ARGS ;;
            *) paths+=("$1") ;;
        esac
        shift
    done
    [ ${#paths[@]} -gt 0 ] || die "exclude needs a path." $EXIT_INVALID_ARGS
    enter_repo SOURCE_DIR
    [ "$DRY_RUN" = true ] || open_log
    set_manifest EXCLUDE INCLUDE "$cwd" "${paths[@]}"
}
