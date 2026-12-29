#!/usr/bin/env bash
# Nasby installer. Run it ON your NAS (or any Linux machine with Docker), as root:
#
#   curl -fsSL https://raw.githubusercontent.com/willy9e/onenas/main/install.sh -o install.sh
#   sudo bash install.sh
#
# Works on Synology, UGREEN, QNAP, Unraid, TrueNAS SCALE, Asustor, TerraMaster and plain Linux.
# Safe to run again at any time: it updates the code and keeps your settings, database and index.
# Answers can be given ahead of time as environment variables (NAS_ROOT, APPDATA, NASBY_PORT, …);
# NONINTERACTIVE=1 accepts every default.
set -euo pipefail

# ONENAS_*: the names before 0.40.0, still in the YAML people pasted into their Docker app then
REPO="${NASBY_REPO:-${ONENAS_REPO:-willy9e/onenas}}"
BRANCH="${NASBY_BRANCH:-${ONENAS_BRANCH:-main}}"
NASBY_PORT="${NASBY_PORT:-${ONENAS_PORT:-}}"      # ONENAS_PORT: the same, before 0.40.0

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
die() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }
ask() { # ask VAR "Question" default
  local var="$1" q="$2" def="$3" ans
  if [ -n "${!var:-}" ]; then return; fi
  if [ "${NONINTERACTIVE:-}" = "1" ] || { [ ! -t 0 ] && [ ! -r /dev/tty ]; }; then printf -v "$var" '%s' "$def"; return; fi
  read -r -p "$q [$def]: " ans </dev/tty || true
  printf -v "$var" '%s' "${ans:-$def}"
}
envget() { [ -f "$2" ] && sed -n "s/^$1=//p" "$2" | tail -1 || true; }
setkv() { # setkv KEY VALUE FILE
  local esc; esc=$(printf '%s' "$2" | sed 's/[|&\\]/\\&/g')
  if grep -q "^$1=" "$3"; then T=$(mktemp); sed "s|^$1=.*|$1=$esc|" "$3" > "$T" && cat "$T" > "$3"; rm -f "$T"; else printf '%s=%s\n' "$1" "$2" >> "$3"; fi
}
# A setting under its name, and under the one before 0.40.0 where .env has that too
setname() { setkv "NASBY_$1" "$2" "$ENVF"; if grep -q "^ONENAS_$1=" "$ENVF"; then setkv "ONENAS_$1" "$2" "$ENVF"; fi; }
fetch() { if command -v curl >/dev/null 2>&1; then curl -fsSL "$1"; else wget -qO- "$1"; fi; }

[ "$(id -u)" = "0" ] || die "Please run as root:  sudo bash install.sh"

# ---------------------------------------------------------------- Docker
command -v docker >/dev/null 2>&1 || die "Docker isn't installed. Install your NAS's Docker / Container Manager app first."
if docker compose version >/dev/null 2>&1; then DC="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then DC="docker-compose"
else die "Docker Compose wasn't found. Update your NAS's Docker app (Compose v2 is included in current versions)."; fi
docker info >/dev/null 2>&1 || die "Docker is installed but not running."
# docker-compose.yml has defaults that are themselves variables (Compose 2.3 and newer). An older one would
# mount folders that aren't there, and start an empty install in them.
probe=$(printf 'services:\n  x:\n    image: "a${NASBY_PROBE:-${NASBY_PROBE2:-b}}c"\n' | $DC -p nasbyprobe -f - config 2>/dev/null) || true
case "$probe" in *abc*) ;; *) die "This Docker Compose is too old for Nasby (it needs 2.3 or newer). Update your NAS's Docker app; nothing was changed." ;; esac

