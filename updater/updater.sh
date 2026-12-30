#!/bin/sh
# Nasby updater. Waits for an update request from the web UI (a file in /state), then
# fetches that exact commit from GitHub into /app (Nasby's folder on the NAS) and
# rebuilds the web + worker containers. Your .env, database, cache and state are untracked
# by git and never touched. If the rebuild fails it rolls back to the previous version.
APP=${APP:-/app}
ST=${ST:-/state}
GIT_BASE=${GIT_BASE:-https://github.com}   # overridable for tests
# The only place updates may come from, from .env (never from the web page, which only asks
# for a version of this repo: anyone who could pick the repo could install their own code).
# Nasby's own repository was called onenas up to 0.44.2. Both names are the same one: the page may still be of a version that
# asks by the old name (after going back to it), or .env may say it.
own_name() { case "$1" in willy9e/onenas) echo willy9e/nasby ;; *) echo "$1" ;; esac; }
ALLOWED_REPO=$(own_name "${UPDATE_REPO:-willy9e/nasby}")
ALLOWED_BRANCH=${UPDATE_BRANCH:-main}
EVERY=${ALIVE_EVERY:-30}            # seconds between the times it says it's there while a long job runs
case "$EVERY" in ''|*[!0-9]*|0*) EVERY=30 ;; esac
mkdir -p "$ST"
git config --global --add safe.directory "$APP"

status() { jq -n --arg s "$1" --arg t "${TAG:-}" --arg m "$2" --arg at "$(date -u +%FT%TZ)" \
  '{state:$s, tag:$t, message:$m, at:$at}' > "$ST/update-status.json.tmp" && mv "$ST/update-status.json.tmp" "$ST/update-status.json"; }
log() { echo "$(date -u +%FT%TZ) $*" >> "$ST/update.log"; }
. "$(dirname "$0")/start_up.sh"       # long, since, down, taken, start_up, webup: how Nasby is started

# upgrade-env.sh also refreshes the database, Tika, backup, health and this updater if they changed
rebuild() { cd "$APP" && { [ ! -f scripts/upgrade-env.sh ] || sh scripts/upgrade-env.sh "$APP" >> "$ST/update.log" 2>&1; } && start_up "$1" "$ST/update.log" docker compose up -d --build --no-deps web worker intake backup health; }

