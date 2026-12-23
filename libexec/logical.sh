# logical.sh - archivectl: the index of the logical archive and its views
#
# The logical archive is every archive of the repository, whichever host
# stored it. Its index holds one entry per regular file of each archive,
# "path<TAB>archive<TAB>host<TAB>mtime<TAB>size<TAB>sha256", the path
# relative to the source as esc writes it, the mtime YYYY-MM-DDTHH:MM:SS.
# The entries of an archive are cached under the state directory, one file
# per archive, and built again from borg list whenever one is missing.

# this_host: HOST, the name this host stores under: ARCHIVECTL_HOST, else
# the short host name
this_host() {
    HOST="${ARCHIVECTL_HOST:-$(hostname -s 2>/dev/null || uname -n)}"
    [[ "$HOST" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || die "'$HOST' cannot name a host; set ARCHIVECTL_HOST."
}

# index_dir: where the index of BORG_REPO is cached
index_dir() {
    printf '%s\n' "${XDG_STATE_HOME:-$HOME/.local/state}/$PROG/$(safe_name "$BORG_REPO").index"
}

# archive_hosts: "name<TAB>host" of every numbered archive, by number; the
# host is the one its comment host=<host> records, before any store -m
# text, - for none
archive_hosts() {
    local listing
    listing=$(borg list --format '{barchive}{TAB}{comment}{NL}' "$BORG_REPO") || return
    [ -n "$listing" ] || return 0
    LC_ALL=C awk -F '\t' -v OFS='\t' -v numbered="$NUMBERED" '
        $1 ~ numbered { h = "-"; w = $2; sub(/ .*/, "", w); if (w ~ /^host=[A-Za-z0-9][A-Za-z0-9._-]*$/) h = substr(w, 6); print $1, h }' <<<"$listing" |
        LC_ALL=C sort -t _ -k1,1n
}

# An awk program, run with LC_ALL=C, that turns the lines of borg list
# --json-lines into index entries of regular files, ARCHIVE and HOST_OF in
# the environment
AWK_INDEX='
function field(k,    m) {
    if (!match($0, "\"" k "\": \"([^\"\\\\]|\\\\.)*\"")) return ""
    return substr($0, RSTART + length(k) + 5, RLENGTH - length(k) - 6)
}
/^\{"type": "-"/ {
    mtime = field("mtime"); sub(/\.[0-9]*$/, "", mtime)
    size = 0; if (match($0, /"size": [0-9]+/)) size = substr($0, RSTART + 8, RLENGTH - 8)
    print esc(unjson(field("path"))) "\t" ENVIRON["ARCHIVE"] "\t" ENVIRON["HOST_OF"] "\t" mtime "\t" size "\t" field("sha256")
}'

# archive_index NAME HOST: the index entries of archive NAME, stored by HOST
archive_index() {
    borg list --json-lines --format '{type}{path}{mtime}{size}{sha256}' "$BORG_REPO::$1" |
        ARCHIVE="$1" HOST_OF="$2" LC_ALL=C awk "$AWK_ESCAPE$AWK_JSON$AWK_INDEX"
}

# index_entries: every index entry, by archive number, then as borg lists
# them; the cache is read, and with DRY_RUN=false made up to date: an
# archive missing from it is added, one no longer in the repository dropped
index_entries() {
    local dir listing name host file tmp
    dir=$(index_dir)
    listing=$(archive_hosts) || return
    if [ "${DRY_RUN:-false}" = false ]; then
        ( umask 077 && mkdir -p "$dir" )
        for file in "$dir"/*.tsv; do
            [ -e "$file" ] || continue
            name=${file##*/}
            grep -qxF -- "${name%.tsv}" <<<"$(cut -f1 <<<"$listing")" || rm -f -- "$file"
        done
    fi
    while IFS=$'\t' read -r name host; do
        [ -n "$name" ] || continue
        file="$dir/$name.tsv"
        if [ -f "$file" ]; then
            cat -- "$file"
        elif [ "${DRY_RUN:-false}" = true ]; then
            archive_index "$name" "$host"
        else
            tmp=$(mktemp "$dir/.$name.XXXXXX")
            archive_index "$name" "$host" >"$tmp" || { rm -f -- "$tmp"; return 1; }
            mv -f -- "$tmp" "$file"
            cat -- "$file"
        fi
    done <<<"$listing"
}

# view: of the index entries read on stdin, the newest of each path and
# host, by archive number, as "path<TAB>host<TAB>archive<TAB>mtime<TAB>size
# <TAB>sha256"; by path, then newest mtime first
view() {
    LC_ALL=C awk -F '\t' -v OFS='\t' '
        { n = substr($2, 1, index($2, "_") - 1) + 0; k = $1 SUBSEP $3
          if (!(k in num) || n > num[k]) { num[k] = n; row[k] = $1 OFS $3 OFS $2 OFS $4 OFS $5 OFS $6 } }
        END { for (k in row) print row[k] }' |
        LC_ALL=C sort -t "$(printf '\t')" -k1,1 -k4,4r -k2,2
}

# An awk program, run with LC_ALL=C on view rows, that prints the rows of
# the paths a filter selects: SEL_HOST the only host, SEL_CUTOFF the
# oldest mtime of a path's newest row, SEL_PATHS the paths, one a line,
# each with what lies below it, and SEL_MAX the bytes the selected paths
# may take, newest first, a path taking the size of each content it has.
# A row whose content an earlier row of its path has is left out.
AWK_SELECT='
BEGIN {
    FS = OFS = "\t"
    np = split(ENVIRON["SEL_PATHS"], prefix, "\n")
}
function wanted(p,    i) {
    if (np == 0) return 1
    for (i = 1; i <= np; i++)
        if (prefix[i] == "." || p "" == prefix[i] "" || index(p, prefix[i] "/") == 1) return 1
    return 0
}
ENVIRON["SEL_HOST"] != "" && $2 "" != ENVIRON["SEL_HOST"] "" { next }
!wanted($1) { next }
{
    if (!($1 in newest)) { newest[$1] = $4; order[++n] = $1 }
    if ((($1 SUBSEP $6) in seen)) next
    seen[$1, $6] = 1
    rows[$1] = rows[$1] $0 "\n"
    bytes[$1] += $5
}
END {
    for (i = 1; i <= n; i++) {
        p = order[i]
        if (ENVIRON["SEL_CUTOFF"] != "" && newest[p] < ENVIRON["SEL_CUTOFF"]) continue
        if (ENVIRON["SEL_BEFORE"] != "" && newest[p] >= ENVIRON["SEL_BEFORE"]) continue
        key[++m] = newest[p] "\t" sprintf("%09d", n - i); path_of[key[m]] = p
    }
    if (ENVIRON["SEL_MAX"] == "") for (i = 1; i <= m; i++) chosen[path_of[key[i]]] = 1
    else {
        k = asort(key, sorted, "@val_str_desc")
        for (i = 1; i <= k; i++) {
            total += bytes[path_of[sorted[i]]]
            if (total > ENVIRON["SEL_MAX"] + 0) break
            chosen[path_of[sorted[i]]] = 1
        }
    }
    for (i = 1; i <= n; i++) if (order[i] in chosen) printf "%s", rows[order[i]]
}'

# parse_filter_options ARG...: one filter from the options of the same
# name, FILTER_HOST, FILTER_WITHIN and FILTER_OLDER in days and FILTER_MAX
# in bytes, and
# FILTER_ARGS, the other arguments; PROGRESS names the command for its
# messages, and an unknown option the nearest of these and of the
# command's own, MODULE_OPTIONS
parse_filter_options() {
    FILTER_HOST="" FILTER_WITHIN="" FILTER_OLDER="" FILTER_MAX=""
    FILTER_ARGS=()
    while [ $# -gt 0 ]; do
        case "$1" in
            --host)
                [[ "${2:-}" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || die "--host needs a host name." $EXIT_INVALID_ARGS
                FILTER_HOST="$2"
                shift
                ;;
            --within)
                [[ "${2:-}" =~ ^[0-9]+d?$ ]] || die "--within needs a number of days, as 30d." $EXIT_INVALID_ARGS
                FILTER_WITHIN="${2%d}"
                shift
                ;;
            --older)
                [[ "${2:-}" =~ ^[0-9]+d?$ ]] || die "--older needs a number of days, as 180d." $EXIT_INVALID_ARGS
                FILTER_OLDER="${2%d}"
                shift
                ;;
            --max)
                FILTER_MAX=$(bytes_of "${2:-}") || die "--max needs a size, as 500M or 1G." $EXIT_INVALID_ARGS
                shift
                ;;
            -h|--help) show_help ;;
            -*) die "$PROGRESS: unknown option '$1'$(spelling_hint "$1" --host --within --older --max -h --help \
                    ${MODULE_OPTIONS[@]+"${MODULE_OPTIONS[@]}"})" $EXIT_INVALID_ARGS ;;
            *) FILTER_ARGS+=("$1") ;;
        esac
        shift
    done
}

