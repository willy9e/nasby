#!/bin/bash
# With real Docker (CI): Settings → Updates → Rename Nasby's folder, on an install called onenas (folder, project, database) with
# files, tags, an account, an add-on's server and an extra drive.
#  - what can't start under the new name goes back to the old one, with everything in it
#  - so does what is cut short in the middle, at the riskiest steps: killed, or Docker restarted under it
#  - and then it works: the same data under the new name, and install.sh would find it
# Works in a temporary copy. Usage: bash tests/rename_smoke.sh   (from the repository; needs sudo, as the containers' files are root's)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
docker info >/dev/null 2>&1 || { echo "Docker isn't running here"; exit 1; }
T=$(mktemp -d); IN="$T/appdata"; OLD="$IN/onenas"; NEW="$IN/nasby"
mkdir -p "$IN" "$T/files/Docs" "$T/files/Stick" "$T/usb"; echo "Gutter cleaning" > "$T/files/Docs/note.txt"; echo "on the stick" > "$T/usb/there.txt"
cp -r "$ROOT" "$OLD"; cd "$OLD"
rm -rf app/web/node_modules .env state; mkdir -p state cache postgres backups addon; echo "a model" > addon/model
{
  echo "NAS_ROOT=$T/files"; echo "APPDATA=$IN"; echo "ONENAS_FOLDER=onenas"; echo "COMPOSE_PROJECT_NAME=onenas"; echo "ONENAS_PORT=8499"
  echo "DB_PASSWORD=$(openssl rand -hex 16)"; echo "VOLUME_ROOT=$T/files"; echo "SCAN_INTERVAL_MIN=1"
} > .env
# A drive, and an add-on's server, as the updater writes them down
jq -n --arg usb "$T/usb" '{services: ({web: false, worker: true, intake: false} | map_values({volumes: [{type: "bind", source: $usb, target: "/data/Stick", read_only: .}]}))}' > state/drives.compose.yml
# shellcheck disable=SC2016
jq -n '{services: {helper: {image: "pgvector/pgvector:pg16", entrypoint: ["sleep", "infinity"], init: true, restart: "unless-stopped",
  volumes: ["${APPDATA}/${NASBY_FOLDER:-${ONENAS_FOLDER:-nasby}}/addon:/addon"]}}}' > state/addons.compose.yml
touch state/system-refresh-off
sh scripts/upgrade-env.sh .
grep -qx DB_NAME=onenas .env; grep -qx NASBY_FOLDER=onenas .env

here() { if sudo test -f "$NEW/postgres/PG_VERSION"; then echo "$NEW"; else echo "$OLD"; fi; }
finish() {
  code=$?
  cd "$(here)"
  if [ $code -ne 0 ]; then
    docker ps -a; sudo cat state/rename-status.json state/rename.log "$IN/.nasby-rename/journal" || true; docker logs --tail 40 nasby-rename || true
    docker compose logs --tail 30 db web updater backup || true
  fi
  docker rm -f nasby-rename nasby-web-1 >/dev/null 2>&1 || true
  docker compose down -v --remove-orphans >/dev/null 2>&1 || true
  exit $code
}
trap finish EXIT
no() { echo "FAILED: $1"; exit 1; }
is() { [ "$1" = "$2" ] || no "$3 (got '$1', expected '$2')"; }
J="$T/jar"; U=http://127.0.0.1:8499
A() { curl -sS -b "$J" -c "$J" -H "Origin: $U" -H "Content-Type: application/json" "$@"; }
healthy() { for _ in $(seq 1 80); do curl -sf $U/api/health >/dev/null && return 0; sleep 3; done; no "no page"; }

echo "== an install under the old name"
docker compose up -d --build --wait --wait-timeout 900
healthy
A $U/api/setup/password -d '{"password": "Correct-Horse-42-Battery"}' | jq -e .ok >/dev/null || no "couldn't set a password"
A $U/api/accounts -d '{"name": "Kim", "password": "Probe-Horse-77-Long", "level": "editor", "folders": [], "everything": true}' | jq -e .id >/dev/null || no "couldn't add an account"
db() { docker compose exec -T db psql -U "$1" -d "$1" -Atc "$2"; }
A $U/api/scan -X POST >/dev/null
id=""; for _ in $(seq 1 60); do id=$(db onenas "SELECT id FROM items WHERE path = 'Docs/note.txt'"); [ -n "$id" ] && break; sleep 3; done
[ -n "$id" ] || no "the file wasn't found"
A -X PATCH "$U/api/items/$id" -d '{"tags": ["gutters"]}' | jq -e '.tags == ["gutters"]' >/dev/null || no "couldn't tag it"
for _ in $(seq 1 60); do [ -n "$(db onenas "SELECT 1 FROM items WHERE path = 'Stick/there.txt'")" ] && break; sleep 3; done
sum=$(cksum < .env); inode=$(stat -c %i .env)