# Apps (the Status → Apps page): every container on this Docker, its state and resource use, every
# minute while someone has Nasby open (state/apps-wanted) and every ten otherwise; whether a newer image is published, daily. Nothing secret is written (no environment).
# /state/apps-request.json asks to restart a container or save its recent log.
apps_at=0; images_at=0; alive_at=0
wanted() { w=$(cat "$ST/apps-wanted" 2>/dev/null); case "$w" in ''|*[!0-9]*) return 1 ;; esac; [ $((now - w)) -lt 180 ]; }
apps() {
  mkdir -p "$ST/apps"
  docker ps -aq | xargs -r docker inspect --format \
    '{"name":{{json .Name}},"image":{{json .Config.Image}},"image_id":{{json .Image}},"state":{{json .State.Status}},"health":{{if .State.Health}}{{json .State.Health.Status}}{{else}}null{{end}},"started":{{json .State.StartedAt}},"restarts":{{.RestartCount}},"exit_code":{{.State.ExitCode}},"project":{{json (index .Config.Labels "com.docker.compose.project")}},"service":{{json (index .Config.Labels "com.docker.compose.service")}},"ports":{{json .NetworkSettings.Ports}}}' \
    > "$ST/apps/containers.tmp" 2>/dev/null && mv "$ST/apps/containers.tmp" "$ST/apps/containers.jsonl"
  docker stats --no-stream --format '{{json .}}' > "$ST/apps/stats.tmp" 2>/dev/null && mv "$ST/apps/stats.tmp" "$ST/apps/stats.jsonl"
  docker image inspect $(docker ps -a --format '{{.Image}}' | sort -u) --format '{"tags":{{json .RepoTags}},"id":{{json .Id}},"digests":{{json .RepoDigests}},"created":{{json .Created}}}' \
    > "$ST/apps/images.tmp" 2>/dev/null && mv "$ST/apps/images.tmp" "$ST/apps/images.jsonl"
  date -u +%FT%TZ > "$ST/apps/checked"
}
# One of Nasby's own images: built here, with no registry or owner in front, and named after its compose project and service
ours() {
  n=${1%:latest}
  case "$n" in */*) return 1 ;; esac
  case "${n##*-}" in web|worker|intake|updater|health) ;; *) return 1 ;; esac
  case "${n%-*}" in nasby|onenas|"$2") return 0 ;; esac      # onenas: an install from before 0.40.0
  return 1
}
newest() {   # the digest each image's tag points to now, at its registry
  : > "$ST/apps/remote.tmp"; own=$(project)
  for ref in $(docker ps -a --format '{{.Image}}' | sort -u); do
    [ ! -f "$ST/apps-request.json" ] || app_request                  # a registry that doesn't answer makes this take minutes
    case "$ref" in sha256:*) continue ;; esac
    ! ours "$ref" "$own" || continue                                 # built here, not pulled
    d=$(docker buildx imagetools inspect "$ref" --format '{{json .Manifest.Digest}}' 2>/dev/null) || continue
    [ -n "$d" ] && jq -nc --arg r "$ref" --argjson d "$d" '{ref:$r, digest:$d}' >> "$ST/apps/remote.tmp"
  done
  mv "$ST/apps/remote.tmp" "$ST/apps/remote.jsonl"; date -u +%FT%TZ > "$ST/apps/remote-checked"
}
project() { (cd "$APP" 2>/dev/null && docker compose config --format json 2>/dev/null | jq -r '.name // empty'); }        # what Docker calls Nasby
# A container is started again. When Docker refuses that, it's down: one of Nasby's own is started without the volume it's about
again() {
  docker restart "$1" > /dev/null 2>&1 && return 0
  own=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}/{{index .Config.Labels "com.docker.compose.service"}}' "$1" 2>/dev/null)
  case "$own" in */web|*/worker|*/intake) [ "${own%/*}" != "$(project)" ] || start_up last "$ST/update.log" docker compose up -d --no-deps "${own##*/}" ;; esac
}
app_request() {
  REQ=$(cat "$ST/apps-request.json"); rm -f "$ST/apps-request.json"
  act=$(echo "$REQ" | jq -r '.action // empty'); name=$(echo "$REQ" | jq -r '.name // empty')
  case "$name" in ''|*[!A-Za-z0-9_.-]*) return ;; esac
  docker ps -a --format '{{.Names}}' | grep -qx "$name" || return
  case "$act" in
    restart) case "$name" in *updater*) return ;; esac              # never itself
             again "$name"; apps ;;
    logs) mkdir -p "$ST/apps/logs"; docker logs --tail 300 --timestamps "$name" > "$ST/apps/logs/$name.tmp" 2>&1
          mv "$ST/apps/logs/$name.tmp" "$ST/apps/logs/$name.txt" ;;
  esac
}

# A container of Nasby's whose health check keeps failing (docker-compose.yml: the pages, the worker, the
# inbox, the document reader, the database) is restarted, each at most once in half an hour. Docker only
# restarts what exits by itself; this is for what hangs. Written down in state/restarts.log (System check shows it).
heal_at=0
heal() {
  proj=$(project); [ -n "$proj" ] || return
  bring_back
  for c in $(docker ps -q --filter health=unhealthy --filter "label=com.docker.compose.project=$proj" 2>/dev/null); do
    n=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.service"}}' "$c" 2>/dev/null)
    case "$n" in ''|*[!A-Za-z0-9_.-]*|updater) continue ;; esac
    [ $((now - $(stamp "healed-$n"))) -lt 1800 ] && continue
    echo "$now" > "$ST/healed-$n"
    echo "$(date -u +%FT%TZ) $n" >> "$ST/restarts.log"; tail -n 40 "$ST/restarts.log" > "$ST/restarts.tmp" && mv "$ST/restarts.tmp" "$ST/restarts.log"
    again "$c"
  done
}
# When the NAS comes on, or its Docker does, Docker starts Nasby, and tries that once. What it refuses then, over a volume
# that's dead or isn't there yet, stays down, with no page left to say why. So Nasby is started here: for the first LATE
# minutes with all its volumes, as a drive or a share can take a while to come, and after that, every half hour, without the
# one that Docker names. What somebody stopped has no error to it, and stays as it is.
LATE=${LATE:-5}; refused=0
bring_back() {
  docker ps -aq --filter status=exited --filter status=created --filter "label=com.docker.compose.project=$proj" 2>/dev/null \
    | xargs -r docker inspect --format '{{index .Config.Labels "com.docker.compose.service"}} {{.State.Error}}' 2>/dev/null \
    | grep -qE '^(web|worker|intake) .' && down || { refused=0; return; }
  refused=$((refused + 1))
  if [ "$refused" -le "$LATE" ]; then log "Docker didn't start Nasby. Trying again"; drives_up
  elif [ $(((refused - LATE) % 30)) -eq 1 ]; then start_up last "$ST/update.log" docker compose up -d --no-deps web worker intake || log "Nasby couldn't be started"; fi
}