# bytes_of SIZE: SIZE, as 1G, 500M, 10K or a number of bytes, in bytes
bytes_of() {
    [[ "$1" =~ ^[0-9]+[KMGT]?$ ]] || return 1
    numfmt --from=iec -- "$1"
}

# source_paths CWD PATH...: each PATH, relative to CWD, as a path relative
# to the source written as esc writes it, one a line; dies for a path
# outside the source, which with OUTSIDE=absolute is given as its absolute path
source_paths() {
    local cwd="$1" source path relative
    shift
    source=$(source_root)
    for path in "$@"; do
        [[ "$path" == /* ]] || path="$cwd/$path"
        relative=$(realpath -m --relative-to="$source" -- "$path")
        case "$relative" in
            ..|../*)
                [ "${OUTSIDE:-}" = absolute ] || die "'$path' is outside the source $source." $EXIT_INVALID_ARGS
                relative=$(realpath -m -- "$path")
                ;;
        esac
        escaped "$relative"
    done
}

# read_paths PATH...: with no PATH, PATHS, the first field of every line on
# stdin, as list prints them, read before any lock, which the list writing
# them holds until it ends; PATH given and piped in together end the run
# with status 2
read_paths() {
    PATHS=""
    if [ $# -gt 0 ]; then
        [ ! -p /dev/stdin ] && [ ! -f /dev/stdin ] ||
            die "$PROGRESS takes paths as arguments or on standard input, not both." $EXIT_INVALID_ARGS
    elif [ -p /dev/stdin ] || [ -f /dev/stdin ]; then
        PATHS=$(cut -f1 | awk 'NF && !seen[$0]++')
        PIPED=true
    fi
}

# has_path PATH ROWS: whether PATH is ., or the first field of one of the
# tab-separated ROWS, or a directory above one
has_path() {
    [ "$1" != . ] || return 0
    P="$1" LC_ALL=C awk -F '\t' '$1 "" == ENVIRON["P"] "" || index($1, ENVIRON["P"] "/") == 1 { found = 1; exit }
        END { exit !found }' <<<"$2"
}

# nearest_path PATH ROWS: "; did you mean P?" for P, of the paths that are
# the first fields of the tab-separated ROWS and the directories above
# them, the one next to PATH nearest in spelling to it; nothing without one
nearest_path() {
    local parent prefix=""
    local -a near
    parent=$(dirname -- "$1")
    [ "$parent" = . ] || prefix="$parent/"
    mapfile -t near < <(PREFIX="$prefix" LC_ALL=C awk -F '\t' '
        substr($1, 1, length(ENVIRON["PREFIX"])) == ENVIRON["PREFIX"] {
            rest = substr($1, length(ENVIRON["PREFIX"]) + 1)
            sub(/\/.*/, "", rest)
            if (rest != "" && !seen[rest]++) print ENVIRON["PREFIX"] rest
        }' <<<"$2")
    spelling_hint "$1" ${near[@]+"${near[@]}"}
}

