#!/bin/sh
# Settings → Updates → Rename Nasby's folder. An install from before 0.40.0 has its folder in APPDATA, its Docker project
# and its database called onenas. This gives all three the name nasby.
#
# updater.sh starts it (mover) in a container of its own, which nothing in here stops or removes: that has APPDATA, at the
# same path as on the NAS, and Docker's socket, and Docker starts it again after a power cut.
#
#  - Whatever can be found out beforehand is (look), and a whole backup is made, while Nasby runs as ever. Up to there a
#    "no" changes nothing.
#  - Then it's one step after the other (change). Each is written down before it's begun, in a journal beside the folder, as
#    the folder itself moves.
#  - If a step doesn't work, or this was cut short anywhere, it goes back (back). That goes by what's there, and not by how
#    far a step may have come, and can itself be cut short and begun again.
#  - Once the pages have answered under the new name, that's written down as well, and from then on it only finishes (finish).
# So it ends either way, and there's never a question which.
#
# Never two databases on one folder: that would destroy it, and Postgres's own lock doesn't reach from one container into
# another. So the containers of one project have to be seen to be gone before any of the other is started, both ways.
set -u
IN=${RENAME_IN:?}                         # APPDATA
ME=${RENAME_ME:-nasby-rename}             # this container
OLD=$IN/onenas
NEW=$IN/nasby
J=$IN/.nasby-rename                       # the journal, and what has to be known to go back
TRY=$IN/.nasby-rename-try                 # Nasby's settings as they're going to be, for Docker to read before anything is changed
MARK=${RENAME_MARK:-/began}               # in this container: it's been started before
MOUNTS=${RENAME_MOUNTS:-/proc/self/mountinfo}
TMPDIR=${TMPDIR:-/tmp}
TAB=$(printf '\t')
. "$(dirname "$0")/start_up.sh"           # start_up, webup and down, for Nasby's folder in $APP and its state in $ST

# ---------------------------------------------------------------- where it is, and what it says
# The folder with everything in it. (One that a copy was begun into, or that Docker made for another app, isn't. Nor is one with a new
# and empty Nasby in it, which the NAS's own Docker app makes when somebody starts the old project there: only in this one was it asked for.)
whole() { [ -d "$1" ] && [ ! -L "$1" ] && [ -s "$1/postgres/PG_VERSION" ] && [ -s "$1/docker-compose.yml" ] && [ -e "$1/state/rename-status.json" ]; }
here() { if whole "$NEW"; then APP=$NEW; else APP=$OLD; fi; ST=$APP/state; }
log() {
  echo "$(date -u +%FT%TZ) $*"
  here; [ ! -d "$ST" ] || echo "$(date -u +%FT%TZ) $*" >> "$ST/rename.log"
}
said_by() { tail -n 3 "$1" | tr '\n\t' '  ' | cut -c1-300; }
flush() { sync "$@" 2>/dev/null || sync; }                 # on the disk, and not only on its way there
say() {  # say STATE MESSAGE: what the page shows, and what the updater goes by
  here; [ -d "$ST" ] || return 0
  jq -n --arg s "$1" --arg m "$2" --arg at "$(date -u +%FT%TZ)" '{state:$s, message:$m, at:$at}' > "$ST/rename-status.json.tmp" \
    && flush "$ST/rename-status.json.tmp" && mv -f "$ST/rename-status.json.tmp" "$ST/rename-status.json" && flush "$ST"
}
note() { echo "$(date -u +%FT%TZ) $*" >> "$J/journal" && flush "$J/journal" "$J"; }
begun() { grep -q "^[^ ]* $1\$" "$J/journal" 2>/dev/null; }
nap() { sleep "${1:-3}"; }
must() { until "$@"; do log "It didn't work: $*. Trying again"; nap 10; done; }        # there's no page to go back to until it does

# The end, either way: the journal goes, and then this container. If Docker can't just now, it starts this once more, and that's
# all there's left to do then.
bye() {
  rm -rf "$TRY"
  # (The journal before the rest: when "end" couldn't be written, on a full disk, it would begin again from what's left of it)
  [ ! -d "$J" ] || { note end; rm -f "$J/journal"; flush "$J"; rm -rf "$J"; }
  docker rm -f "$ME" > /dev/null 2>&1 && exit 0
  nap 10; exit 1
}
no() {  # no WHY: it can't be done, and nothing has been changed
  log "$1"; forget_new
  say failed "$1 Nothing was changed."
  bye
}

