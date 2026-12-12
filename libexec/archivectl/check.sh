# archivectl check: check the integrity of the repository

show_help() {
    cat <<'HELP'
Usage:
  archivectl check [-n] [--max-duration <seconds>]

Check the repository with borg check; the status is borg's.

Options:
  -n, --dry-run  Print the borg command and run nothing.
  --max-duration <seconds>
                 Check only the repository, for at most that long; the
                 next run goes on from where this one stopped.
HELP
    exit 0
}

run() {
    local seconds="" limited=false dry=false
    local -a command=(borg check)
    while [ $# -gt 0 ]; do
        case "$1" in
            -n|--dry-run) dry=true ;;
            --max-duration)
                [ $# -gt 1 ] || die "check: --max-duration needs a number of seconds." $EXIT_INVALID_ARGS
                seconds="$2" limited=true
                shift
                ;;
            -h|--help) show_help ;;
            -*) die "check: unknown option '$1'$(spelling_hint "$1" -n --dry-run --max-duration -h --help)" $EXIT_INVALID_ARGS ;;
            *) die "check takes no arguments: '$1'" $EXIT_INVALID_ARGS ;;
        esac
        shift
    done
    if [ "$limited" = true ]; then
        [[ "$seconds" =~ ^[1-9][0-9]*$ ]] ||
            die "check: --max-duration needs a number of seconds, not '$seconds'." $EXIT_INVALID_ARGS
        command+=(--repository-only --max-duration "$seconds")
    fi
    if [ "$dry" = true ]; then
        enter_repo BORG_REPO
        command+=("$BORG_REPO")
        say "would run: $(printf '%q ' "${command[@]}" | sed 's/ $//')"
        return 0
    fi
    enter_repository BORG_REPO
    "${command[@]}" "$BORG_REPO" >&2
}