# ---------------------------------------------------------------- where things go
if [ -f /etc/synoinfo.conf ]; then PLATFORM="Synology"; DEF_APP=/volume1/docker
elif [ -d /share/Container ] || [ -d /share/CACHEDEV1_DATA ]; then PLATFORM="QNAP"; DEF_APP=/share/Container
elif [ -d /mnt/user/appdata ]; then PLATFORM="Unraid"; DEF_APP=/mnt/user/appdata
elif [ -d /volume1 ]; then PLATFORM="NAS (/volume1)"; DEF_APP=/volume1/docker
elif command -v midclt >/dev/null 2>&1; then PLATFORM="TrueNAS"; DEF_APP=$(ls -d /mnt/*/apps 2>/dev/null | head -1); DEF_APP=${DEF_APP:-/mnt/apps}
else PLATFORM="Linux"; DEF_APP=/opt; fi
bold "Nasby installer ($PLATFORM)"

ask APPDATA "Folder for app data (Nasby's database and settings go in a nasby folder inside it)" "$DEF_APP"

# Its folder is just being given its new name (Settings → Updates; updater/rename.sh), and half of it could be in each place.
# That goes on by itself, also after a restart, as long as its container is there: it's started, or made again.
if [ -s "$APPDATA/.nasby-rename/journal" ] && ! grep -q ' end$' "$APPDATA/.nasby-rename/journal"; then
  going=""
  if docker start nasby-rename >/dev/null 2>&1; then going=1
  elif [ -s "$APPDATA/.nasby-rename/names" ]; then
    { read -r at; read -r was; read -r now; } < "$APPDATA/.nasby-rename/names"
    for i in "$now-updater" "$was-updater"; do
      docker image inspect "$i" >/dev/null 2>&1 || continue
      docker run -d --pull never --name nasby-rename --restart always --network none --label com.docker.compose.project= --label com.docker.compose.service= \
        -e RENAME_IN="$at" -e RENAME_AGAIN=again -v /var/run/docker.sock:/var/run/docker.sock -v "$at:$at" "$i" sh /rename.sh >/dev/null && { going=1; break; }
    done
  fi
  [ -z "$going" ] || die "Nasby's folder is just being renamed. Open Nasby again in a few minutes: by then that's finished, or undone. Nothing was changed by this."
  # Up to "stop" it had only been asked for. From there on nothing else may touch it
  if grep -q ' stop$' "$APPDATA/.nasby-rename/journal"; then
    die "Renaming Nasby's folder was cut short, and it can't go on: Docker doesn't start the container that does it (nasby-rename). Nothing was changed by this."
  fi
fi

# An install from before 0.40.0 is in a folder called onenas. It's updated there, keeping its folder, Docker
# project and database. With a nasby folder beside it, the one with a database (or else the code) is taken.
there() { [ -f "$1/.env" ] || [ -f "$1/postgres/PG_VERSION" ]; }
rank() { if [ -f "$1/postgres/PG_VERSION" ]; then echo 2; elif [ -f "$1/docker-compose.yml" ] && [ -d "$1/app" ]; then echo 1; else echo 0; fi; }
FOLDER=nasby
OLD="$APPDATA/onenas"                             # before 0.40.0
if there "$OLD"; then
  if ! there "$APPDATA/nasby" || [ "$(rank "$OLD")" -gt "$(rank "$APPDATA/nasby")" ]; then FOLDER=onenas; fi      # before 0.40.0
fi
DIR="$APPDATA/$FOLDER"
ENVF="$DIR/.env"
if there "$OLD" && there "$APPDATA/nasby"; then
  bold "There are both $APPDATA/nasby and $OLD. Taking $DIR; the other one is left as it is."
fi
if [ -f "$DIR/postgres/PG_VERSION" ] && [ ! -f "$ENVF" ]; then
  die "There's a database in $DIR but no $DIR/.env, which holds its password. Put the .env back (there's a copy beside Nasby's backups) and run this again. Nothing was changed."
fi
if [ -f "$ENVF" ]; then
  bold "Existing install found at $DIR: updating it (settings and index are kept)."
else
  # Never a second, empty install beside one that's here already, with its data somewhere else
  for p in nasby onenas; do                       # onenas: an install from before 0.40.0
    for c in $(docker ps -aq --filter "label=com.docker.compose.project=$p" --filter label=com.docker.compose.service=db 2>/dev/null); do
      at=$(docker inspect --format '{{range .Mounts}}{{println .Source}}{{end}}' "$c" 2>/dev/null | grep '/postgres$' | head -1) || true
      if [ -n "$at" ] && [ "$at" != "$DIR/postgres" ]; then
        die "Nasby is already installed here, with its data in ${at%/postgres}. To update it, run this again and give the folder that one is in (APPDATA). If you took it off, remove its containers in your Docker app first. Nothing was changed."
      fi
    done
  done
fi
PROJECT=$(envget COMPOSE_PROJECT_NAME "$ENVF")
[ -n "$PROJECT" ] || PROJECT=$FOLDER

DEF_ROOT=$(envget NAS_ROOT "$ENVF")
if [ -z "$DEF_ROOT" ]; then
  for d in /volume1/homes /volume1 /share/homes /mnt/user /mnt /srv /home; do [ -d "$d" ] && { DEF_ROOT=$d; break; }; done
fi
echo
echo "Nasby needs one folder to organize. It reads everything inside it, and moves files only"
echo "when you approve a suggestion. Pick your main share or home folder (you can skip subfolders later)."
ask NAS_ROOT "Folder to organize" "${DEF_ROOT:-/}"
# In a container (nasby-install.yml) only the volumes listed there are the NAS's own. Anything else
# would be written inside this container and lost with it.
if [ -f /.dockerenv ]; then
  for d in "$APPDATA" "$NAS_ROOT"; do
    on=$(df -P "$d" 2>/dev/null | awk 'NR==2{print $6}') || true
    if [ -z "$on" ] || [ "$on" = / ]; then
      die "$d isn't there. Check how it's spelled, that the folder exists on the NAS, and that its volume is listed under volumes: in the YAML."
    fi
  done
fi
[ -d "$NAS_ROOT" ] || die "$NAS_ROOT doesn't exist."
# ONENAS_PORT: before 0.40.0; HUB_PORT: before 0.1.0
ask NASBY_PORT "Port for the web page" "$( { envget NASBY_PORT "$ENVF"; envget ONENAS_PORT "$ENVF"; envget HUB_PORT "$ENVF"; } | grep . | head -1 || echo 8484)"

# The volume that folder lives on, for Analytics (read-only, sizes and dates only)
DEF_VOL=$(df -P "$NAS_ROOT" 2>/dev/null | awk 'NR==2{print $6}')
[ -n "$DEF_VOL" ] || DEF_VOL=/
VOLUME_ROOT="${VOLUME_ROOT:-$(envget VOLUME_ROOT "$ENVF" | grep . || echo "$DEF_VOL")}"
TZ_DEF=$(envget TZ "$ENVF")
[ -n "$TZ_DEF" ] || TZ_DEF=$( (cat /etc/timezone 2>/dev/null || readlink /etc/localtime 2>/dev/null | sed 's|.*/zoneinfo/||') | head -1) || true      # a system without either is UTC
TZ="${TZ:-${TZ_DEF:-UTC}}"

# ---------------------------------------------------------------- code
say "Downloading Nasby ($REPO, $BRANCH)"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
fetch "https://codeload.github.com/$REPO/tar.gz/refs/heads/$BRANCH" | tar -xz --strip-components=1 -C "$TMP" \
  || die "Couldn't download Nasby from GitHub."
mkdir -p "$DIR"
# Replace the code, so files removed from Nasby don't linger. Your settings (.env), database,
# cache, state, the AI's models, a docker-compose.override.yml and the updater's git folder are kept. Only done
# in a folder that is clearly a Nasby install, never anything else that happens to be there.
if [ -f "$DIR/docker-compose.yml" ] && [ -d "$DIR/app" ]; then
  find "$DIR" -mindepth 1 -maxdepth 1 ! -name .env ! -name postgres ! -name cache ! -name state ! -name ai \
    ! -name .git ! -name docker-compose.override.yml ! -name backups -exec rm -rf {} +
fi
cp -R "$TMP/." "$DIR/"
echo "Version: $(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$DIR/app/nasby/__init__.py")"

