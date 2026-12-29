#!/bin/sh
# Brings an older Nasby .env up to date. install.sh and the updater run it before every
# (re)build, so it must be safe to run again and again. Usage: sh upgrade-env.sh /path/to/nasby
#
# - Settings named HUB_* before 0.1.0 are renamed to ONENAS_* (same value).
# - Every ONENAS_* setting (the names before 0.40.0) also gets a NASBY_* line with the same value. The
#   ONENAS_* line stays, so that an update that fails can go back to the version before. NASBY_* counts.
# - An install from before 0.40.0 keeps its folder, Docker project and database, called onenas (or
#   "hub", before 0.1.0): they're written down here, as docker-compose.yml's defaults are nasby now.
#   Postgres only reads the name from docker-compose the first time it starts, so without this an
#   update couldn't connect.
# - BACKUP_DIR is written out in full (APPDATA/<folder>/backups unless it's set). docker-compose
#   paths must be absolute: the in-app updater runs compose from inside its own container, where
#   a relative path would point somewhere else on the NAS.
# - Run by the in-app updater of an install from before 0.2.0, it also starts the backup
#   service, which that updater doesn't know about.
set -eu
DIR=${1:-.}
ENVF="$DIR/.env"
[ -f "$ENVF" ] || exit 0

has() { grep -q "^$1=" "$ENVF"; }
get() { sed -n "s/^$1=//p" "$ENVF" | tail -1; }
says() { [ -n "$(get "$1")" ]; }      # a line that's left empty says nothing: docker-compose.yml's default counts there
# In place: `sed -i` makes a new file, and the backup container, which has this very file mounted,
# would go on backing up the old one
edit() { T=$(mktemp) && sed "$1" "$ENVF" > "$T" && cat "$T" > "$ENVF"; rm -f "$T"; }
add() { printf '%s=%s\n' "$1" "$2" >> "$ENVF"; }

[ -z "$(tail -c 1 "$ENVF")" ] || echo >> "$ENVF"      # a last line without its end would run into what's added

# From before 0.40.0? Then docker-compose.yml took the name onenas for granted wherever .env doesn't say.
# A NASBY_* line alone doesn't make it a new one: somebody may have added it by hand before the update, or
# this was cut off after writing it. NASBY_FOLDER does: it's in .env from the start, or written last of all.
APPDATA_V=$(get APPDATA)
old=""
if grep -qE '^(ONENAS_|HUB_|COMPOSE_PROJECT_NAME=onenas$)' "$ENVF"; then old=1
elif ! says NASBY_FOLDER; then
  if has COMPOSE_FILE || [ -f "$DIR/postgres/PG_VERSION" ] || [ -f "$APPDATA_V/onenas/postgres/PG_VERSION" ]; then old=1; fi
fi

# A database from before 0.1.0 is called "hub": .env had HUB_* settings then, or nothing from since.
db=nasby
if [ -n "$old" ]; then
  db=onenas
  if [ -f "$DIR/postgres/PG_VERSION" ] && ! says DB_USER && ! says DB_NAME; then
    if grep -q '^HUB_' "$ENVF" || ! grep -qE '^(ONENAS_|NASBY_FOLDER=)' "$ENVF"; then db=hub; fi
  fi
fi
says DB_USER || add DB_USER "$db"
says DB_NAME || add DB_NAME "$db"

for k in PORT BIND FOLDER URL; do
  if has "HUB_$k"; then
    has "ONENAS_$k" || add "ONENAS_$k" "$(get "HUB_$k")"
    edit "/^HUB_$k=/d"
  fi
done

NOTE="# NASBY_* is the name that counts. The ONENAS_* line with the same ending is only for going back to a version before 0.40.0."
for k in $(sed -n 's/^ONENAS_\([A-Z0-9_]*\)=.*/\1/p' "$ENVF"); do
  if ! has "NASBY_$k"; then
    grep -qxF "$NOTE" "$ENVF" || printf '%s\n' "$NOTE" >> "$ENVF"
    add "NASBY_$k" "$(get "ONENAS_$k")"
  fi
done

# The folder and the Docker project, so that no default ever decides where an install's data is
if ! says COMPOSE_PROJECT_NAME; then
  if [ -n "$old" ]; then add COMPOSE_PROJECT_NAME onenas; else add COMPOSE_PROJECT_NAME nasby; fi      # onenas: from before 0.40.0
fi
FOLDER=$(get NASBY_FOLDER)
if [ -z "$FOLDER" ]; then
  FOLDER=$(get ONENAS_FOLDER)
  [ -n "$FOLDER" ] || if [ -n "$old" ]; then FOLDER=onenas; else FOLDER=nasby; fi      # onenas: from before 0.40.0
  add NASBY_FOLDER "$FOLDER"
fi

if ! has BACKUP_DIR; then
  if [ -n "$APPDATA_V" ]; then add BACKUP_DIR "$APPDATA_V/$FOLDER/backups"
  elif [ -n "$old" ]; then add BACKUP_DIR /volume1/docker/onenas/backups      # where an install from before 0.40.0 put them
  fi
fi

# Running as the share's owner (PUID)? Then the group that may use the graphics chip (it converts
# video for the Library) has to be named. Only seen from the NAS itself, not from the updater.
if [ -n "$(get PUID)" ] && ! has RENDER_GID; then
  for r in /dev/dri/renderD*; do
    [ -e "$r" ] && G=$(stat -c %g "$r" 2>/dev/null) && [ -n "$G" ] && add RENDER_GID "$G" && break
  done
fi