# ---------------------------------------------------------------- containers
of() { docker ps -aq --no-trunc --filter "label=com.docker.compose.project=$1"; }       # all of a project's, running or not
the() { docker ps -aq --no-trunc --filter "label=com.docker.compose.project=$1" --filter "label=com.docker.compose.service=$2" --filter label=com.docker.compose.oneoff=False | head -n 1; }
take_down() {  # take_down PROJECT: its containers are stopped and removed, and seen to be gone
  n=0
  while [ $n -lt 10 ]; do
    left=$(of "$1") && [ -z "$left" ] && return 0
    # shellcheck disable=SC2086
    [ -z "$left" ] || { docker stop $left; docker rm -v $left; } >> "$ST/rename.log" 2>&1        # -v: their scratch space, never a volume with a name
    n=$((n + 1)); [ $n -lt 2 ] || nap
  done
  return 1
}
# No running container but those of this project has the database's folder. When Docker doesn't say, that isn't "none"
free_for() {  # free_for PROJECT
  for _ in 1 2 3; do                                        # one of them may end in that very moment
    run=$(docker ps -q --no-trunc) || return 1
    [ -n "$run" ] || return 0
    # shellcheck disable=SC2086
    run=$(docker inspect $run 2>/dev/null) && break; run=null
  done
  # (Kept in mind and not in a file: on a full disk it couldn't be written, and there would be no going back)
  printf '%s' "$run" | jq -e --arg p "$1" --arg a "$OLD/postgres" --arg b "$NEW/postgres" 'arrays | any(.[] | select((.Config.Labels["com.docker.compose.project"] // "") != $p) | .Mounts[]?;
    .Source == $a or .Source == $b) | not' > /dev/null
}