# ---------------------------------------------------------------- settings
# An .env that's there is brought up to date first, while it still shows which version wrote it
[ ! -f "$ENVF" ] || sh "$DIR/scripts/upgrade-env.sh" "$DIR"
if [ ! -f "$ENVF" ]; then
  cp "$DIR/.env.example" "$ENVF"
  mkdir -p "$DIR/state"; date -u +%s > "$DIR/state/system-refreshed"      # built fresh today: the monthly refresh counts from here
  setkv DB_PASSWORD "$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')" "$ENVF"   # only on first install
fi
chmod 600 "$ENVF"
setkv NAS_ROOT "$NAS_ROOT" "$ENVF"
setkv APPDATA "$APPDATA" "$ENVF"
setname PORT "$NASBY_PORT"
setkv VOLUME_ROOT "$VOLUME_ROOT" "$ENVF"
setkv TZ "$TZ" "$ENVF"
setname FOLDER "$FOLDER"
setkv COMPOSE_PROJECT_NAME "$PROJECT" "$ENVF"
sh "$DIR/scripts/upgrade-env.sh" "$DIR"   # older .env files and databases; BACKUP_DIR
mkdir -p "$DIR/postgres" "$DIR/cache" "$DIR/state" "$(envget BACKUP_DIR "$ENVF")"
# Running as the share's owner (PUID/PGID in .env): let that user write Nasby's cache and state
PUID=$(envget PUID "$ENVF"); PGID=$(envget PGID "$ENVF")
if [ -n "$PUID" ]; then chown -R "$PUID:${PGID:-$PUID}" "$DIR/cache" "$DIR/state"; fi

# ---------------------------------------------------------------- start
say "Building and starting (the first build takes 5-15 minutes on a NAS)"
(cd "$DIR" && $DC up -d --build)

say "Waiting for Nasby to answer"
for _ in $(seq 1 90); do
  if fetch "http://127.0.0.1:$NASBY_PORT/api/health" >/dev/null 2>&1; then OK=1; break; fi
  sleep 2
done
IP=$(hostname -I 2>/dev/null | awk '{print $1}') || true      # not every system's hostname knows -I
[ -n "$IP" ] || IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}') || true
if [ "${OK:-}" = "1" ]; then
  bold "Nasby is running."
  echo
  echo "  Open  http://${IP:-your-nas}:$NASBY_PORT  in a browser. A short setup wizard connects the AI,"
  echo "  Immich and anything else you want. Updates install from Settings > Updates after this."
else
  echo "Nasby didn't answer yet. Check the logs with:  cd \"$DIR\" && $DC logs --tail 50 web"
fi