# drop_missing WHAT ROWS: PATHS without each path has_path does not find in
# ROWS, said on stderr as one WHAT has no file at, with the nearest path;
# returns 1 when it dropped one
drop_missing() {
    local path kept="" status=0
    while IFS= read -r path; do
        if has_path "$path" "$2"; then
            kept+="$path"$'\n'
        else
            echo "$PROG: $1 has no file at $path$(nearest_path "$path" "$2")" >&2
            status=1
        fi
    done <<<"$PATHS"
    PATHS="${kept%$'\n'}"
    return "$status"
}

# select_rows CLAUSE...: of the view rows read on stdin, those any CLAUSE
# selects, a clause being "host=H within=DAYS older=DAYS max=BYTES
# paths=P1<NL>P2",
# each part optional
select_rows() {
    local rows clause now cutoff before
    rows=$(cat)
    [ -n "$rows" ] || return 0
    now=$(date +%s)
    for clause in "$@"; do
        local host="" within="" older="" max="" paths=""
        while IFS= read -r part; do
            case "$part" in
                host=*) host="${part#host=}" ;;
                within=*) within="${part#within=}" ;;
                older=*) older="${part#older=}" ;;
                max=*) max="${part#max=}" ;;
                paths=*) paths="${part#paths=}" ;;
                *) [ -z "$part" ] || paths+=$'\n'"$part" ;;
            esac
        done <<<"$clause"
        cutoff="" before=""
        [ -z "$within" ] || cutoff=$(date -d "@$((now - within * 86400))" '+%Y-%m-%dT%H:%M:%S')
        [ -z "$older" ] || before=$(date -d "@$((now - older * 86400))" '+%Y-%m-%dT%H:%M:%S')
        SEL_HOST="$host" SEL_CUTOFF="$cutoff" SEL_BEFORE="$before" SEL_MAX="$max" SEL_PATHS="$paths" \
            LC_ALL=C awk "$AWK_SELECT" <<<"$rows"
    done | LC_ALL=C awk '!seen[$0]++' | LC_ALL=C sort -t "$(printf '\t')" -k1,1 -k4,4r -k2,2
}