# ---------------------------------------------------------------- .env and the compose files
# A file with the old folder, and the settings' old names, exchanged for the new ones; every other line stays as it is. In
# .env (kind=env) the lines with old names go, once each has its new one. Prints it.
changed() {  # changed FILE env|compose
  FILE=$1 KIND=$2 OLD=$OLD NEW=$NEW NP=$NP NU=$NU ND=$ND LC_ALL=C awk '
    function first(s) { sub(/\/+$/, "", s); return s == "" || index(" \t:=,;<>|&([{\"" "\047", substr(s, length(s))) }        # a path begins after this
    function moved(s, a, b,   out, i, c, rest) {              # b for a, where that begins and ends as a folder does: not /usb/…/onenas, nor onenas-2
      out = ""
      while (a != "" && (i = index(s, a)) > 0) {
        rest = substr(s, i + length(a)); c = substr(rest, 1, 1); out = out substr(s, 1, i - 1)
        out = out (first(out) && (c == "" || index("/:,]}\"" "\047", c) || rest ~ /^[ \t\r]*(#.*)?$/) ? b : a)
        s = rest
      }
      return out s
    }
    function key(s) {
      sub(/^[ \t]*(export[ \t]+)?/, "", s)
      if (!match(s, /^[A-Za-z_][A-Za-z0-9_]*[ \t]*=/)) return ""
      s = substr(s, 1, RLENGTH); sub(/[ \t]*=$/, "", s); return s
    }
    function empty(s) { s = substr(s, index(s, "=") + 1); gsub(/[ \t\r"\047]/, "", s); return s == "" }
    BEGIN {
      old = ENVIRON["OLD"]; new = ENVIRON["NEW"]; two = substr(old, 1, length(old) - 6) "/onenas"; env = ENVIRON["KIND"] == "env"
      if (env) {
        set["COMPOSE_PROJECT_NAME"] = ENVIRON["NP"]; set["NASBY_FOLDER"] = "nasby"; set["DB_USER"] = ENVIRON["NU"]; set["DB_NAME"] = ENVIRON["ND"]
        while ((getline line < ENVIRON["FILE"]) > 0) if ((k = key(line)) != "") { there[k] = 1; if (empty(line)) says[k] = 0; else says[k] = 1 }
      }
    }
    {
      if (env) {
        k = key($0); end = $0 ~ /\r$/ ? "\r" : ""
        if (k in set) { if (!(k in done)) print k "=" set[k] end; done[k] = 1; next }
        if ($0 ~ /^# NASBY_\* is the name that counts[.] The ONENAS_\* line/) next                  # scripts/upgrade-env.sh wrote that
        sub(/Leave both as onenas[.]/, "Leave both as nasby."); sub(/an onenas folder goes inside/, "a nasby folder goes inside")
        # Left empty, a new name still means the old line for these two (docker-compose.yml). For the others empty is an answer
        if (k ~ /^NASBY_(PORT|BIND)$/ && !says[k] && says["ONENAS_" substr(k, 7)]) next
        if (k ~ /^ONENAS_/) {
          n = "NASBY_" substr(k, 8)
          if (n in set || (n in there) && !(n ~ /^NASBY_(PORT|BIND)$/ && !says[n] && says[k])) next
          sub(/ONENAS_/, "NASBY_")
        }
      }
      line = moved(moved($0, old, new), two, substr(two, 1, length(two) - 6) "nasby")      # two: with a / at the end of APPDATA there are two in a row
      line = moved(moved(line, "$APPDATA/onenas", "$APPDATA/nasby"), "${APPDATA}/onenas", "${APPDATA}/nasby")
      if (match(line, /\$\{APPDATA:?-[^}]*\}\/onenas/)) { a = substr(line, RSTART, RLENGTH); b = a; sub(/onenas$/, "nasby", b); line = moved(line, a, b) }
      gsub(/ONENAS_FOLDER:-onenas/, "NASBY_FOLDER:-nasby", line); gsub(/ONENAS_FOLDER-onenas/, "NASBY_FOLDER-nasby", line)
      gsub(/\$\{ONENAS_/, "${NASBY_", line); gsub(/\$ONENAS_/, "$NASBY_", line)
      print line
    }
    END { if (env) for (k in set) if (!(k in done)) print k "=" set[k] }' "$1"
}
split() { d=$1/$(dirname "$2"); b=$(basename "$2"); }      # split FOLDER FILE: its folder and its own name
# Those that change are written beside the ones that are there, and only take their place by name later on: that needs no room on
# the disk, and the ones from before are the very same files again if it goes back.
write_new() {
  : > "$J/files"
  { echo .env; echo docker-compose.override.yml; echo state/drives.compose.yml; echo state/addons.compose.yml
    sed -n 's/^COMPOSE_FILE=//p' "$OLD/.env" | tail -n 1 | tr -d "\r\"'" | tr ':' '\n'; } | sort -u > "$J/named"
  while read -r f; do
    case "$f" in docker-compose.yml|*/*/*|/*|..*|'') continue ;; */*) case "$f" in state/*) ;; *) continue ;; esac ;; esac
    [ -f "$OLD/$f" ] || continue
    split "$OLD" "$f"; kind=compose; [ "$f" != .env ] || kind=env
    cp -p "$OLD/$f" "$d/.nasby-new-$b" && changed "$OLD/$f" $kind > "$d/.nasby-new-$b" || return 1
    if cmp -s "$OLD/$f" "$d/.nasby-new-$b"; then rm -f "$d/.nasby-new-$b"; else flush "$d/.nasby-new-$b"; echo "$(cksum < "$OLD/$f") $f" >> "$J/files"; fi
  done < "$J/named"
  flush "$J/files"
}
forget_new() { here; rm -f "$APP"/.nasby-new-* "$ST"/.nasby-new-*; }
use_new() {
  while read -r sum size f; do
    split "$NEW" "$f"
    [ "$(cksum < "$d/$b")" = "$sum $size" ] || { echo "$f was changed by somebody in the meantime"; return 1; }
    mv "$d/$b" "$d/.nasby-was-$b" && mv "$d/.nasby-new-$b" "$d/$b" || { echo "$f couldn't be changed"; return 1; }
  done < "$J/files"
  flush "$NEW/.env" "$NEW" "$NEW/state"
}
use_was() {
  here
  while read -r _ _ f; do
    split "$APP" "$f"
    [ ! -e "$d/.nasby-was-$b" ] || mv -f "$d/.nasby-was-$b" "$d/$b" || return 1
  done < "$J/files"
  flush "$APP/.env" "$APP" "$APP/state"
}
# What Docker makes of the settings as they'll be, in a folder of links: nothing in Nasby's own is touched for it
try_new() {
  rm -rf "$TRY"; mkdir -m 700 "$TRY" "$TRY/state" || return 1
  for p in "$OLD"/* "$OLD"/.[!.]* "$OLD"/state/*; do
    [ -e "$p" ] || continue
    f=${p#"$OLD"/}
    case "$f" in
      state|.nasby-new-*) ;;
      .env|*.yml|*.yaml) cp -p "$p" "$TRY/$f" || return 1 ;;
      *) ln -s "$p" "$TRY/$f" || return 1 ;;
    esac
  done
  while read -r _ _ f; do split "$OLD" "$f"; cat "$d/.nasby-new-$b" > "$TRY/$f" || return 1; done < "$J/files"
  read_settings "$TRY"
}
# (Compose writes every $ twice in what it prints, so that it could be read in again: a password can have one)
read_settings() {
  got=$(cd "$1" && docker compose config --format json 2>> "$OLD/state/rename.log") && [ -n "$got" ] || return 1
  printf '%s' "$got" | sed 's/\$\$/$/g'
}
# Both ways of reading them have to come to the same thing but for the names: the ports, every folder that's mounted, the
# settings each container is given. Prints where they don't, without saying what's in there.
differ() {  # differ NOW THEN
  { printf '%s\n' "$1"; printf '%s\n' "$2"; } | jq -rs --arg in "$IN" --arg old "$OLD" --arg new "$NEW" --arg try "$TRY" --arg p "$NP" --arg u "$NU" --arg d "$ND" '
    def first: sub("/+$"; "") | . == "" or test("[\\s:=,;<>|&(\\[{\"\u0027]$");
    def swap($a; $b): split($a) | reduce .[1:][] as $x (.[0] // ""; . + (if first and ($x | . == "" or startswith("/") or startswith(":")) then $b else $a end) + $x);
    def moved($a; $b): walk(if type == "string" then swap($a; $b) else . end);
    def env: (. // {}) as $e | $e | with_entries(select(.key | test("^(COMPOSE_(PROJECT_NAME|FILE)|DB_(USER|NAME)|(NASBY|ONENAS)_(FOLDER|PORT|BIND)|POSTGRES_(USER|DB)|PG(USER|DATABASE)|DATABASE_URL)$") | not))
      | with_entries(.key as $k | ($k | sub("^ONENAS_"; "NASBY_")) as $n | select($k == $n or ($e | has($n) | not)) | .key = $n);
    def clean: split("/") | reduce .[] as $x ([]; if $x == "." or ($x == "" and . != []) then . elif $x == ".." and length > 1 then .[:-1] else . + [$x] end) | join("/");
    def places: .services[] |= if .volumes then .volumes |= map(if .source then .source |= clean else . end) else . end;
    def part: {environment: (.environment | env), ports, volumes, command, entrypoint, user, privileged, network_mode, image: (if .build then null else .image end)};
    def urls: [.services[].environment // {} | .DATABASE_URL // empty] | unique;
    (.[0] | places | moved($old; $new) | moved($in + "//onenas"; $in + "//nasby")) as $now | (.[1] | places | moved($try; $new)) as $then | $then.services.db.environment as $db
    | ([($now.services + $then.services) | keys[] as $s | ($now.services[$s] // {} | part) as $a | ($then.services[$s] // {} | part) as $b
        | $a | keys[] | select($a[.] != $b[.]) | "\($s): \(.)"]
      + (if $then.name == $p and $db.POSTGRES_USER == $u and $db.POSTGRES_DB == $d and $db.POSTGRES_PASSWORD == $now.services.db.environment.POSTGRES_PASSWORD
            and ($then | urls) == ["postgresql://\($u):\($db.POSTGRES_PASSWORD)@db:5432/\($d)"] then [] else ["the name of the database or the project"] end)
      + (if ($then | moved($old; $new)) != $then then ["a folder that still goes by the old name"] else [] end)
      ) | unique | join(", ")'
}

# ---------------------------------------------------------------- the database
# psql as this user in the database's own container, where it needs no password (that's given all the same: pg_hba.conf may have been changed)
sql() { u=$1; shift; docker exec -i -e PGPASSWORD "$DB" psql -X -q -At -v ON_ERROR_STOP=1 -U "$u" -d postgres "$@"; }
who() { for w in "$U" "$NU"; do [ "$(echo 'SELECT 1;' | sql "$w" 2>/dev/null)" != 1 ] || { echo "$w"; return 0; }; done; return 1; }
answers() { n=0; until who > /dev/null; do n=$((n + 1)); [ $n -lt 60 ] || return 1; nap; done; }
# By which it's known to be the same one, wherever its folder is and whatever it's called
number() { printf '%s\n' "SELECT system_identifier || '/' || (SELECT oid FROM pg_database WHERE datname = :'d') FROM pg_control_system();" | sql "$1" -v d="$2" 2>/dev/null; }
# Gives the database, what a restore kept of the one before it, and the user their other names: all of them at once or none.
# Nobody can rename the user they've come as, so somebody else is made for it, for as long as it takes.
names() {  # names DATABASE USER NEW-DATABASE NEW-USER
  [ "$1 $2" != "$3 $4" ] || return 0
  w=$(who) || return 1
  sql "$w" <<'SQL' || return 1
\getenv pw PGPASSWORD
SELECT format('CREATE ROLE nasby_rename') WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'nasby_rename') \gexec
SELECT format('ALTER ROLE nasby_rename SUPERUSER LOGIN PASSWORD %L', :'pw') \gexec
SQL
  sql nasby_rename -v d="$1" -v u="$2" -v nd="$3" -v nu="$4" > /dev/null <<'SQL' || return 1
\getenv pw PGPASSWORD
SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE backend_type = 'client backend' AND pid <> pg_backend_pid();
BEGIN;
SELECT format('ALTER DATABASE %I RENAME TO %I', :'d' || s, :'nd' || s) FROM unnest(ARRAY['', '_before_restore', '_older', '_restoring']) s
  WHERE :'d' <> :'nd' AND EXISTS (SELECT FROM pg_database WHERE datname = :'d' || s) \gexec
SELECT format('ALTER ROLE %I RENAME TO %I', :'u', :'nu') WHERE :'u' <> :'nu' AND EXISTS (SELECT FROM pg_roles WHERE rolname = :'u') \gexec
SELECT format('ALTER ROLE %I PASSWORD %L', :'nu', :'pw') \gexec
COMMIT;
SQL
  echo 'DROP ROLE IF EXISTS nasby_rename;' | sql "$4" || return 1
  [ -n "$(number "$4" "$3")" ]
}

# ---------------------------------------------------------------- can it be done?
# What else is under way, or asked for and not begun. The updater does nothing else for as long as this is at it, so what isn't
# under way now won't begin; but for a restore, and a backup at night (change looks once more).
doing() {
  is() { [ "$(jq -r '.state // ""' "$ST/$1" 2>/dev/null)" = "$2" ]; }
  if [ -e "$ST/update-request.json" ] || is update-status.json running; then echo "An update of Nasby"
  elif [ -e "$ST/system-refresh-now" ] || is system-refresh.json running; then echo "The refresh of the system tools"
  elif [ -e "$ST/chip-request" ] || [ "$(cat "$ST/chip-status" 2>/dev/null)" = building ]; then echo "Building the worker for the graphics chip"
  elif [ -e "$ST/drives-request" ] || [ -e "$ST/drives-doing" ]; then echo "A change of the drives and folders"
  elif [ -e "$ST/addons-request" ] || [ -e "$ST/addons-pulling" ]; then echo "A change of the add-ons' servers"
  elif [ -e "$ST/restore-request" ] || [ -e "$ST/restore-swap" ] || is restore-status.json running || is restore-status.json swapped; then echo "Restoring a backup"
  elif [ -e "$ST/backup-request" ] || [ -e "$ST/verify-request" ] || { is backup-status.json running && [ -e "$ST/backup-busy" ]; }; then echo "A backup"
  fi
}
in_it() {  # what's mounted at this folder or in it
  AT=$(printf %s "$1" | sed 's/\\/\\134/g; s/ /\\040/g') awk '$5 == ENVIRON["AT"] || index($5, ENVIRON["AT"] "/") == 1 { print $5; exit }' "$MOUNTS"
}
new_name() { case "$1" in onenas|hub) echo nasby ;; *) echo "$1" ;; esac; }          # hub: from before 0.1.0. Any other name was somebody's choice
OWN='["db", "tika", "worker", "web", "intake", "updater", "health", "backup"]'
GB=1048576                                # in kilobytes, as df counts

look() {
  say running "Checking that it can be done"
  whole "$OLD" || no "Nasby's folder isn't a plain folder at $OLD with its database in it, so it can't be renamed from here."
  if [ -e "$NEW" ] || [ -L "$NEW" ]; then no "There's something called nasby in $IN already. Move it away or give it another name, then try again."; fi
  at=$(in_it "$OLD"); [ -z "$at" ] || no "A drive or a folder is mounted at $(printf %s "$at" | sed 's/\\040/ /g'), and would lose its place."
  at=$(doing); [ -z "$at" ] || no "$at is under way. Try again when that's done."

  now=$(read_settings "$OLD") || no "Docker can't read Nasby's settings: $(said_by "$OLD/state/rename.log")"
  { read -r P; read -r U; read -r D; read -r at; } <<EOF
$(printf '%s' "$now" | jq -r '.name, .services.db.environment.POSTGRES_USER, .services.db.environment.POSTGRES_DB, (.services.db.volumes[] | select(.target == "/var/lib/postgresql/data") | .source | gsub("/+"; "/"))')
EOF
  PGPASSWORD=$(printf '%s' "$now" | jq -r '.services.db.environment.POSTGRES_PASSWORD // ""'); export PGPASSWORD
  [ -n "$PGPASSWORD" ] || no "There's no password for the database in .env."
  [ "$at" = "$OLD/postgres" ] || no "Nasby's database is at $at, and not in Nasby's folder."
  NP=$(new_name "$P"); NU=$(new_name "$U"); ND=$(new_name "$D")

  all=$(of "$P") && [ -n "$all" ] || no "Docker doesn't list Nasby's containers."
  # shellcheck disable=SC2086
  docker inspect $all > "$J/containers.json" 2>/dev/null || no "Docker doesn't say how Nasby's containers are."
  at=$(jq -r --argjson own "$OWN" --argjson now "$now" --slurpfile more "$OLD/state/addons.compose.yml" '
    def l($k): .Config.Labels["com.docker.compose." + $k] // ""; def n: .Name | ltrimstr("/");
    def up($s): any(.[]; l("service") == $s and l("oneoff") != "True" and .State.Running and ((.State.Health.Status // "healthy") == "healthy"));
    (($more[0].services // {} | keys) + $own) as $known
    | [ (.[] | select(l("oneoff") == "True" and .State.Running) | "\(n) is still running. Try again in a few minutes."),
        (.[] | l("service") as $s | select(l("oneoff") != "True" and ($now.services | has($s) | not))
          | "The container \(n) belongs to Nasby, but docker-compose.yml doesn’t name it any more, so it couldn’t be started again. Remove it in your Docker app, then try again."),
        (.[] | . as $c | .Mounts[]? | select(.Type == "volume" and ((.Name // "" | test("^[0-9a-f]{64}$") | not) or ($c | l("service") as $s | $known | index($s) == null)))
          | "\($c | n) keeps its data in a Docker volume, which goes by the old name and can’t be renamed."),
        (if up("db") and up("web") then empty else "Nasby’s pages or its database aren’t running as they should." end),
        (if up("backup") then empty else "The backup service isn’t running, and nothing is renamed without a backup." end) ] | .[0] // ""' "$J/containers.json") \
    || no "Docker doesn't say how Nasby's containers are."
  [ -z "$at" ] || no "$at"
  free_for "$P" || no "Another container uses Nasby's database folder."
  if [ "$NP" != "$P" ]; then
    left=$(of "$NP") && [ -z "$left" ] || no "There are containers of another project called $NP already. Remove them in your Docker app, then try again."
  fi
  # The very image each part runs with now. They get the new project's names, so that nothing has to be built or fetched
  : > "$J/images"
  for s in $(printf '%s' "$now" | jq -r '.services | to_entries[] | select(.value.build) | .key'); do
    i=$(jq -r --arg s "$s" 'first(.[] | select(.Config.Labels["com.docker.compose.service"] == $s and .Config.Labels["com.docker.compose.oneoff"] != "True") | "\(.Image) \(.Config.Image)") // ""' "$J/containers.json")
    [ -n "$i" ] || i="$P-$s $P-$s"                          # it has no container: switched off, say
    docker image inspect "${i%% *}" > /dev/null 2>&1 || no "The image that Nasby's $s runs with isn't on the NAS any more. Run install.sh once, then try again."
    echo "$s $i" >> "$J/images"
  done

  write_new || no "The new settings couldn't be written into $OLD. Is the disk full?"
  new=$(try_new) || no "Docker can't read the settings as they would be: $(said_by "$OLD/state/rename.log")"
  at=$(differ "$now" "$new") || at="it couldn't be compared"
  [ -z "$at" ] || no "There's something in .env or docker-compose.override.yml that can't be carried over ($at)."
  rm -rf "$TRY"

  DB=$(the "$P" db); BK=$(the "$P" backup)
  SAME=$(number "$U" "$D"); [ -n "$SAME" ] || no "The database doesn't answer to the name in .env."
  at=$(sql "$U" -v u="$U" -v nu="$NU" -v d="$D" -v nd="$ND" <<'SQL'
SELECT 'There is a user called ' || :'nu' || ' in the database already.' WHERE :'u' <> :'nu' AND EXISTS (SELECT FROM pg_roles WHERE rolname = :'nu')
UNION ALL SELECT 'There is a database called ' || datname || ' already.' FROM pg_database WHERE :'d' <> :'nd' AND datname IN (:'nd', :'nd' || '_before_restore', :'nd' || '_older', :'nd' || '_restoring')
UNION ALL SELECT 'The database''s user may not rename anything.' WHERE (:'u', :'d') <> (:'nu', :'nd') AND NOT EXISTS (SELECT FROM pg_roles WHERE rolname = current_user AND rolsuper)
LIMIT 1;
SQL
) || no "The database doesn't say what's in it."
  [ -z "$at" ] || no "$at"
  # Room for the backup, and for the whole database once more: that's how it's seen whether the backup can be read back
  size=$(printf '%s\n' "SELECT pg_database_size(:'d') / 1024;" | sql "$U" -v d="$D")
  data=$(docker exec "$DB" df -Pk /var/lib/postgresql/data | tail -n 1); backups=$(docker exec "$BK" df -Pk /backups | tail -n 1)
  at=$(printf '%s\n%s\n' "$data" "$backups" | awk -v size="$size" -v gb=$GB '{ disk[NR] = $1; free[NR] = $(NF - 2) }
    END { need = size * 1.1 + gb / 4; if (disk[1] == disk[2]) need = 2 * need
          low = free[1] < free[2] ? free[1] : free[2]; if (size == "" || low < need) printf "%.1f GB, and there are %.1f", need / gb, low / gb }')
  [ -z "$at" ] || no "There isn't enough room for the backup that's made first: it takes $at."
  # ($IN is for install.sh, which can have this container made again)
  printf '%s\n' "$IN" "$P" "$NP" "$U" "$NU" "$D" "$ND" "$SAME" > "$J/names" && flush "$J/names" "$J/images" "$J" || no "Nasby can't write into $IN."
}
known() { { read -r _; read -r P; read -r NP; read -r U; read -r NU; read -r D; read -r ND; read -r SAME; } < "$J/names"; }

# ---------------------------------------------------------------- the backup
# Asks the backup service for something and waits for how it ended. It has as long as it needs, while it says it's there
ask_backup() {  # ask_backup REQUEST FILE ENDED: jq's test of whether what's in FILE is the end of it
  t=$(date -u +%FT%TZ); began=$(date +%s)
  : > "$ST/$1"
  while :; do
    nap
    end=$(jq -c --arg t "$t" "select(.at >= \$t) | select($3)" "$ST/$2" 2>/dev/null)
    [ -z "$end" ] || return 0
    alive=$(cat "$ST/backup-alive" 2>/dev/null); case "$alive" in ''|*[!0-9]*) alive=$began ;; esac
    s=$(date +%s)
    [ $((s - alive)) -lt 300 ] && [ $((s - began)) -lt 14400 ] || { rm -f "$ST/$1"; no "The backup that's made first didn't get done."; }
  done
}
backup() {
  here
  say running "Making a backup first. You can go on using Nasby"
  ask_backup backup-request backup-status.json '.state == "done" or .state == "failed"'
  [ "$(printf '%s' "$end" | jq -r .state)" = done ] || no "The backup that's made first didn't work: $(printf '%s' "$end" | jq -r .message)."
  dump=$(printf '%s' "$end" | jq -r .file)
  say running "Checking the backup. You can go on using Nasby"
  ask_backup verify-request backup-verify.json true
  printf '%s' "$end" | jq -e --arg f "$dump" '.ok and .file == $f' > /dev/null || no "The backup that's made first can't be read back: $(printf '%s' "$end" | jq -r .message)."
}

# ---------------------------------------------------------------- the change itself
fail() { log "$1"; back "$1"; }
folder() {  # folder FROM TO: one step for the disk
  [ ! -e "$2" ] && [ ! -L "$2" ] || return 1
  # Where a disk can't do it in one step, mv copies instead, and could be cut short with half the database in each place. So
  # it may not write a single byte: then that fails, and the folder is where it was.
  at=$( (ulimit -f 0; mv "$1" "$2") 2>&1)
  flush "$IN"
  whole "$2" && [ ! -e "$1" ] && return 0
  log "The folder stayed where it was: $at"; return 1
}
networks() { docker network ls -q --filter "label=com.docker.compose.project=$1" 2>/dev/null | while read -r i; do docker network rm "$i" > /dev/null 2>&1; done; }      # one that somebody else is in stays
change() {
  here
  say running "Renaming. Nasby is away for about a minute"
  note stop || fail "Nasby can't write into $IN."
  docker stop "$BK" > /dev/null 2>&1                       # first: from here on it can't begin a restore
  at=$(doing); [ -z "$at" ] || fail "$at was started in the meantime."
  # The add-ons' servers before the pages: what's still open in the Document editor is saved through those
  all=$(of "$P") || fail "Docker doesn't answer."
  # shellcheck disable=SC2086
  for s in $(docker inspect $all 2>/dev/null | jq -r --argjson own "$OWN" '.[] | select(.State.Running and (.Config.Labels["com.docker.compose.service"] as $s | $own | index($s) == null)) | .Id'); do
    docker stop -t 60 "$s" >> "$ST/rename.log" 2>&1
  done
  # shellcheck disable=SC2046,SC2086
  docker stop $(printf '%s\n' $all | grep -vx "$DB") >> "$ST/rename.log" 2>&1 || fail "Nasby's containers couldn't be stopped: $(said_by "$ST/rename.log")"

  note names || fail "Nasby can't write into $IN."
  n=0
  until names "$D" "$U" "$ND" "$NU" 2>> "$ST/rename.log"; do          # somebody may not have left in time
    n=$((n + 1)); [ $n -lt 3 ] || fail "The database couldn't be renamed: $(said_by "$ST/rename.log")"
    nap
  done

  note remove || fail "Nasby can't write into $IN."
  take_down "$P" || fail "Nasby's containers couldn't be removed: $(said_by "$ST/rename.log")"
  networks "$P"
  free_for none || fail "Another container uses Nasby's database folder."

  note folder || fail "Nasby can't write into $IN."
  if [ -e "$NEW" ] || [ -L "$NEW" ]; then fail "Something called nasby has been put into $IN in the meantime."; fi
  folder "$OLD" "$NEW" || fail "The folder couldn't be renamed on this disk."

  note files || fail "Nasby can't write into $IN."
  at=$(use_new) || fail "$at."

  note images || fail "Nasby can't write into $IN."
  here
  while read -r s i name; do
    [ "$NP" = "$P" ] || docker tag "$i" "$NP-$s" >> "$ST/rename.log" 2>&1 || fail "Docker couldn't rename the image $name."
  done < "$J/images"

  note start || fail "Nasby can't write into $IN."
  free_for none || fail "Another container uses Nasby's database folder."
  start_up "" "$ST/rename.log" docker compose up -d || fail "Docker didn't start Nasby under its new name: $(said_by "$ST/rename.log")"
  cd "$APP" || fail "Nasby's folder isn't there."
  webup && ! down || fail "Nasby didn't answer under its new name."
  cd /
  DB=$(the "$NP" db)
  [ "$(number "$NU" "$ND")" = "$SAME" ] || fail "It wasn't the same database that came up."
  note moved || fail "Nasby can't write into $IN."
  finish
}

# ---------------------------------------------------------------- how it ends
finish() {
  known; here; log "It's called nasby now"
  rm -f "$NEW"/.nasby-was-* "$ST"/.nasby-was-*; forget_new
  if [ "$NP" != "$P" ]; then
    while read -r _ _ name; do case "$name" in "$P"[-_]*) docker image rm "$name" > /dev/null 2>&1 ;; esac; done < "$J/images"        # the name alone: the image has the new one too
  fi
  # A new NAS is set up with the .env beside a backup, and the ones there are name a folder that's gone
  : > "$ST/backup-request"
  rm -f "$ST/rename-offer.json"
  say done "Nasby's folder is called nasby now."
  bye
}

folder_back() {
  whole "$OLD" || {
    [ ! -d "$NEW/onenas" ] || ! whole "$NEW/onenas" || { mv "$NEW/onenas" "$OLD"; flush "$IN"; whole "$OLD"; return; }       # something made a nasby folder in that very moment
    [ -e "$NEW" ] || ! whole "$OLD/nasby" || { mv "$OLD/nasby" "$NEW"; flush "$IN"; }      # or, on the way back, one called onenas
    whole "$NEW" || return 1                               # the disk isn't there yet
    here; take_down "$P" || return 1                       # somebody has started the old project meanwhile, on a new and empty database
    if [ -e "$OLD" ] || [ -L "$OLD" ]; then
      # Made since, by an app that has a folder in there (Docker makes what it's to mount). Empty folders go, anything else is only put aside
      find "$OLD" -depth -type d -exec rmdir {} \; 2>/dev/null
      if [ -e "$OLD" ] || [ -L "$OLD" ]; then
        aside=$OLD-$(date +%s); mv "$OLD" "$aside" || return 1
        log "Something had made another folder called onenas. It's called $aside now"
      fi
    fi
    folder "$NEW" "$OLD" || return 1
  }
  # What a copy that was refused has left: folders, and files with nothing in them
  [ ! -d "$NEW" ] || [ -L "$NEW" ] || [ -n "$(find "$NEW" -type f -size +0 | head -n 1)" ] || rm -rf "$NEW"
  here
}
database_back() {
  free_for "$P" || return 1
  PGPASSWORD=$(read_settings "$OLD" | jq -r '.services.db.environment.POSTGRES_PASSWORD // ""'); export PGPASSWORD
  [ -n "$PGPASSWORD" ] || return 1
  (cd "$APP" && docker compose up -d --no-deps db) >> "$ST/rename.log" 2>&1 || return 1
  DB=$(the "$P" db); [ -n "$DB" ] && answers || return 1
  # (Where it has its name still, or again, it's left alone)
  [ "$(number "$U" "$D")" = "$SAME" ] || names "$ND" "$NU" "$D" "$U" 2>> "$ST/rename.log" || return 1
  echo 'DROP ROLE IF EXISTS nasby_rename;' | sql "$U" 2>> "$ST/rename.log" || return 1
  [ "$(number "$U" "$D")" = "$SAME" ]
}
nasby_back() {
  last=last; [ $n_back -ge 3 ] || last=""                  # leaving out every drive only when nothing else helps
  free_for "$P" && start_up "$last" "$ST/rename.log" docker compose up -d || return 1
  (cd "$APP" && webup)
}
back() {  # back WHY
  [ -s "$J/why" ] || { echo "$1" > "$J/why"; flush "$J/why" "$J"; }          # the first reason, also when this is cut short as well
  if ! begun stop; then no "$(cat "$J/why")"; fi
  log "Going back"; note back
  known; here
  if begun start; then
    must take_down "$NP"
    [ "$NP" = "$P" ] || networks "$NP"
  fi
  ! begun files || must use_was
  ! begun folder || must folder_back
  here
  ! begun names || must database_back
  n_back=0
  until nasby_back; do
    n_back=$((n_back + 1)); log "Nasby hasn't started again yet"
    # The updater goes on trying from here (bring_back, in updater.sh)
    [ $n_back -lt 10 ] || { (cd "$APP" && docker compose up -d --no-deps updater) >> "$ST/rename.log" 2>&1 && break; }
    nap 20
  done
  if [ "$NP" != "$P" ] && begun images; then
    while read -r s _; do docker image rm "$NP-$s" > /dev/null 2>&1; done < "$J/images"
  fi
  forget_new
  say failed "$(cat "$J/why") So Nasby went back to its old folder, with everything in it."
  bye
}

# ---------------------------------------------------------------- from the top
# With neither folder there, the disk they're on isn't (yet): it's locked with a password, say, and the NAS has just been
# turned on. Docker looks for it again when it starts this container the next time. (One that's there and isn't whole, as it's a
# link, or its database is, isn't waited for: look says so.)
[ -e "$OLD/state/rename-status.json" ] || whole "$NEW" || whole "$NEW/onenas" || whole "$OLD/nasby" || { echo "Nasby's folder isn't in $IN. Waiting for its disk"; nap 30; exit 1; }
again=${RENAME_AGAIN:-}; [ ! -e "$MARK" ] || again=1
: > "$MARK"; flush "$MARK"
if [ -s "$J/journal" ]; then
  if ! begun end; then
    if begun moved; then finish; fi
    back "The NAS was turned off or restarted in the middle of it."
  fi
  [ -z "$again" ] || bye
  rm -rf "$J"                              # what's left of the last time, which ended
elif [ -n "$again" ]; then
  here; [ "$(jq -r '.state // ""' "$ST/rename-status.json" 2>/dev/null)" != running ] || say failed "The NAS was turned off or restarted in the middle of it. Nothing was changed."
  bye
fi
here; : > "$ST/rename.log"
rm -rf "$J"; mkdir -m 700 "$J" && flush "$IN" && note asked || no "Nasby can't write into $IN."
look
backup
change