# The document reader (Tika) rests while there's nothing to read: the web container asks for it to be
# stopped, and started again the moment a file needs it (app/nasby/reader.py).
reader_apply() {
  act=$(cat "$ST/reader-request" 2>/dev/null); rm -f "$ST/reader-request"
  case "$act" in
    stop) (cd "$APP" && docker compose stop tika > /dev/null 2>&1) ;;
    start) (cd "$APP" && docker compose up -d --no-deps tika > /dev/null 2>&1) || log "Couldn't start the document reader again" ;;
  esac
}

# Settings → Updates → Restart Nasby: its pages, worker and inbox (not the database, whose restart would
# cut off whatever is being written, and not this updater).
restart_apply() {
  rm -f "$ST/restart-request"
  log "restarting Nasby (asked for in Settings)"
  (cd "$APP" && docker compose restart web worker intake >> "$ST/update.log" 2>&1) \
    || start_up last "$ST/update.log" docker compose up -d --no-deps web worker intake || log "the restart didn't go through"
}

# Settings → Smart features → photo search on the graphics chip: the worker is built again with or
# without Intel's OpenVINO (PHOTO_CHIP in .env; the Dockerfile reads it). If that build fails, back to
# the plain one, so photo search is never left without a worker.
chipenv() { { grep -v '^PHOTO_CHIP=' "$APP/.env"; [ -z "$1" ] || echo "PHOTO_CHIP=$1"; } > /tmp/env.chip && cat /tmp/env.chip > "$APP/.env"; rm -f /tmp/env.chip; }
chip_apply() {
  want=$(cat "$ST/chip-request" 2>/dev/null); rm -f "$ST/chip-request"
  case "$want" in openvino) set=openvino ;; off) set= ;; *) return ;; esac
  log "photo search on the graphics chip: $want"
  echo building > "$ST/chip-status"
  chipenv "$set"
  if start_up "" "$ST/update.log" docker compose up -d --build --no-deps worker; then
    echo "${set:-off}" > "$ST/chip-status"
  else
    log "the worker couldn't be built for the graphics chip; building it as it was"
    chipenv ""
    start_up last "$ST/update.log" docker compose up -d --build --no-deps worker || log "the worker couldn't be built"
    echo failed > "$ST/chip-status"
  fi
}

