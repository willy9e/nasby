#!/bin/sh
# How Nasby is started, for updater.sh and rename.sh, which both read this file in. They say where Nasby's folder ($APP) and its
# state folder ($ST) are, and have a log() of their own.

long() { { wc -c < "$1"; } 2>/dev/null || echo 0; }                   # how long a log is, and what was written to it since it was that long
since() { tail -c "+$(($2 + 1))" "$1"; }

# Starts Nasby: start_up "last" (or "") <the log> <the command>. Docker refuses a container with a volume that went away
# and left its mount there, dead (a drive that was pulled out, a share whose server is off), and by then it has stopped
# the one that was running: Nasby would stay down, with no page left to say why. So the volumes that Docker names are
# left out, and it's tried again. With "last", when there's no other way left, that's all of them if it names none and
# Nasby is down. They count as unplugged then: they stay on the list, and the scanner keeps their files in the index.
# If that doesn't help either, it wasn't about them, and what did start gets them back. What Docker says of the port (another
# app has it, or the NAS's firewall was set up anew and Docker's own rules went with the old one) is never about them: the
# scanner and the inbox run then, and each try without the volumes would cut them off.
# Settings → Drives & folders shows what Docker said, and its button asks for them again.
down() { [ "$(cd "$APP" && docker compose ps -q --status running web worker intake 2>/dev/null | grep -c .)" -lt 3 ]; }
taken() { printf '%s' "$1" | grep -qE 'port is already allocated|address already in use|cannot assign requested address|programming external connectivity'; }
start_up() {
  last=$1; into=$2; shift 2
  vols=$(cat "$ST/drives.compose.yml" 2>/dev/null); why=""; listed=""
  while true; do
    size=$(long "$into")
    (cd "$APP" && "$@") >> "$into" 2>&1 && break
    said=$(since "$into" "$size" | tail -c 8000)
    gone=$(jq -c --arg said "$said" '[.services[]?.volumes[]?.source] | unique | map(select(. as $path | $said
        | test("(^|[^A-Za-z0-9/._@-])" + ($path | gsub("[.]"; "[.]")) + "([^A-Za-z0-9/ ._@-]|$)")))' "$ST/drives.compose.yml" 2>/dev/null)
    if [ "$gone" = "[]" ] && [ -n "$last" ] && ! taken "$said" && down; then
      gone=$(jq -c '[.services[]?.volumes[]?.source] | unique' "$ST/drives.compose.yml")
      [ "$gone" = "[]" ] || { listed=$(cat "$ST/drives.compose.yml"); named=$why; }
    fi
    case "$gone" in ''|'[]')                                         # it's about something else, so they stay as they were
      [ -z "$listed" ] || { printf '%s\n' "$listed" > "$ST/drives.compose.yml"; (cd "$APP" && "$@") >> "$into" 2>&1 && why=$named && break; }   # this time it works
      [ -z "$why" ] || printf '%s\n' "$vols" > "$ST/drives.compose.yml"
      return 1 ;;
    esac
    log "Docker refuses it. Starting Nasby without $(printf '%s' "$gone" | jq -r 'join(", ")')"
    why="$why$(printf '%s\n' "$said" | tail -5)
"
    jq --argjson gone "$gone" '(.services[].volumes) |= map(select(.source | IN($gone[]) | not))' "$ST/drives.compose.yml" > "$ST/drives.compose.yml.tmp" \
      && mv "$ST/drives.compose.yml.tmp" "$ST/drives.compose.yml" || return 1
  done
  [ -z "$why" ] || { rm -f "$ST/drives-applied"; printf '%s' "$why" > "$ST/drives-error"; }
}

# Waits until the pages answer (in Nasby's folder)
webup() { i=0; while [ $i -lt "${WEB_TRIES:-60}" ]; do docker compose exec -T web python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/health', timeout=5)" >/dev/null 2>&1 && return 0; i=$((i + 1)); sleep 3; done; return 1; }