# The volumes besides the main folder (Settings → Drives & folders) are mounted from
# state/drives.compose.yml, which the updater writes. COMPOSE_FILE makes every `docker compose`
# in this folder read it (and docker-compose.override.yml, if you have one). A COMPOSE_FILE you
# set yourself, not starting with docker-compose.yml, is left alone.
mkdir -p "$DIR/state"
# Tika runs as a user of its own, which has to be able to read its settings
[ ! -d "$DIR/tika" ] || { chmod 755 "$DIR/tika" && chmod 644 "$DIR"/tika/*.json; } 2>/dev/null || true

# The document reader, sized to this NAS: how many files it reads at once (READER_CLIENTS, 1 to 4, to
# set your own) and the most memory it and the database may take (READER_MEMORY, DB_MEMORY_MAX). The
# three below are worked out again on every run, so they follow a new processor or more memory.
mb() {   # 1g, 1536m, 256MB, 2GB -> megabytes; anything else -> the second argument
  v=$(printf %s "$1" | tr 'A-Z' 'a-z' | sed 's/b$//'); n=${v%[mg]}
  case "$n" in ''|*[!0-9]*) echo "$2"; return;; esac
  case "$v" in *g) echo $((n * 1024));; *m) echo "$n";; *) echo "$2";; esac
}
CORES=$(nproc 2>/dev/null || grep -c '^processor' /proc/cpuinfo 2>/dev/null || echo 4)
MEM=$(awk '/^MemTotal:/ {print int($2 / 1024)}' /proc/meminfo 2>/dev/null || true); MEM=${MEM:-8192}
N=$(get READER_CLIENTS)
case "$N" in 1|2|3|4) ;; *)
  if [ "$CORES" -ge 12 ]; then N=4; elif [ "$CORES" -ge 8 ]; then N=3; elif [ "$CORES" -ge 3 ]; then N=2; else N=1; fi
  FIT=$(( MEM / 4096 )); [ "$FIT" -ge 1 ] || FIT=1          # about 4 GB of this NAS's memory for each
  [ "$N" -le "$FIT" ] || N=$FIT;;
esac
RC=tika-config.json; [ "$N" = 2 ] || RC="tika-config-$N.json"
[ -f "$DIR/tika/$RC" ] || RC=tika-config.json
HEAP=$(mb "$(get TIKA_MEMORY)" 1024)
RL=$(get READER_MEMORY); [ -n "$RL" ] || RL="$(( N * (HEAP + 700) + 1000 ))m"       # each reader's own memory, what it needs around it, and the scanned pages' OCR
DL=$(get DB_MEMORY_MAX); if [ -z "$DL" ]; then D=$(( $(mb "$(get DB_MEMORY)" 256) * 2 + 2048 )); [ "$D" -ge 4096 ] || D=4096; DL="${D}m"; fi
for kv in "READER_CONFIG=$RC" "READER_LIMIT=$RL" "DB_LIMIT=$DL"; do
  k=${kv%%=*}
  if ! has "$k"; then add "$k" "${kv#*=}"; elif [ "$(get "$k")" != "${kv#*=}" ]; then edit "s|^$k=.*|$kv|"; fi
done
[ -f "$DIR/state/drives.compose.yml" ] || printf '{"services": {}}\n' > "$DIR/state/drives.compose.yml"
# Add-ons' own containers (the updater writes it: addons_apply in updater/updater.sh)
[ -f "$DIR/state/addons.compose.yml" ] || printf '{"services": {}}\n' > "$DIR/state/addons.compose.yml"
CF="docker-compose.yml"
[ -f "$DIR/docker-compose.override.yml" ] && CF="$CF:docker-compose.override.yml"
CF="$CF:state/drives.compose.yml:state/addons.compose.yml"
if ! has COMPOSE_FILE; then add COMPOSE_FILE "$CF"
elif [ "$(get COMPOSE_FILE)" != "$CF" ] && get COMPOSE_FILE | grep -q '^docker-compose.yml'; then edit "s|^COMPOSE_FILE=.*|COMPOSE_FILE=$CF|"
fi

# Inside the updater container (Nasby's folder is mounted at /app, with Docker's socket). This file
# comes from the new version, so what's here works even when the updater itself is an older one.
if [ "$DIR" = /app ] && [ -S /var/run/docker.sock ] && command -v docker >/dev/null 2>&1; then
  cd "$DIR"
  # The database and Tika: Docker only recreates them when their settings in docker-compose.yml
  # changed; otherwise they keep running. The data is in APPDATA, outside the container.
  docker compose up -d --no-deps --wait --wait-timeout 180 db tika || echo "Couldn't refresh the database or Tika; run install.sh to apply their settings."
  docker compose up -d --build --no-deps backup health || echo "Couldn't start the backup or drive health service; run install.sh to start them."
  # The updater can't replace its own container (it would stop halfway), so during an update a
  # short-lived helper waits for the update to end, then brings the updater to the version in place
  # (the new one, or the previous one after a rollback). Unchanged, it's left running.
  if [ "$(jq -r '.state // ""' state/update-status.json 2>/dev/null)" = running ]; then
    # shellcheck disable=SC2016
    docker compose run -d --rm --no-deps --name "$(get COMPOSE_PROJECT_NAME | grep . || echo nasby)-updater-refresh" updater sh -c '
      cd /app; n=0
      while [ "$(jq -r .state state/update-status.json 2>/dev/null)" = running ] && [ $n -lt 720 ]; do sleep 5; n=$((n+1)); done
      sleep 2; echo "refreshing the updater" >> state/update.log
      docker compose up -d --build --no-deps updater >> state/update.log 2>&1' \
      || echo "Couldn't refresh the updater; run install.sh to bring it up to date."
  fi
fi
