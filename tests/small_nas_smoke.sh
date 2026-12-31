#!/bin/bash
# With real Docker (CI): Nasby on a small NAS, 2 cores and 4 GB, with the ceilings upgrade-env.sh gives such a one. It
# finds and reads a few dozen files and answers its pages, nothing is killed for memory, and Tasks says Automatic.
# The containers are kept to two cores, and a sitecustomize.py of this test's own makes Python see them and 4 GB.
# Works in a temporary copy. Usage: bash tests/small_nas_smoke.sh   (from the repository)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
docker info >/dev/null 2>&1 || { echo "Docker isn't running here"; exit 1; }
T=$(mktemp -d); D="$T/nasbysmall"
cp -r "$ROOT" "$D"; cd "$D"
rm -rf app/web/node_modules .env state docker-compose.override.yml; mkdir -p state cache postgres backups "$T/nas/Inbox" "$T/bin" "$T/see"
SERVICES="db tika web worker intake"
finish() {
  code=$?
  if [ $code -ne 0 ]; then
    docker compose ps -a || true
    for s in $SERVICES; do
      c=$(docker compose ps -aq "$s" 2>/dev/null || true)
      [ -z "$c" ] || docker inspect -f "$s: running {{.State.Running}}, OOM-killed {{.State.OOMKilled}}, restarts {{.RestartCount}}" "$c" || true
      echo "--- $s"; docker compose logs --tail 40 "$s" || true
    done
    docker compose exec -T db psql -U nasby -d nasby -c "SELECT path, status, error FROM items WHERE status <> 'done' LIMIT 40" || true
  fi
  docker compose down -v --remove-orphans >/dev/null 2>&1 || true
  # the database's files belong to its own user
  docker run --rm -v "$T:/t" --entrypoint sh pgvector/pgvector:pg16 -c 'rm -rf /t/nasbysmall' >/dev/null 2>&1 || true
  rm -rf "$T" 2>/dev/null || true
  exit $code
}
trap finish EXIT
no() { echo "FAILED: $1"; exit 1; }

# What Python in the containers sees
printf 'MemTotal:        3984588 kB\n' > "$T/see/meminfo"
cat > "$T/see/sitecustomize.py" <<'PY'
import builtins
import os

_open = builtins.open
os.cpu_count = lambda: 2
builtins.open = lambda file, *a, **k: _open("/see/meminfo" if file == "/proc/meminfo" else file, *a, **k)
PY
{
  echo "services:"
  for s in $SERVICES; do
    printf '  %s:\n    cpuset: "0,1"\n' "$s"
    case $s in web|worker|intake) printf '    environment:\n      PYTHONPATH: /see\n    volumes:\n      - %s:/see:ro\n' "$T/see" ;; esac
  done
} > docker-compose.override.yml
{
  echo "DB_PASSWORD=$(openssl rand -hex 16)"; echo "APPDATA=$T"; echo "NASBY_FOLDER=nasbysmall"; echo "COMPOSE_PROJECT_NAME=nasbysmall"
  echo "NAS_ROOT=$T/nas"; echo "VOLUME_ROOT=$T/nas"; echo "NASBY_PORT=8498"; echo "NASBY_BIND=127.0.0.1"
} > .env
# the ceilings as upgrade-env.sh works them out on such a NAS
printf '#!/bin/sh\necho 2\n' > "$T/bin/nproc"
printf '#!/bin/sh\ncase "$1" in *MemTotal*) echo 3891;; *) exec /usr/bin/awk "$@";; esac\n' > "$T/bin/awk"
chmod 755 "$T/bin/nproc" "$T/bin/awk"
PATH="$T/bin:$PATH" sh scripts/upgrade-env.sh .
grep -E '^(READER_CONFIG|READER_LIMIT|DB_LIMIT|WEB_LIMIT|WORKER_LIMIT|INTAKE_LIMIT)=' .env
grep -qx 'WORKER_LIMIT=1536m' .env || no "not the ceilings of a 4 GB NAS"

echo "== a few dozen made-up files"
timeout 300 docker compose build -q web worker intake
timeout 120 docker compose run --rm --no-deps -T -v "$T/nas:/out" web python - <<'PY'
import struct, wave, zipfile
from PIL import Image, ImageDraw

def page(n):
    im = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(im)
    for line in range(12):
        d.text((100, 120 + line * 60), f"Example invoice {n}, line {line}: paper and pencils, total 12.50", fill="black", font_size=28)
    return im