ONCE=${ONCE:-}
# Drives (Settings → Drives & folders): the volumes besides the main folder that Nasby indexes, each
# mounted at /data/<name> in web, worker (read-only) and intake. The web page leaves the list in
# /state/drives.json; this writes it as state/drives.compose.yml (which upgrade-env.sh adds to
# COMPOSE_FILE) and restarts those three. Paths are checked again here: only absolute paths that
# aren't system folders, and folder names without slashes. A drive that's unplugged shows up as an
# empty folder (so Nasby still starts), and the scanner keeps its files in the index until it's back.
drives_up() { (cd "$APP" && docker compose up -d --no-deps web worker intake) >> "$ST/update.log" 2>&1; }
drives_apply() {
  # The request is set aside, and it's there until this is through: when the NAS is turned off in the middle of it, or this
  # updater is started again, it's taken up once more (where this script starts, below). Taken away first, nothing was left
  # to say that there had been one. A list that's asked for meanwhile has its own request, for the next turn.
  # What the list before went wrong with goes first: the page takes it for this one's as soon as there's no request beside it.
  rm -f "$ST/drives-error"
  mv "$ST/drives-request" "$ST/drives-doing" 2>/dev/null || return 0
  [ -f "$ST/drives.json" ] || { rm -f "$ST/drives-doing"; return 0; }
  log "applying drives"
  jq '[.drives[] | select((.path | type == "string") and (.name | type == "string")
        and (.path | test("^/[A-Za-z0-9/ ._@-]+$")) and (.path | test("(^|/)\\.\\.(/|$)") | not)
        and (.path | test("^/(proc|sys|dev|run|boot|etc|usr|bin|sbin|lib|lib64|var/lib/docker|root)(/|$)") | not)
        and (.name | test("^[A-Za-z0-9][A-Za-z0-9 ._-]{0,47}$")))] as $d
      | {services: (["web", "worker", "intake"] | map(. as $s | {key: $s, value: {volumes: [$d[] |
          {type: "bind", source: .path, target: ("/data/" + .name), read_only: ($s == "worker")}]}})
          | from_entries)}' "$ST/drives.json" > "$ST/drives.compose.yml.tmp" \
    || { echo "The list of drives couldn't be read" > "$ST/drives-error"; rm -f "$ST/drives-doing"; return 0; }
  had=$(cat "$ST/drives.compose.yml" 2>/dev/null || echo '{"services": {}}')
  mv "$ST/drives.compose.yml.tmp" "$ST/drives.compose.yml"; size=$(long "$ST/update.log")
  # The same places as before, and not applied yet: there's another disk in one of them, and it's the one to go on with. Docker
  # leaves a container alone whose settings haven't changed, and it would go on with the disk that it was started with.
  anew=""; [ -f "$ST/drives-applied" ] || [ "$(cat "$ST/drives.compose.yml")" != "$had" ] || anew=1
  if (cd "$APP" && { [ ! -f scripts/upgrade-env.sh ] || sh scripts/upgrade-env.sh "$APP" >> "$ST/update.log" 2>&1; }) \
      && start_up "" "$ST/update.log" docker compose up -d --no-deps ${anew:+--force-recreate} web worker intake; then
    [ -f "$ST/drives-error" ] || jq -r '.digest // ""' "$ST/drives.json" > "$ST/drives-applied"       # it's there when one of them had to be left out
    log "drives applied"
  else
    since "$ST/update.log" "$size" | tail -5 > "$ST/drives-error"          # what was said the last time: start_up looks at the log each time it tries
    # A mount is refused when the new containers start, and by then the old ones are gone: no page would be left to
    # say why. So when Docker doesn't say which volume it is, Nasby starts with the ones it had. If that's refused too,
    # it starts without them: they count as unplugged then, and stay on the list.
    log "going back to the volumes from before"
    printf '%s\n' "$had" > "$ST/drives.compose.yml"
    start_up last "$ST/update.log" docker compose up -d --no-deps web worker intake || log "Nasby couldn't be started"
  fi
  rm -f "$ST/drives-doing"
}

# Add-ons' own containers (the Document editor's ONLYOFFICE server). The web container only names
# the add-ons (state/addons-services.json); each one's service comes from addons/<id>/compose.json
# (or, for "id.name", an add-on with several to choose from, addons/<id>/compose.<name>.json)
# in this folder's own copy of the repository, never from anything the web container wrote.
# addons.compose.yml is in COMPOSE_FILE (scripts/upgrade-env.sh); --remove-orphans stops the
# services of add-ons taken off.
addons_apply() {
  rm -f "$ST/addons-request" "$ST/addons-error"
  [ -f "$ST/addons-services.json" ] || return 0
  ids=$(jq -r '.ids[]? | select(type == "string" and test("^[a-z][a-z0-9_-]{0,31}([.][a-z][a-z0-9]{0,31})?$"))' "$ST/addons-services.json" 2>/dev/null)
  files=""; names=""; ok=""
  for id in $ids; do
    case "$id" in *.*) f="$APP/addons/${id%%.*}/compose.${id#*.}.json" ;; *) f="$APP/addons/$id/compose.json" ;; esac
    if [ -f "$f" ] && jq -e '.services | type == "object"' "$f" >/dev/null 2>&1; then
      files="$files $f"; names="$names $(jq -r '.services | keys[]' "$f" | tr '\n' ' ')"; ok="$ok $id"
    fi
  done
  ids=$(echo $ok | tr ' ' '\n')
  log "add-on services:${ids:+ $ids}"
  if [ -n "$files" ]; then
    # shellcheck disable=SC2086
    jq -s 'reduce .[] as $x ({services: {}}; .services += $x.services)' $files > "$ST/addons.compose.yml.tmp"
  else
    printf '{"services": {}}\n' > "$ST/addons.compose.yml.tmp"
  fi
  mv "$ST/addons.compose.yml.tmp" "$ST/addons.compose.yml"
  echo "$ids" > "$ST/addons-pulling"; size=$(long "$ST/update.log")
  # shellcheck disable=SC2086
  if (cd "$APP" && { [ ! -f scripts/upgrade-env.sh ] || sh scripts/upgrade-env.sh "$APP" >> "$ST/update.log" 2>&1; } \
        && { [ -z "$names" ] || docker compose pull -q $names >> "$ST/update.log" 2>&1; } \
        && docker compose up -d --no-deps --remove-orphans ${names:-web} >> "$ST/update.log" 2>&1); then
    echo "$ids" | jq -R -s -c 'split("\n") | map(select(length > 0))' > "$ST/addons-applied"
    log "add-on services applied"
  else
    since "$ST/update.log" "$size" | tail -5 > "$ST/addons-error"         # what was said this time, not what went wrong before
    [ -s "$ST/addons-error" ] || echo "Docker didn't say why" > "$ST/addons-error"
  fi
  rm -f "$ST/addons-pulling"
}

