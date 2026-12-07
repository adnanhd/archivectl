# archivectl store: store the files the manifest includes as a new archive

show_help() {
    cat <<'HELP'
Usage:
  archivectl store [-n] [--stats] [-m <text>] [--human-readable]

Store what the manifest includes, less what it excludes, as a new archive
of this host, and print its record. borg runs in the source, so every
host stores the same relative paths; a path included from outside the
source is stored by its absolute path, less the leading /, whole but for
the EXCLUDE paths, as .archivectlignore is the source's. With
STORE_WITHIN=<days> in the config, only files changed within that many
days are stored (find -mtime), and .archivectlignore is not read.

Options:
  -n, --dry-run  List on standard error what would be stored.
  --stats        Also print the statistics borg gives.
  -m, --message <text>
                 Keep <text> in the comment, after host=<host>.
  --human-readable  Sizes in IEC units in a pipe too, as 822G.
HELP
    exit 0
}

run() {
    local status=0 STATS=false MESSAGE="" human=false
    DRY_RUN=false
    while [ $# -gt 0 ]; do
        case "$1" in
            -n|--dry-run) DRY_RUN=true ;;
            --stats) STATS=true ;;
            --human-readable) human=true ;;
            -m|--message)
                [ $# -gt 1 ] || die "store: $1 needs a text." $EXIT_INVALID_ARGS
                [[ "$2" != *[[:cntrl:]]* ]] || die "store: $1 takes one line of text." $EXIT_INVALID_ARGS
                MESSAGE=$2
                shift
                ;;
            -h|--help) show_help ;;
            *) die "store: unknown argument '$1'$(spelling_hint "$1" -n --dry-run --stats -m --message \
                --human-readable -h --help)" $EXIT_INVALID_ARGS ;;
        esac
        shift
    done
    units borg "$human"
    enter_repository SOURCE_DIR BORG_REPO
    # no restore writes the source while it is read
    if [ "$DRY_RUN" = true ]; then hold_tree "$SOURCE_DIR" read; else hold_tree "$SOURCE_DIR" shared; fi
    this_host
    build_exclude_params borg
    manifest_params
    within_source
    # borg runs in SOURCE_DIR, entered here, so that a failure to enter it
    # is not taken for one of borg's
    if [ ! -d "$SOURCE_DIR" ] || [ ! -r "$SOURCE_DIR" ] || ! cd -- "$SOURCE_DIR" 2>/dev/null; then
        [ "$DRY_RUN" = true ] || open_log
        say "$REPO_ROOT has no directory $SOURCE_DIR it can read, so no archive is made"
        return 1
    elif [ "$DRY_RUN" = true ]; then
        next_number
        say "would store archive $NUMBER of $REPO_ROOT for $HOST with the comment $(comment)"
        borg create --dry-run --list "${EXCLUDE_PARAMS[@]}" "$BORG_REPO::$NUMBER" "${SOURCE_ARGS[@]}" <"$SOURCE_INPUT" >&2 || status=$?
        ! is_warning "$status" || status=0
        cd -- "$REPO_ROOT"
    else
        archive_source
    fi
    return "$status"
}

# comment: the archive's comment, host=HOST and then the -m text, if any
comment() {
    printf 'host=%s%s\n' "$HOST" "${MESSAGE:+ $MESSAGE}"
}