for n in range(10):
    open(f"/out/note-{n}.txt", "w").write(f"Shopping list {n}\napples\nbread\n" * 20)
    open(f"/out/table-{n}.csv", "w").write("month,amount\n" + "".join(f"{m},{m * n}\n" for m in range(1, 13)))
    Image.new("RGB", (2400, 1600), (20 * n, 90, 200 - 15 * n)).save(f"/out/photo-{n}.jpg")
for n in range(4):
    page(n).save(f"/out/scan-{n}.pdf")                   # pictures of pages: the text has to be read off them
    open(f"/out/page-{n}.html", "w").write(f"<h1>Recipe {n}</h1><p>Flour, water and salt.</p>")
    with zipfile.ZipFile(f"/out/letter-{n}.docx", "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>A letter about the garden, number {n}.</w:t></w:r></w:p></w:body></w:document>')
    with wave.open(f"/out/sound-{n}.wav", "w") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(struct.pack("<h", 0) * 8000)
page(99).save("/out/Inbox/new-scan.pdf")
PY
made=$(find "$T/nas" -type f | wc -l); echo "$made files"

echo "== Nasby starts, finds them and reads them"
timeout 300 docker compose up -d $SERVICES
U=http://127.0.0.1:8498; J="$T/jar"
A() { curl -sS --max-time 30 -b "$J" -c "$J" -H "Origin: $U" -H "Content-Type: application/json" "$@"; }
sql() { timeout 30 docker compose exec -T db psql -U nasby -d nasby -Atc "$1"; }
for i in $(seq 1 60); do curl -sf --max-time 5 $U/api/health >/dev/null && break; [ "$i" -lt 60 ] || no "no page after two minutes"; sleep 2; done
A $U/api/setup/password -d '{"password": "Correct-Horse-42-Battery"}' | jq -e .ok >/dev/null || no "couldn't set a password"
A -X POST $U/api/scan >/dev/null
left=""
for _ in $(seq 1 60); do
  found=$(sql "SELECT count(*) FROM items")
  left=$(sql "SELECT count(*) FROM items WHERE status = 'new'")
  busy=$(sql "SELECT count(*) FROM state WHERE key IN ('scan_running', 'scan_requested') AND value = '1'")
  [ "$found" -ge "$made" ] && [ "$left" = 0 ] && [ "$busy" = 0 ] && break
  sleep 3
done
[ "$found" -ge "$made" ] && [ "$left" = 0 ] || no "after three minutes: $found of $made files found, $left not read"
errors=$(sql "SELECT count(*) FROM items WHERE status = 'error'")
[ "$errors" = 0 ] || no "$errors files couldn't be read"
# (the faces in the photos are looked for afterwards: that's part of what has to fit)
for _ in $(seq 1 20); do [ "$(sql "SELECT count(*) FROM items WHERE kind = 'image' AND NOT faces_checked")" = 0 ] && break; sleep 3; done

echo "== the pages answer"
for p in / /api/stats /api/browse "/api/search?q=invoice" /api/settings /api/tasks; do
  code=$(A -o /dev/null -w '%{http_code}' "$U$p"); [ "$code" = 200 ] || no "$p answered $code"
done
A $U/api/tasks | jq -e '.control | .cpu == 50 and .cpu_auto and .cpu_fit == 50 and .files == 1' >/dev/null ||
  no "Tasks doesn't say 50% and 1 file, automatic: $(A $U/api/tasks | jq -c .control)"
A $U/api/settings | jq -e '.values.extract_workers == null and .extract_workers_fit == 1' >/dev/null || no "Settings doesn't say automatic"

echo "== nothing was killed for memory, and nothing restarted"
for s in $SERVICES; do
  c=$(docker compose ps -aq "$s")
  is=$(docker inspect -f '{{.State.Running}} {{.State.OOMKilled}} {{.RestartCount}}' "$c")
  [ "$is" = "true false 0" ] || no "$s: running, OOM-killed, restarts are $is"
  # a helper (OCR, the document reader's own processes) can be killed while the container stays up
  killed=$(timeout 30 docker compose exec -T "$s" sh -c 'sed -n "s/^oom_kill //p" /sys/fs/cgroup/memory.events 2>/dev/null' || true)
  [ "${killed:-0}" = 0 ] || no "$s: $killed of its processes were killed for memory"
done
[ "$(docker inspect -f '{{.HostConfig.Memory}}' "$(docker compose ps -q worker)")" = $((1536 * 1048576)) ] || no "the worker hasn't the small NAS's ceiling"
echo "small NAS smoke test: ok"