# System refresh: Docker reuses the layer with ffmpeg, LibreOffice, Ghostscript and the rest for as
# long as the Dockerfile stays the same, so their security fixes would never arrive. About once a
# month, at night, this builds the images again with everything fetched anew, tries the new image,
# and only then switches to it; if anything's wrong it stays with (or goes back to) what's running.
# Settings → Updates turns it off (system-refresh-off) or asks for one now (system-refresh-now).
# The database is left alone: its files depend on the system it was made with.
REFRESH_DAYS=${REFRESH_DAYS:-30}
SYS="web worker intake health"
sysstatus() { jq -n --arg s "$1" --arg m "$2" --arg at "$(date -u +%FT%TZ)" '{state:$s, message:$m, at:$at}' > "$ST/system-refresh.json.tmp" && mv "$ST/system-refresh.json.tmp" "$ST/system-refresh.json"; }
stamp() { v=$(cat "$ST/$1" 2>/dev/null); case "$v" in ''|*[!0-9]*) echo 0 ;; *) echo "$v" ;; esac; }
refresh_due() {
  [ -f "$ST/system-refresh-now" ] && return 0
  [ -f "$ST/system-refresh-off" ] && return 1
  [ "$(date +%H)" = "${REFRESH_HOUR:-04}" ] || return 1
  [ $((now - $(stamp system-refreshed))) -ge $((REFRESH_DAYS * 86400)) ] && [ $((now - $(stamp system-refresh-tried))) -ge 604800 ]
}
# In place, not a new file: the backup container has this very file mounted
setdate() { { grep -v '^SYSTEM_DATE=' "$APP/.env"; [ -z "$1" ] || echo "SYSTEM_DATE=$1"; } > /tmp/env.new && cat /tmp/env.new > "$APP/.env"; rm -f /tmp/env.new; }
system_refresh() {
  rm -f "$ST/system-refresh-now"; date -u +%s > "$ST/system-refresh-tried"
  cd "$APP" || return 0
  L="$ST/system-refresh.log"; : > "$L"; log "system refresh"
  sysstatus running "Fetching the newest system tools and building with them"
  olddate=$(sed -n 's/^SYSTEM_DATE=//p' .env | tail -1); was=""
  for s in $SYS; do
    c=$(docker compose ps -q "$s" 2>/dev/null | head -1); [ -n "$c" ] || continue
    n=$(docker inspect -f '{{.Config.Image}}' "$c")
    # a name of its own for what's running, to go back to (image ids mean different things in
    # Docker's two ways of storing images, names don't)
    docker tag "$n" "$n:before-refresh" >> "$L" 2>&1 && was="$was $n"
  done
  forget() { for n in $was; do docker image rm "$n:before-refresh" >> "$L" 2>&1; done; }        # gone unless something still uses it
  back() { setdate "$olddate"; for n in $was; do docker tag "$n:before-refresh" "$n" >> "$L" 2>&1 || log "couldn't put back $n"; done; forget; }
  setdate "$(date -u +%Y-%m-%dT%H%M)"
  # shellcheck disable=SC2086
  if ! docker compose build --pull $SYS >> "$L" 2>&1; then
    back; sysstatus failed "It didn't build, so nothing changed. It tries again in a week."; log "system refresh: build failed"; return 0
  fi
  if ! start_up "" "$L" docker compose run --rm --no-deps -T web python -m nasby.imagecheck; then
    back; sysstatus failed "The new tools didn't pass their test, so nothing changed. It tries again in a week."; log "system refresh: test failed"; return 0
  fi
  sysstatus running "Switching over"
  # shellcheck disable=SC2086
  if start_up "" "$L" docker compose up -d --no-deps $SYS && webup; then
    date -u +%s > "$ST/system-refreshed"
    forget                                                                # the previous images (2.5 GB), before saying it's done
    sysstatus done "System tools refreshed"; log "system refresh: done"
    docker builder prune -f --filter until=720h >> "$L" 2>&1              # build leftovers unused for a month
  else
    # shellcheck disable=SC2086
    back; start_up last "$L" docker compose up -d --no-deps $SYS || log "Nasby couldn't be started"
    sysstatus failed "Nasby didn't start with the new tools, so it went back to the previous ones."; log "system refresh: went back"
  fi
  return 0
}