# manifest_params: INCLUDE_PATHS, the INCLUDE paths of the manifest inside
# the source, or . for none, then its absolute ones outside it, and
# EXCLUDE_PARAMS first leaving out its EXCLUDE paths and the configuration
# and ignore files, then taking each outside path whole, since the ignore
# patterns that follow are the source's and would match its parents
manifest_params() {
    local path
    local -a outside=() first=()
    INCLUDE_PATHS=()
    for path in "${INCLUDE[@]}"; do
        if [[ "$path" == /* ]]; then outside+=("$path"); else INCLUDE_PATHS+=("$path"); fi
    done
    [ ${#INCLUDE_PATHS[@]} -gt 0 ] || INCLUDE_PATHS=(.)
    INCLUDE_PATHS+=("${outside[@]}")
    for path in "${EXCLUDE[@]}"; do
        first+=(--exclude "pp:$path")
    done
    first+=(--exclude 're:(^|/)\.archivectl(ignore)?$' --exclude 're:(^|/)\.archivectl-restore\.[^/]*$')
    for path in "${outside[@]}"; do
        first+=(--pattern "+pp:$path")
    done
    EXCLUDE_PARAMS=("${first[@]}" "${EXCLUDE_PARAMS[@]}")
}

# literal TEXT: TEXT as a find -path pattern that matches only TEXT
literal() {
    local out='' c i
    for ((i = 0; i < ${#1}; i++)); do c=${1:i:1}; case "$c" in '\' | '*' | '?' | '[') out+='\' ;; esac; out+=$c; done
    printf '%s' "$out"
}

# within_source: SOURCE_ARGS and SOURCE_INPUT for borg create, the included
# paths, or with STORE_WITHIN only the files changed within that many days,
# NUL-ended, so any file name reaches borg whole
within_source() {
    SOURCE_ARGS=("${INCLUDE_PATHS[@]}") SOURCE_INPUT=/dev/null
    [ -n "${STORE_WITHIN:-}" ] || return 0
    [[ "$STORE_WITHIN" =~ ^[0-9]+$ ]] || die "$CONFIG: STORE_WITHIN=$STORE_WITHIN is not a number of days." $EXIT_CONFIG_ERROR
    local path
    local -a starts=() prune=(-name .archivectl -o -name .archivectlignore -o -name '.archivectl-restore.*')
    for path in "${EXCLUDE[@]}"; do  # each the path borg's pp: leaves out, matched as written
        if [[ "$path" == /* ]]; then prune+=(-o -path "$(literal "$path")"); else prune+=(-o -path "./$(literal "${path#./}")"); fi
    done
    for path in "${INCLUDE_PATHS[@]}"; do
        if [ "$path" = . ] || [[ "$path" == /* ]]; then starts+=("$path"); else starts+=("./${path#./}"); fi
    done
    SOURCE_INPUT=$(mktemp)
    trap 'rm -f "$SOURCE_INPUT"' EXIT
    ( cd -- "$SOURCE_DIR" && find "${starts[@]}" \( "${prune[@]}" \) -prune -o \
        \( -type f -o -type l \) -mtime "-$STORE_WITHIN" -print0 ) | sed -z 's#^\./##' >"$SOURCE_INPUT"
    # borg reads --paths-from-stdin with universal newlines, so a carriage return in a name would reach it as a newline
    local cr
    cr=$(LC_ALL=C grep -z -m1 $'\r' "$SOURCE_INPUT" | tr -d '\0') || true
    [ -z "$cr" ] || die "STORE_WITHIN gives borg the files by name, and borg reads the carriage return in $(escaped "$cr") as a newline; rename it, or unset STORE_WITHIN."
    SOURCE_ARGS=(--paths-from-stdin --paths-delimiter '\0')
}

# is_warning STATUS: whether STATUS is one of borg's warnings, 1 or 100 to 127
is_warning() {
    [ "$1" -eq 1 ] || { [ "$1" -ge 100 ] && [ "$1" -le 127 ]; }
}

# archive_source: take the next number, run borg create for its archive
# and set status; on a warning the archive is kept, on an error dropped if
# this run made it
archive_source() {
    local name
    open_log
    lock_sequence
    next_number
    name="${NUMBER}_$(date '+%Y-%m-%d_%H%M%S')"
    printf '%s\n' "$NUMBER" >"$SEQUENCE"
    unlock_sequence
    BORG_OUTPUT=$(mktemp "${LOG_FILE%.log}.borg.XXXXXX")
    trap 'rm -f "$BORG_OUTPUT"; [ "$SOURCE_INPUT" = /dev/null ] || rm -f "$SOURCE_INPUT"' EXIT
    # status is borg's own, PIPESTATUS[0]; --log-json keeps the file status
    # lines (C: changed while read, E: not read) apart from borg's messages,
    # and the reader shows them as text, the statistics only with --stats;
    # drop_archive reads the fingerprint in them
    if BORG_EXIT_CODES=modern borg create --log-json --stats --list --filter=CE --compression lz4 \
            --comment "$(comment)" "${EXCLUDE_PARAMS[@]}" "$BORG_REPO::$name" "${SOURCE_ARGS[@]}" <"$SOURCE_INPUT" 2>&1 |
        tee "$BORG_OUTPUT" | STATS="$STATS" LC_ALL=C awk "$AWK_JSON$AWK_BORG_LOG" >&2; then
        status=0
    else
        status=${PIPESTATUS[0]}
    fi
    cd -- "$REPO_ROOT"
    if is_warning "$status"; then
        log_skipped_files "$name" "$status"
        status=0
    fi
    if [ "$status" -eq 0 ]; then
        say "stored archive $NUMBER of $REPO_ROOT for $HOST"
        archive_entries | NAME="$name" awk -F '\t' '$3 == ENVIRON["NAME"]' | with_sizes
    else
        say "archive $NUMBER of $REPO_ROOT failed (borg status $status)"
        drop_archive "$name"
    fi
}

# An awk program, run with LC_ALL=C, that shows borg's --log-json output as
# text: each message, and each file status as "C path" or "E path"; the
# statistics only with STATS=true in the environment
AWK_BORG_LOG='
/^\{"type": "log_message"/ && /"name": "borg\.output\.stats"/ && ENVIRON["STATS"] != "true" { next }
/^\{"type": "(log_message|file_status)"/ {
    if (match($0, /"message": "([^"\\]|\\.)*"/)) print unjson(substr($0, RSTART + 12, RLENGTH - 13))
    else if (match($0, /"path": "([^"\\]|\\.)*"/)) {
        path = substr($0, RSTART + 9, RLENGTH - 10)
        match($0, /"status": "."/)
        print substr($0, RSTART + 11, 1) " " unjson(path)
    }
    fflush()
    next
}
{ print; fflush() }'

# log_skipped_files NAME STATUS: log each file borg's file status lines name
log_skipped_files() {
    local status path
    say "archive $NUMBER of $REPO_ROOT lacks or holds changed files borg named above (borg status $2)"
    while IFS=$'\t' read -r status path; do
        case "$status" in
            C) say "$path changed while borg read it" ;;
            E) say "$path could not be read" ;;
        esac
    done < <(LC_ALL=C awk "$AWK_ESCAPE$AWK_JSON$AWK_SKIPPED_FILES" "$BORG_OUTPUT")
}

# An awk program, run with LC_ALL=C, that prints "C<TAB>path" or "E<TAB>path"
# for each file status line of borg's --log-json output. borg writes a byte
# of the path that is not UTF-8 as ? there, but keeps it in the warning just
# before, "<path>: <reason>", from which the path is taken when it shows so.
AWK_SKIPPED_FILES='
function raw_of(path, message,    i) {
    for (i = 1; i < length(message); i++)
        if (substr(message, i, 2) == ": " && shown(substr(message, 1, i - 1)) == path) return substr(message, 1, i - 1)
    return path
}
/^\{"type": "log_message"/ && /"levelname": "WARNING"/ && match($0, /"message": "([^"\\]|\\.)*"/) {
    warning = unjson(substr($0, RSTART + 12, RLENGTH - 13))
    next
}
/^\{"type": "file_status"/ && match($0, /"path": "([^"\\]|\\.)*"/) {
    path = unjson(substr($0, RSTART + 9, RLENGTH - 10))
    match($0, /"status": "."/)
    status = substr($0, RSTART + 11, 1)
    if (index(path, "?") && warning != "") path = raw_of(path, warning)
    print status "\t" esc(path)
    warning = ""
}'

# drop_archive NAME: delete archive NAME if this run's borg committed it, as
# the fingerprint borg printed shows; an archive made by another run stays
drop_archive() {
    local fingerprint known
    fingerprint=$(grep -ao 'Archive fingerprint: [0-9a-f]\{64\}' "$BORG_OUTPUT" | cut -d' ' -f3 || true)
    [ -n "$fingerprint" ] || return 0
    known=$(archive_entries)
    if LC_ALL=C grep -aqxF -e "$1"$'\t'"$fingerprint" <<<"$(cut -f3,4 <<<"$known")"; then
        borg delete "$BORG_REPO::$1" >&2 || say "could not delete the failed archive $1"
    fi
}
