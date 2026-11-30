# archivectl index: build the index of the logical archive again

show_help() {
    cat <<'HELP'
Usage:
  archivectl index [-n]

Drop the cached index of the repository and build it again from borg
list; it prints nothing. list entries prints it.

Options:
  -n, --dry-run  Report what would be rebuilt and write nothing.
HELP
    exit 0
}

run() {
    local dir
    DRY_RUN=false
    while [ $# -gt 0 ]; do
        case "$1" in
            -n|--dry-run) DRY_RUN=true ;;
            -h|--help) show_help ;;
            *) die "index: unknown argument '$1'" $EXIT_INVALID_ARGS ;;
        esac
        shift
    done
    enter_repository BORG_REPO
    dir=$(index_dir)
    if [ "$DRY_RUN" = true ]; then
        say "would build the index of $BORG_REPO again in $dir"
        return 0
    fi
    open_log
    rm -rf -- "$dir"
    index_entries >/dev/null
    say "built the index of $BORG_REPO in $dir"
}