# Settings → Updates → Rename Nasby's folder: only on an install from before 0.40.0, whose folder, Docker project and database
# are called onenas. rename.sh does it, in a container of its own, as this one is stopped and taken away on the way. For as
# long as that's at it, this script does nothing else (hold), and neither does the one that's started under the new name:
# an update or a restart in between would start what has just been stopped, or write into .env.
MOVER=nasby-rename
renaming() { [ "$(jq -r '.state // ""' "$ST/rename-status.json" 2>/dev/null)" = running ]; }
rename_says() { jq -n --arg s "$1" --arg m "$2" --arg at "$(date -u +%FT%TZ)" '{state:$s, message:$m, at:$at}' > "$ST/rename-status.json.tmp" \
  && mv "$ST/rename-status.json.tmp" "$ST/rename-status.json"; }
# This container ($me), and Nasby's folder as the NAS calls it ($at): what's mounted at /app here
on_the_nas() {
  me=$(cd "$APP" && docker compose ps -q updater 2>/dev/null | head -1); [ -n "$me" ] || return 1
  at=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/app"}}{{.Source}}{{end}}{{end}}' "$me" 2>/dev/null)
}
# What the page tells before anybody presses it: which other containers use that folder or Nasby's network (a backup of it,
# a proxy: whoever set them up has to change them), and whether docker-compose.override.yml names the folder (rename.sh
# changes that along). Without this file there's nothing to rename, or an updater that can't.
rename_offer() {
  on_the_nas || return 0
  case "$at" in /*/onenas) ;; *) rm -f "$ST/rename-offer.json"; return 0 ;; esac
  own=""; ! grep -qE '/onenas|ONENAS_' "$APP/docker-compose.override.yml" 2>/dev/null || own=1
  docker ps -aq | xargs -r docker inspect 2>/dev/null | jq --arg at "$at" --arg p "$(project)" --arg own "$own" '{folder: "onenas", override: ($own != ""), apps: ([.[]
      | select((.Config.Labels["com.docker.compose.project"] // "") != $p)
      | select(any(.Mounts[]?.Source // ""; . == $at or startswith($at + "/")) or any(.NetworkSettings.Networks // {} | keys[]; . == $p + "_default"))
      | .Name | ltrimstr("/")] | unique)}' > "$ST/rename-offer.json.tmp" 2>/dev/null \
    && [ -s "$ST/rename-offer.json.tmp" ] && mv "$ST/rename-offer.json.tmp" "$ST/rename-offer.json"
}
# APPDATA is mounted at its own path, so that what a compose file says of a path means the same in there. The image has
# labels by which this would count as one of Nasby's containers and be stopped with them, so they're emptied. And the image
# is never pulled: at Docker Hub that name could be anybody's.
mover() {  # mover [again]
  on_the_nas || { echo "Docker doesn't say where Nasby's folder is."; return 1; }
  data=${at%/*}
  case "$at" in /*/onenas|/*/nasby) ;; *) echo "Nasby's folder isn't called onenas."; return 1 ;; esac
  case "$data/" in /usr/|/usr/local/|/usr/local/bin/*|/usr/local/libexec/*|/usr/bin/*|/usr/lib/*|/usr/libexec/*|/bin/*|/sbin/*|/lib/*|/etc/*|/dev/*|/proc/*|/sys/*|/var/|/var/run/*|/run/*)
    echo "Nasby's folder is in $data, which belongs to the NAS's system."; return 1 ;; esac
  sock=${DOCKER_SOCK:-/var/run/docker.sock}
  docker rm -f "$MOVER" > /dev/null 2>&1
  docker run -d --pull never --name "$MOVER" --restart always --network none --label com.docker.compose.project= --label com.docker.compose.service= \
    -e RENAME_IN="$data" -e RENAME_AGAIN="${1:-}" -v "$sock:/var/run/docker.sock" -v "$data:$data" \
    "$(docker inspect --format '{{.Image}}' "$me")" sh /rename.sh 2>&1 > /dev/null
}
rename_apply() {
  late=$(jq -r 'select(now - . > 600)' "$ST/rename-request" 2>/dev/null); rm -f "$ST/rename-request"
  ! renaming || return 0                                                              # asked for twice
  [ -z "$late" ] || { rename_says failed "The updater wasn't running when you asked for this, so nothing was changed."; return 0; }
  rename_says running "Starting"
  sync "$ST/rename-status.json" "$ST" 2>/dev/null || sync        # rename.sh knows Nasby's folder by this file, and Docker starts it again after a power cut
  said=$(mover) && return 0
  docker rm -f "$MOVER" > /dev/null 2>&1
  rename_says failed "It couldn't be started, so nothing was changed: $(printf '%s' "$said" | tr '\n' ' ' | cut -c1-300)"
}
# The container that does it was stopped, or never got to start before the power went: it's started (running, that does
# nothing). Or it's gone and never said how it ended, so somebody removed it: another one finds what that one wrote down,
# and goes back. (Looked for first and asked afterwards: it says how it ended before it takes itself away.)
hold() {
  there=$(docker ps -aq --filter "name=^/$MOVER\$" 2>/dev/null) || return 0
  renaming || return 0
  if [ -n "$there" ]; then docker start "$MOVER" > /dev/null 2>&1; else mover again >> "$ST/rename.log"; fi
}

# When this script starts, no update and no refresh is under way. A "running" left behind is one that was cut short
# (the NAS was turned off, say): say so, or the pages wait for it for ever, without a button to start it again.
left_running() { [ "$(jq -r '.state // ""' "$ST/$1" 2>/dev/null)" = running ]; }
if left_running update-status.json; then
  TAG=$(jq -r '.tag // ""' "$ST/update-status.json"); log "the update to $TAG was interrupted"
  status failed "The update was interrupted: the NAS or the updater restarted in the middle of it. Start it again."
fi
if left_running system-refresh.json; then sysstatus failed "It stopped partway. Nasby kept what it had; try it again."; fi
if [ "$(cat "$ST/chip-status" 2>/dev/null)" = building ]; then
  log "building the worker for the graphics chip was interrupted"; chipenv ""; echo failed > "$ST/chip-status"
fi
rm -f "$ST/addons-pulling"                            # an add-on's server is asked for again when Nasby itself starts
# A choice of volumes that was being applied when this script last stopped (drives_apply): nothing says how far that got, so
# it's applied once more. Only once: cut short again, it may be Nasby, started with that list, that takes the NAS down, and
# the page says what happened instead. And not when another list has been asked for since: that's the one to apply.
if [ -f "$ST/drives-doing" ]; then
  if [ -f "$ST/drives-request" ]; then :
  elif [ "$(stamp drives-doing)" -lt 1 ]; then log "applying drives was interrupted; taking it up again"; echo 1 > "$ST/drives-request"
  else
    log "applying drives was interrupted again"
    echo "Applying the choice of volumes was interrupted twice: the NAS or the updater restarted in the middle of it." > "$ST/drives-error"
  fi
  rm -f "$ST/drives-doing"
fi
# A restart, or a look at an app's log, that was asked for just before it stopped is only still wanted when it wasn't away
# for long: days later an app would restart out of the blue. Both files hold the time it was asked for.
for f in apps-request.json restart-request; do
  late=$(jq -r 'select(now - (.at? // .) > 600) | if type == "object" then "\(.action) \(.name)" else "Restart Nasby" end' "$ST/$f" 2>/dev/null)
  [ -z "$late" ] || { log "not done, since it was asked for too long ago: $late"; rm -f "$ST/$f"; }
done

# Says the updater is there: the pages take it for gone once the time in this file is two minutes old. The time is
# worked out first and then written by the shell itself: while `date` wrote it, the file was empty for a moment.
alive() { t=$(date -u +%s) && echo "$t" > "$ST/updater-alive"; }
# An update, the refresh or a slow look for newer images takes longer than that, and each runs inside one turn of the
# loop below. So a helper says it too, for as long as this script is there.
if [ -z "$ONCE" ]; then
  ( while sleep "$EVERY" && kill -0 $$ 2>/dev/null; do alive; done ) &
fi
while true; do
  now=$(date -u +%s)
  [ ! -f "$ST/rename-request" ] || rename_apply
  if renaming; then
    hold; alive
    [ -z "$ONCE" ] || exit 0
    sleep 5; continue
  fi
  if [ -S "${DOCKER_SOCK:-/var/run/docker.sock}" ]; then
    [ -f "$ST/apps-request.json" ] && app_request
    [ -f "$ST/drives-request" ] && drives_apply
    [ -f "$ST/addons-request" ] && addons_apply
    [ -f "$ST/reader-request" ] && reader_apply
    [ -f "$ST/restart-request" ] && restart_apply
    [ -f "$ST/chip-request" ] && chip_apply
    if [ $((now - heal_at)) -ge 60 ]; then heal_at=$now; heal; fi
    if [ $((now - apps_at)) -ge 600 ] || { [ $((now - apps_at)) -ge 60 ] && wanted; } || [ -f "$ST/apps-refresh" ]; then rm -f "$ST/apps-refresh"; apps; rename_offer; apps_at=$now; fi
    if [ $((now - images_at)) -ge 86400 ]; then newest; images_at=$now; fi
    [ -f "$ST/update-request.json" ] || { refresh_due && system_refresh; }
  fi
  [ $((now - alive_at)) -ge 30 ] && { alive_at=$now; alive; }
  if [ -f "$ST/update-request.json" ]; then
    REQ=$(cat "$ST/update-request.json"); rm -f "$ST/update-request.json"
    TAG=$(echo "$REQ" | jq -r '.tag // ""'); SHA=$(echo "$REQ" | jq -r '.sha // ""')
    REPO=$(own_name "$(echo "$REQ" | jq -r '.repo // ""')"); BRANCH=$(echo "$REQ" | jq -r '.branch // "main"')
    TOKEN=$(echo "$REQ" | jq -r '.token // ""'); REQ=""
    : > "$ST/update.log"
    if ! echo "$SHA" | grep -Eq '^[0-9a-f]{40}$' || ! echo "$REPO" | grep -Eq '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$'; then
      status failed "Bad update request"; continue
    fi
    if [ "$REPO" != "$ALLOWED_REPO" ] || [ "$BRANCH" != "$ALLOWED_BRANCH" ] || \
       ! echo "$BRANCH" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$'; then
      log "Refused an update from $REPO@$BRANCH (only $ALLOWED_REPO@$ALLOWED_BRANCH is allowed, set in .env)"
      status failed "Refused: updates only come from $ALLOWED_REPO ($ALLOWED_BRANCH), which is set in .env on the NAS"; continue
    fi
    status running "Downloading $TAG"
    log "Updating to $TAG ($SHA) from $REPO@$BRANCH"
    cd "$APP" || { status failed "Nasby folder not mounted"; continue; }
    [ -d .git ] || git init -q
    PREV=$(git rev-parse -q --verify HEAD 2>/dev/null || true)
    if [ -n "$TOKEN" ]; then
      B64=$(printf 'x-access-token:%s' "$TOKEN" | base64 | tr -d '\n')
      set -- -c "http.extraHeader=Authorization: Basic $B64"
    else
      set --
    fi
    TOKEN=""; B64=""
    if ! git "$@" fetch -q "$GIT_BASE/$REPO.git" "$BRANCH" >> "$ST/update.log" 2>&1; then
      status failed "Couldn't download from GitHub (check the token in Settings > Updates)"; continue
    fi
    set --
    if ! git cat-file -e "$SHA^{commit}" 2>/dev/null; then
      status failed "That version isn't on $BRANCH any more. Check for updates again."; continue
    fi
    git reset -q --hard "$SHA" >> "$ST/update.log" 2>&1 || { status failed "Couldn't unpack $TAG"; continue; }
    echo "$TAG" > "$ST/deployed-version"
    status running "Rebuilding Nasby $TAG (a few minutes)"
    if rebuild; then
      log "Done"; status done "Updated to $TAG"
    elif [ -n "$PREV" ]; then
      log "Rebuild failed, rolling back to $PREV"
      git reset -q --hard "$PREV" && rebuild last
      status failed "The new version didn't build, so Nasby went back to the previous one. Details are in the log."
    else
      status failed "The new version didn't build. Details are in the log."
    fi
  fi
  [ -n "$ONCE" ] && exit 0
  sleep 5
done
