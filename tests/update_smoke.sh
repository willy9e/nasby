#!/bin/bash
# With real Docker (CI): an in-app update refreshes the database and the updater when their settings
# or files changed, keeps the data, and leaves them alone when nothing changed. And an install from before
# 0.40.0 (folder, project and database called onenas) is updated by 0.39.0's own updater, stays where it is,
# and goes back to 0.39.0 when the new version doesn't build.
# Works in a temporary copy. Usage: bash tests/update_smoke.sh   (from the repository)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
docker info >/dev/null 2>&1 || { echo "Docker isn't running here"; exit 1; }
T=$(mktemp -d); D="$T/nasbysmoke"
cp -r "$ROOT" "$D"; cd "$D"
rm -rf app/web/node_modules .env state; mkdir -p state cache postgres backups "$T/nas"
{
  echo "DB_PASSWORD=$(openssl rand -hex 16)"
  echo "APPDATA=$T"
  echo "NASBY_FOLDER=nasbysmoke"
  echo "COMPOSE_PROJECT_NAME=nasbysmoke"
  echo "NAS_ROOT=$T/nas"
  echo "VOLUME_ROOT=$T/nas"
} > .env
sh scripts/upgrade-env.sh .

OLD=""                              # the 0.39.0 install, further down
finish() {
  code=$?
  if [ -n "$OLD" ] && [ -f "$OLD/docker-compose.yml" ]; then
    (cd "$OLD"; if [ $code -ne 0 ]; then docker compose ps -a; docker compose logs --tail 30 db web updater; cat state/update.log; fi
     docker compose down -v --remove-orphans >/dev/null 2>&1) || true
    exit $code
  fi
  if [ $code -ne 0 ]; then docker compose ps -a || true; docker compose logs --tail 30 db updater || true; cat state/update.log 2>/dev/null || true; fi
  docker compose down -v >/dev/null 2>&1 || true
  exit $code
}
trap finish EXIT
sql() { docker compose exec -T db psql -U nasby -d nasby -Atc "$1"; }
cid() { docker compose ps -q "$1"; }
upgrade() { docker compose exec -T updater sh /app/scripts/upgrade-env.sh /app; }
is() { [ "$1" = "$2" ] || { echo "FAILED: $3 (got '$1', expected '$2')"; exit 1; }; }

docker compose up -d --build --wait --wait-timeout 180 db tika updater
sql "CREATE TABLE keepme AS SELECT 42 AS n"
is "$(sql 'SHOW shared_buffers')" 256MB "the database's settings"
docker compose exec -T db df -m /dev/shm | tail -1 | awk '{exit !($2 >= 500)}'

# The first time the updater's Compose handles containers another Compose version made (install.sh
# uses the NAS's own), it may recreate them once: the two can fingerprint the same settings differently.
echo "== the updater takes over the containers install.sh started"
upgrade
is "$(sql 'SELECT n FROM keepme')" 42 "data kept when the updater takes over"

echo "== nothing changed: the same containers keep running"
db1=$(cid db); up1=$(cid updater); tika1=$(cid tika)
upgrade
is "$(cid db)" "$db1" "database left alone"
is "$(cid tika)" "$tika1" "Tika left alone"
is "$(cid updater)" "$up1" "updater left alone"

echo "== an update that changes the database's settings and the updater's script"
echo '{"state": "running"}' > state/update-status.json
echo "DB_MEMORY=128MB" >> .env
echo "# smoke-test marker" >> updater/updater.sh
upgrade
is "$(sql 'SHOW shared_buffers')" 128MB "new database settings"
is "$(sql 'SELECT n FROM keepme')" 42 "data kept"
is "$(cid updater)" "$up1" "updater kept while the update runs"
echo '{"state": "done"}' > state/update-status.json
ok=""
for _ in $(seq 1 40); do
  if docker compose exec -T updater grep -q "smoke-test marker" /updater.sh 2>/dev/null; then ok=1; break; fi
  sleep 3
done
is "$ok" 1 "updater replaced after the update"
sleep 5
is "$(docker inspect -f '{{.State.Running}}' "$(cid updater)")" true "new updater running"
is "$(docker ps -aq --filter name=nasbysmoke-updater-refresh)" "" "helper gone"