ask() {  # asks for it, as the page does
  for _ in $(seq 1 60); do A $U/api/updates | jq -e '.rename.folder == "onenas" and .updater_online' >/dev/null && break; sleep 3; done
  A $U/api/updates/rename -X POST | jq -e .ok >/dev/null || no "it was refused: $(A $U/api/updates/rename -X POST)"
}
ended() {  # waits for how it ended
  for _ in $(seq 1 400); do
    r=$(sudo jq -r '.state // ""' "$(here)/state/rename-status.json" 2>/dev/null || true)
    case "$r" in done|failed) break ;; esac; sleep 3
  done
  for _ in $(seq 1 20); do [ -z "$(docker ps -aq --filter name=nasby-rename)" ] && break; sleep 1; done
  is "$(docker ps -aq --filter name=nasby-rename)" "" "its container is gone"
  sudo test ! -e "$IN/.nasby-rename" || no "its journal was left"
  is "$r" "$1" "how it ended: $(sudo jq -r .message "$(here)/state/rename-status.json")"
}
whole() {  # whole FOLDER NAME WHAT: all of it is there, under this name, and nothing under the other
  healthy; cd "$1"
  is "$(ls "$IN")" "$2" "$3: the folder"
  is "$(db "$2" "SELECT array_to_string(tags, ',') FROM items WHERE path = 'Docs/note.txt'")" gutters "$3: the tag"
  is "$(db "$2" "SELECT count(*) FROM items WHERE path = 'Stick/there.txt'")" 1 "$3: the drive"
  A $U/api/accounts | grep -q Kim || no "$3: the account, or signed out"
  is "$(docker compose exec -T helper cat /addon/model)" "a model" "$3: the add-on's files"
  is "$(docker compose exec -T web cat /data/Stick/there.txt)" "on the stick" "$3: the drive's files"
  is "$(docker ps -q --filter "label=com.docker.compose.project=$2" | wc -l)" 9 "$3: its containers"
  other=nasby; [ "$2" = onenas ] || other=onenas
  is "$(docker ps -aq --filter "label=com.docker.compose.project=$other")" "" "$3: none under the other name"
  for c in $(docker ps -q); do ! docker inspect -f '{{range .Mounts}}{{println .Source}}{{end}}' "$c" | grep -q "^$IN/$other/" || no "$3: something uses $other"; done
}
back() { ended failed; whole "$OLD" onenas "$1"; is "$(cksum < .env)" "$sum" "$1: .env"; is "$(stat -c %i .env)" "$inode" "$1: .env is still the same file"; }

echo "== it can't start under its new name: the old one runs again"
docker create --name nasby-web-1 pgvector/pgvector:pg16 >/dev/null          # somebody else has that name
ask; back "after a start that failed"
sudo grep -q "nasby-web-1" state/rename.log || no "it failed for another reason: $(jq -r .message state/rename-status.json)"
docker rm nasby-web-1 >/dev/null

for step in remove files start; do
  echo "== cut short at: $step"
  ask
  for _ in $(seq 1 6000); do sudo grep -q " $step\$" "$IN/.nasby-rename/journal" 2>/dev/null && break; sleep 0.05; done
  if [ $step = remove ]; then
    docker kill nasby-rename >/dev/null || no "it was through already"
    docker start nasby-rename >/dev/null
  else
    sudo systemctl restart docker                      # as after a power cut: Docker itself starts again whatever is to run, in what order it likes
  fi
  back "after being cut short at $step"
  jq -r .message state/rename-status.json | grep -q "in the middle of it" || no "it says: $(cat state/rename-status.json)"
done

echo "== and now it works"
images=$(docker images -q | sort -u | wc -l)
ask; ended done
whole "$NEW" nasby "under the new name"
! grep -qi onenas .env || no ".env still has the old name: $(grep -i onenas .env)"
is "$(docker images -q | sort -u | wc -l)" "$images" "no image was built or downloaded"
is "$(A $U/api/updates | jq -r .rename)" null "it isn't offered any more"
for _ in $(seq 1 60); do sudo grep -lqx DB_NAME=nasby backups/*.env && break; sleep 3; done
sudo grep -lqx DB_NAME=nasby backups/*.env || no "no backup with the new names"
sum=$(cksum < .env); sudo sh scripts/upgrade-env.sh .; is "$(cksum < .env)" "$sum" "nothing in .env for the next update to change"
echo "rename smoke test: ok"
