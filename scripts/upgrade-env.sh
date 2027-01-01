#!/bin/sh
# Brings Nasby's .env up to date. install.sh and the updater run it before every (re)build, so it
# must be safe to run again and again. Usage: sh upgrade-env.sh /path/to/nasby
#
# - The folder, Docker project and database names are written down where .env doesn't say.
# - BACKUP_DIR is written out in full (APPDATA/<folder>/backups unless it's set). docker-compose
#   paths must be absolute: the in-app updater runs compose from inside its own container, where
#   a relative path would point somewhere else on the NAS.
# - Run by the in-app updater, it also brings the database, Tika, backup, drive health and the
#   updater itself up to date.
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

# The names, so that no default ever decides where an install's data is
says DB_USER || add DB_USER nasby
says DB_NAME || add DB_NAME nasby
says COMPOSE_PROJECT_NAME || add COMPOSE_PROJECT_NAME nasby
FOLDER=$(get NASBY_FOLDER)
if [ -z "$FOLDER" ]; then
  FOLDER=nasby
  add NASBY_FOLDER "$FOLDER"
fi

APPDATA_V=$(get APPDATA)
if ! has BACKUP_DIR && [ -n "$APPDATA_V" ]; then add BACKUP_DIR "$APPDATA_V/$FOLDER/backups"; fi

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

# Text extraction (Tika), sized to this NAS: how many files it reads at once (READER_CLIENTS, 1 to 4, to
# set your own) and the most memory it and the database may take (READER_MEMORY, DB_MEMORY_MAX). The
# four below are worked out again on every run, so they follow a new processor or more memory.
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
# What the database keeps in memory all the time: 128 MB, and more for a big library, by the room the database
# takes on disk, but no more than about a 24th of this NAS's memory. In steps of twice as much, as the database
# starts again when it changes. Timed: 200,000 files (2 GB) gain nothing from more than 128 MB; with a million
# (6 GB), 512 MB makes the filters and the months in Photos twice as fast, and more hardly helps. Where its folder
# can't be read, it stays as it is.
DC=128
if [ -r "$DIR/postgres/base" ]; then
  SIZE=$(du -sk "$DIR/postgres/base" 2>/dev/null | awk '{print int($1 / 1024)}' || true); SIZE=${SIZE:-0}
  while [ "$DC" -lt 1024 ] && [ "$SIZE" -ge $((DC * 20)) ] && [ $((DC * 48)) -le "$MEM" ]; do DC=$((DC * 2)); done
else DC=$(mb "$(get DB_CACHE)" 128); fi
DL=$(get DB_MEMORY_MAX); if [ -z "$DL" ]; then D=$(( $(mb "$(get DB_MEMORY)" "$DC") * 2 + 2048 )); [ "$D" -ge 4096 ] || D=4096; DL="${D}m"; fi
# The most memory Nasby's own containers may take, by the NAS's: the background work 3/8 of it (1.5 to 6 GB), the pages
# and the inbox a quarter each (1 to 2 GB). WORKER_MEMORY, WEB_MEMORY and INTAKE_MEMORY set your own.
share() { s=$(( MEM * $1 / 8 )); [ "$s" -ge "$2" ] || s=$2; [ "$s" -le "$3" ] || s=$3; echo "${s}m"; }
PAGES=$(share 2 1024 2048)
for kv in "READER_CONFIG=$RC" "READER_LIMIT=$RL" "DB_LIMIT=$DL" "DB_CACHE=${DC}MB" \
          "WEB_LIMIT=$PAGES" "WORKER_LIMIT=$(share 3 1536 6144)" "INTAKE_LIMIT=$PAGES"; do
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
  # (the new one, or the previous one after a rollback). Unchanged, it's left running. The helper starts with
  # the running updater's settings, and Compose puts those above .env and docker-compose.yml: they go first.
  if [ "$(jq -r '.state // ""' state/update-status.json 2>/dev/null)" = running ]; then
    # shellcheck disable=SC2016
    docker compose run -d --rm --no-deps --name "$(get COMPOSE_PROJECT_NAME | grep . || echo nasby)-updater-refresh" updater sh -c '
      cd /app; n=0
      while [ "$(jq -r .state state/update-status.json 2>/dev/null)" = running ] && [ $n -lt 720 ]; do sleep 5; n=$((n+1)); done
      sleep 2; echo "refreshing the updater" >> state/update.log
      unset UPDATE_REPO UPDATE_BRANCH TZ
      docker compose up -d --build --no-deps updater >> state/update.log 2>&1' \
      || echo "Couldn't refresh the updater; run install.sh to bring it up to date."
  fi
fi