# ---------------------------------------------------------------- the monthly refresh of the system tools
refresh() {  # asks for one and waits for how it ended
  rm -f state/system-refresh.json; touch state/system-refresh-now
  for _ in $(seq 1 260); do
    r=$(jq -r '.state // ""' state/system-refresh.json 2>/dev/null || true)
    case "$r" in done|failed) echo "$r"; return ;; esac; sleep 3
  done; echo timeout
}
echo "== the system tools are refreshed"
docker compose up -d --build web worker intake health
echo "== from 0.21.2, which had Tika 3"
git -C "$ROOT" fetch -q --depth 1 origin tag v0.21.2
cp docker-compose.yml "$T/new.yml"; git -C "$ROOT" show v0.21.2:docker-compose.yml > docker-compose.yml
docker compose up -d --no-deps tika
tikas() { docker inspect -f '{{.Config.Image}}' "$(cid tika)"; }
is "$(tikas)" apache/tika:3.4.0.0-full "Tika before the update"
cp "$T/new.yml" docker-compose.yml; upgrade
is "$(tikas)" "$(sed -n 's/^ *image: *\(apache\/tika.*\)/\1/p' docker-compose.yml)" "Tika after it"
docker compose exec -T worker python - <<'PY'
import requests
from nasby import extract
open("/tmp/a.txt", "w").write("Gutter cleaning 4711")
for ocr in (True, False):                # this version's way (it waits while Tika starts)
    assert "4711" in extract.tika("/tmp/a.txt", ocr=ocr)[0]
# the way of 0.21.2's worker, which is still running while an update goes on
r = requests.put("http://tika:9998/rmeta/text", data=open("/tmp/a.txt", "rb"), headers={"Accept": "application/json"}, timeout=60)
assert "4711" in r.json()[0]["X-TIKA:content"], r.text[:300]
print("read both ways")
PY
img() { docker inspect -f '{{.Image}}' "$(cid web)"; }
name() { docker image inspect -f '{{.Id}}' nasbysmoke-web; }
i1=$(img); n1=$(name); inode=$(stat -c %i .env)
is "$(refresh)" done "refresh finished ($(tail -5 state/system-refresh.log 2>/dev/null))"
i2=$(img); [ "$i1" != "$i2" ] || { echo "FAILED: the web container still has the old image"; exit 1; }
grep -q '^SYSTEM_DATE=20' .env; is "$(stat -c %i .env)" "$inode" ".env is still the same file"; grep -q '^DB_PASSWORD=' .env
docker image inspect "$n1" >/dev/null 2>&1 && { echo "FAILED: the old image was left behind"; exit 1; }
is "$(docker images -q --filter reference='*:before-refresh')" "" "no leftover names"; n2=$(name)
[ -s state/system-refreshed ]; d1=$(sed -n 's/^SYSTEM_DATE=//p' .env)
echo "== one whose tools don't work changes nothing"
sed -i 's/^WORKDIR \/app$/RUN rm -f \/usr\/bin\/ffmpeg\nWORKDIR \/app/' app/Dockerfile
is "$(refresh)" failed "a broken image is refused"
grep -q "FAIL Video" state/system-refresh.log
is "$(img)" "$i2" "web kept its image"; is "$(sed -n 's/^SYSTEM_DATE=//p' .env)" "$d1" "the date went back"
is "$(name)" "$n2" "the name points to the working image again ($(tail -12 state/system-refresh.log))"
docker compose exec -T web python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/health')"

