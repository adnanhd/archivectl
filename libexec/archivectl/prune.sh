# archivectl prune: delete the archives older than the keep-within policy

show_help() {
    cat <<'HELP'
Usage:
  archivectl prune [-n] [--keep-within <interval>]

Delete the archives older than the interval (KEEP_WITHIN in the config,
else 10y) with borg prune --keep-within. borg compact frees the space.

Options:
  -n, --dry-run               List what borg would prune and delete nothing.
  --keep-within <interval>    A borg interval, as 10y, 6m or 30d.
HELP
    exit 0
}

run() {
    local keep="" dry=()
    while [ $# -gt 0 ]; do
        case "$1" in
            -n|--dry-run) dry=(--dry-run) ;;
            --keep-within) keep="${2:-}"; shift ;;
            -h|--help) show_help ;;
            *) die "prune: unknown argument '$1'" $EXIT_INVALID_ARGS ;;
        esac
        shift
    done
    enter_repository BORG_REPO
    keep="${keep:-${KEEP_WITHIN:-10y}}"
    [[ "$keep" =~ ^[0-9]+[HdwmyM]$ ]] || die "prune: '$keep' is not a borg interval, as 10y." $EXIT_INVALID_ARGS
    say "keep-within $keep"
    [ ${#dry[@]} -gt 0 ] || open_log
    borg prune "${dry[@]}" --list --keep-within "$keep" "$BORG_REPO" >&2
}