# host_clauses HOST: CLAUSES, the clauses of the FILTER rules of the
# manifest for HOST, "<host> path=P within=30d max=1G", path given any
# number of times
host_clauses() {
    local line word clause
    local -a words
    CLAUSES=()
    for line in "${FILTER[@]}"; do
        read -ra words <<<"$line"
        [ "${words[0]:-}" = "$1" ] || continue
        clause=""
        for word in "${words[@]:1}"; do
            case "$word" in
                path=*) clause+="${word#path=}"$'\n' ;;
                within=*)
                    [[ "${word#within=}" =~ ^[0-9]+d?$ ]] || die "$CONFIG: '$word' is not a number of days." $EXIT_CONFIG_ERROR
                    clause+="within=${word#within=}"; clause="${clause%d}"$'\n' ;;
                max=*)
                    clause+="max=$(bytes_of "${word#max=}" || die "$CONFIG: '$word' is not a size." $EXIT_CONFIG_ERROR)"$'\n' ;;
                *) die "$CONFIG: '$word' in '$line' is not path=, within= or max=$(spelling_hint "${word%%=*}=" \
                       path= within= max=)" $EXIT_CONFIG_ERROR ;;
            esac
        done
        CLAUSES+=("$clause")
    done
}

# given_clause: CLAUSES, the one clause of the filter options and the paths
# read, or else the FILTER rules of this host, or else everything
given_clause() {
    local clause
    clause=$(filter_clause)
    [ -z "$PATHS" ] || clause+="${clause:+$'\n'}$PATHS"
    if [ -n "$clause" ]; then
        CLAUSES=("$clause")
        return
    fi
    host_clauses "$HOST"
    [ ${#CLAUSES[@]} -gt 0 ] || CLAUSES=("")
}

# filter_clause: the clause of the filter options alone, empty without one
filter_clause() {
    [ -z "$FILTER_HOST" ] || printf 'host=%s\n' "$FILTER_HOST"
    [ -z "$FILTER_WITHIN" ] || printf 'within=%s\n' "$FILTER_WITHIN"
    [ -z "$FILTER_OLDER" ] || printf 'older=%s\n' "$FILTER_OLDER"
    [ -z "$FILTER_MAX" ] || printf 'max=%s\n' "$FILTER_MAX"
}

# raw PATH: PATH as esc wrote it, with its own bytes
raw() {
    printf '%b' "$1"
}

# source_root: the source, SOURCE_DIR as written when absolute, else below
# REPO_ROOT
source_root() {
    ( cd -- "$REPO_ROOT" && realpath -m -- "$SOURCE_DIR" )
}

# local_sha256 PATH: the SHA-256 of the regular file PATH, raw, in the
# source; nothing for a path that is no regular file
local_sha256() {
    local file
    file="$(source_root)/$(raw "$1")"
    [ -f "$file" ] && [ ! -L "$file" ] || return 0
    sha256sum <"$file" | cut -c1-64
}

# set_manifest ADD DROP CWD PATH...: in the manifest, add each PATH, given
# relative to CWD, to the array ADD and drop it from the array DROP, written
# relative to the source or, outside it, absolute; with DRY_RUN=true only
# report it
set_manifest() {
    local add="$1" drop="$2" cwd="$3" path new tmp
    shift 3
    [ $# -gt 0 ] || return 0
    [ "$DRY_RUN" = true ] || hold_config
    while IFS= read -r path; do
        path=$(raw "$path")
        new=$(config_python edit "$CONFIG" "$add" "$drop" "$path" && printf .) ||
            die "cannot add $(escaped "$path") to $add of $REPO_ROOT/$CONFIG." $EXIT_CONFIG_ERROR
        new=${new%.}
        if [ -z "$new" ]; then
            continue
        elif [ "$DRY_RUN" = true ]; then
            say "would add $(escaped "$path") to $add of $REPO_ROOT/$CONFIG"
            continue
        fi
        tmp=$(mktemp "$CONFIG.XXXXXX")
        printf '%s' "$new" >"$tmp"
        chmod --reference="$CONFIG" "$tmp"
        mv -f -- "$tmp" "$CONFIG"
        say "added $(escaped "$path") to $add of $REPO_ROOT/$CONFIG"
    done < <(OUTSIDE=absolute source_paths "$cwd" "$@")
}

# A tierctl source is the one tierctl backs up a tier through, its folder
# named tierctl-<tier> as tierctl's archive_source names it by default.
# tierctl backup keeps a manifest of what it stored in its data directory,
# backup/*.manifest, a header and then one row per object: id, address
# (<tier>/<path>), sha256, the number of the archive that took it, and time,
# each field as esc writes it.
readonly TIERCTL_MANIFEST_HEADER=$'id\taddress\tsha256\tarchive\ttime'

# source_tier: TIER, the tier of a tierctl source; empty for any other
source_tier() {
    TIER=""
    [[ "${REPO_ROOT##*/}" != tierctl-?* ]] || TIER="${REPO_ROOT##*/tierctl-}"
}

# manifest_rows: "id<TAB>number<TAB>path" of each object the manifests
# record in TIER, the newest archive of each id and address, the path below
# the tier, by id; a file whose header is not a manifest's is said and
# left out
manifest_rows() {
    [ -n "$TIER" ] || return 0
    set -- "$(PROG=tierctl tool_dir data)/backup"/*.manifest
    [ -f "$1" ] || return 0
    TIER="$TIER" HEADER="$TIERCTL_MANIFEST_HEADER" PROG="$PROG" LC_ALL=C awk -F '\t' -v OFS='\t' '
        FNR == 1 {
            if ($0 != ENVIRON["HEADER"]) { print ENVIRON["PROG"] ": " FILENAME ": no tierctl backup manifest" > "/dev/stderr"; nextfile }
            next
        }
        index($2, ENVIRON["TIER"] "/") == 1 && $4 ~ /^[0-9]+$/ {
            k = $1 SUBSEP $2
            if (!(k in num) || $4 + 0 > num[k]) { num[k] = $4 + 0; row[k] = $1 OFS ($4 + 0) OFS substr($2, length(ENVIRON["TIER"]) + 2) }
        }
        END { for (k in row) print row[k] }' "$@" | LC_ALL=C sort
}

# take_ids ESCAPE WORD...: of the WORDs, IDS, those the manifests record as
# ids of an object in TIER, and WORDS the others, in order; ID_ROWS the
# manifest rows of IDS. With ESCAPE=true a WORD is compared as esc writes
# it, else as it is.
take_ids() {
    local escape="$1" rows word key found
    shift
    IDS=() WORDS=() ID_ROWS=""
    source_tier
    rows=$(manifest_rows)
    for word in "$@"; do
        found=""
        if [ -n "$rows" ]; then
            key=$word
            [ "$escape" = false ] || key=$(escaped "$word")
            found=$(W="$key" LC_ALL=C awk -F '\t' '$1 "" == ENVIRON["W"] ""' <<<"$rows")
        fi
        if [ -n "$found" ]; then
            IDS+=("$word")
            ID_ROWS+="$found"$'\n'
        else
            WORDS+=("$word")
        fi
    done
    ID_ROWS=$(LC_ALL=C awk '!seen[$0]++' <<<"$ID_ROWS")
}

# missing_ids WHAT WORD...: says on stderr that no manifest records each
# WORD as an id of TIER, with the nearest id, or that this source is no
# tierctl source; returns 1 when there is a WORD
missing_ids() {
    local what="$1" word
    shift
    [ $# -gt 0 ] || return 0
    local -a known=()
    [ -z "$TIER" ] || mapfile -t known < <(manifest_rows | cut -f1 | LC_ALL=C sort -u)
    for word in "$@"; do
        if [ -z "$TIER" ]; then
            echo "$PROG: $what: no id $word: $REPO_ROOT is no tierctl source, a folder named tierctl-<tier>" >&2
        else
            echo "$PROG: $what: no object of id $word in the tierctl manifests of $TIER$(spelling_hint "$word" \
                ${known[@]+"${known[@]}"})" >&2
        fi
    done
    return 1
}

# id_entries: the index entries read on stdin that hold the objects of
# ID_ROWS, those of each one's archive at or below its path; an object its
# archive holds no file of is said on stderr, and the status is then 1
id_entries() {
    ROWS="$ID_ROWS" PROG="$PROG" LC_ALL=C awk -F '\t' '
        BEGIN {
            n = split(ENVIRON["ROWS"], r, "\n")
            for (i = 1; i <= n; i++) { split(r[i], f, "\t"); id[i] = f[1]; num[i] = f[2]; path[i] = f[3] }
        }
        {
            a = substr($2, 1, index($2, "_") - 1) + 0; hit = 0
            for (i = 1; i <= n; i++)
                if (a == num[i] && ($1 "" == path[i] "" || index($1, path[i] "/") == 1)) { held[i] = 1; hit = 1 }
            if (hit && !seen[$0]++) print
        }
        END {
            for (i = 1; i <= n; i++) if (!held[i]) {
                print ENVIRON["PROG"] ": " id[i] ": archive " num[i] ", which its manifest names, holds no file at " path[i] > "/dev/stderr"
                status = 1
            }
            exit status
        }'
}