# ---------------------------------------------------------------- an install from before 0.40.0
echo "== 0.39.0 as it was, in its onenas folder"
docker compose down -v >/dev/null 2>&1
git -C "$ROOT" fetch -q --depth 1 origin tag v0.39.0
S="$T/src"; R="$T/remote/willy9e/onenas.git"; mkdir -p "$S" "$T/appdata" "$T/files"; echo hello > "$T/files/note.txt"
g() { git -C "$S" -c user.name=smoke -c user.email=smoke@example.invalid "$@"; }
git init -q "$S"; g checkout -q -b main
git -C "$ROOT" archive v0.39.0 | tar -x -C "$S"; g add -A; g commit -qm 0.39.0; A=$(g rev-parse HEAD)
g rm -rq .; git -C "$ROOT" archive HEAD | tar -x -C "$S"; g add -A; g commit -qm new; B=$(g rev-parse HEAD)
sed -i 's/^WORKDIR \/app$/RUN false\nWORKDIR \/app/' "$S/app/Dockerfile"; grep -qx 'RUN false' "$S/app/Dockerfile"
g commit -qam broken; C=$(g rev-parse HEAD)
git clone -q --bare "$S" "$R"
OLD="$T/appdata/onenas"; git clone -q "$R" "$OLD"; cd "$OLD"; git reset -q --hard "$A"
mkdir -p state cache postgres backups; touch state/system-refresh-off
{
  echo "DB_PASSWORD=$(openssl rand -hex 16)"; echo "APPDATA=$T/appdata"; echo "ONENAS_FOLDER=onenas"; echo "COMPOSE_PROJECT_NAME=onenas"
  echo "ONENAS_PORT=8499"; echo "NAS_ROOT=$T/files"; echo "VOLUME_ROOT=$T/files"
} > .env
# so that its updater fetches from the repository made above instead of GitHub
printf 'services:\n  updater:\n    environment:\n      GIT_BASE: file:///remote\n    volumes:\n      - %s:/remote:ro\n' "$T/remote" > docker-compose.override.yml
sh scripts/upgrade-env.sh .
docker compose up -d --build --wait --wait-timeout 600 db web
docker compose up -d --build tika worker intake updater backup health
J="$T/jar"; U=http://127.0.0.1:8499
A_() { curl -sS -b "$J" -c "$J" -H "Origin: $U" -H "Content-Type: application/json" "$@"; }
healthy() { for _ in $(seq 1 60); do curl -sf $U/api/health >/dev/null && return 0; sleep 3; done; echo "FAILED: no page"; exit 1; }
healthy
A_ $U/api/setup/password -d '{"password": "Correct-Horse-42-Battery"}' | jq -e .ok >/dev/null
was=$(A_ $U/api/config | jq -r .version); is "$was" 0.39.0 "the version before"
q() { docker compose exec -T db psql -U onenas -d onenas -Atc "$1"; }
q "CREATE TABLE keepme AS SELECT 42 AS n" >/dev/null
trusted() { docker compose exec -T updater git config --global --add safe.directory '*'; }    # the repository above has another owner
update_to() {  # asks for one, as the page does, and waits for how it ended and for the updater to be replaced
  trusted; rm -f state/update-status.json
  printf '{"tag":"v0.40.0","sha":"%s","repo":"willy9e/onenas","branch":"main"}' "$1" > state/update-request.json
  r=timeout
  for _ in $(seq 1 300); do
    r=$(jq -r '.state // ""' state/update-status.json 2>/dev/null || true)
    case "$r" in done|failed) break ;; esac; sleep 3
  done
  for _ in $(seq 1 60); do [ -z "$(docker ps -aq --filter name=onenas-updater-refresh)" ] && break; sleep 3; done
  echo "$r"
}
stayed() {  # its folder, project, database and data, and still signed in
  healthy
  is "$(q 'SELECT n FROM keepme')" 42 "$1: data"
  is "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$(docker compose ps -q web)")" onenas "$1: project"
  docker inspect -f '{{range .Mounts}}{{println .Source}}{{end}}' "$(docker compose ps -q web)" | grep -qx "$OLD/cache"
  docker inspect -f '{{range .Mounts}}{{println .Source}}{{end}}' "$(docker compose ps -q web)" | grep -qx "$OLD/backups"
  [ ! -e "$T/appdata/nasby" ] || { echo "FAILED: $1: a nasby folder was made"; exit 1; }
  is "$(docker ps -aq --filter label=com.docker.compose.project=nasby)" "" "$1: no second install"
  A_ $U/api/config | jq -e .version >/dev/null || { echo "FAILED: $1: signed out"; exit 1; }
}
echo "== an update that doesn't build goes back to 0.39.0, which starts with the new .env"
is "$(update_to "$C")" failed "the broken update"
is "$(git rev-parse HEAD)" "$A" "back at 0.39.0"
grep -q '^NASBY_FOLDER=onenas$' .env; grep -q '^ONENAS_FOLDER=onenas$' .env      # the new version had written its names
docker compose up -d --no-deps --force-recreate web
stayed "after going back"
docker compose exec -T web python -c "import onenas.config"
is "$(A_ $U/api/config | jq -r .version)" "$was" "the version after going back"
echo "== the update to this version"
is "$(update_to "$B")" done "the update"
is "$(git rev-parse HEAD)" "$B" "at this version"
stayed "after the update"
docker compose exec -T web python -c "import nasby.config"
echo "update smoke test: ok"
