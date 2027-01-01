#!/bin/sh
# Every EVERY_MIN minutes (and when the Status page asks): smartctl's report for each drive it finds,
# saved as /state/smart/<n>.json, with the list of drives in /state/smart/scan.json.
# DRIVE_HEALTH=off in .env turns it off. /state/health-test ("<device> <type>", written by the Status
# page's "Run a short self-test") starts a drive's own short test; it's read again when that's done. That's one
# drive at a time: for a second one Nasby waits (10 seconds) until this file is gone.
# Every few minutes it also notes how the NAS's storage is laid out, in /state/storage: the drives and
# partitions (lsblk), what's mounted where on the NAS itself (/proc/1/mountinfo; the container shares
# the NAS's process list for this), how full each of those is, and the RAID arrays and pools the
# NAS's kernel keeps (mdadm's /proc/mdstat, btrfs and ZFS in /sys and /proc). It only reads.
# A drive that's asleep isn't woken for the hourly look: its last report is kept, with its date, and <n>.asleep
# says so. One that has no report yet gets a real look, and so does every drive when "Check now" is pressed.
set -u
ST=${ST:-/state}
EVERY=${EVERY_MIN:-60}
case "$EVERY" in ''|*[!0-9]*) EVERY=60 ;; esac
ONCE=${ONCE:-}
SYS=${SYS:-/sys}; DEV=${DEV:-/dev}         # somewhere else in the tests
mkdir -p "$ST/smart"

# Which drive is behind a device's name, as the kernel remembers it (asking wakes nothing). The names move about
whose() { cat "$SYS/class/block/${1#/dev/}/device/wwid" 2>/dev/null; }

# The report there already is of this drive (<device> [<type>]), if any
had() {
  for f in "$ST/smart/"[0-9]*.json; do
    # (behind a RAID controller the report can call a type "sat+" what the scan called it without)
    [ -f "$f" ] && grep -qF "\"name\": \"$1\"" "$f" && { [ -z "${2:-}" ] || grep -qF -e "\"type\": \"$2\"" -e "+$2\"" "$f"; } || continue
    [ "$(cat "${f%.json}.id" 2>/dev/null)" = "$(whose "$1")" ] || [ ! -f "${f%.json}.id" ] || continue
    echo "$f"; return
  done
}

# One drive's report into <file> (<device> [<type>]). $asked: somebody pressed "Check now"
look() {
  out=$1; dev=$2; type=${3:-}
  old=$(had "$dev" "$type"); nap=
  # Only ATA drives have a standby to ask about (also those in USB boxes and behind SATA controllers). NVMe has none
  case "$type:$dev" in nvme*|snt*|*:/dev/nvme*) ;; *) [ -n "$asked" ] || [ -z "$old" ] || nap="-n standby,3" ;; esac
  smartctl $nap -j -a ${type:+-d "$type"} "$dev" > "$out" 2>/dev/null
  # 3 is what it was told to end with when the drive is asleep (no real look ends so): what it printed then has no data
  if [ $? = 3 ] && [ -n "$nap" ]; then cp -p "$old" "$out"; : > "${out%.json}.asleep"; fi
  whose "$dev" > "${out%.json}.id"
}

check() {
  tmp="$ST/smart/.new"; rm -rf "$tmp"; mkdir -p "$tmp"
  smartctl --scan-open -j > "$tmp/scan.json" 2> "$tmp/scan.err"
  n=0
  smartctl --scan-open 2>/dev/null | sed 's/#.*//' | while read -r dev opt type rest; do
    [ -n "$dev" ] || continue
    n=$((n + 1))
    [ "$opt" = "-d" ] || type=
    look "$tmp/$n.json" "$dev" "$type"
  done
  rm -rf "$ST/smart/prev"; mkdir -p "$ST/smart/prev"
  mv "$ST/smart/"*.json "$ST/smart/prev/" 2>/dev/null
  rm -f "$ST/smart/"*.asleep "$ST/smart/"*.id
  mv "$tmp/"*.json "$ST/smart/" 2>/dev/null
  mv "$tmp/"*.asleep "$tmp/"*.id "$ST/smart/" 2>/dev/null
  rm -rf "$tmp"
  date -u +%FT%TZ > "$ST/smart/checked"
}

SKIPMP='^/(proc|sys|dev|run|boot|etc|usr|bin|sbin|lib|lib64|opt|tmp|var/lib/docker|var/lib/containerd|snap|rom|overlay)(/|$)'

storage() {
  out="$ST/.storage-new"; rm -rf "$out"; mkdir -p "$out"
  # This container's /dev has no LVM names, so lsblk here leaves out every volume on LVM (UGREEN, Synology,
  # QNAP). So: the NAS's own lsblk if it has one (everything, with labels); else ours looking at the NAS's
  # /sys and /dev (every device, but no labels); and ours as it always was, whose labels and filesystems
  # fill in what the others don't say (storage.py puts them together).
  COLS=NAME,KNAME,PATH,TYPE,SIZE,MODEL,SERIAL,ROTA,TRAN,FSTYPE,LABEL,UUID,MAJ:MIN,RM
  good() { grep -q '"blockdevices"' "$1" 2>/dev/null && grep -q '"name"' "$1"; }
  if nsenter -t 1 -m -- lsblk -J -b -o "$COLS" > "$out/lsblk.json" 2>/dev/null && good "$out/lsblk.json"; then echo nas > "$out/lsblk-from"
  elif lsblk --sysroot /proc/1/root -J -b -o "$COLS" > "$out/lsblk.json" 2>/dev/null && good "$out/lsblk.json"; then echo outside > "$out/lsblk-from"
  else lsblk -J -b -o "$COLS" > "$out/lsblk.json" 2>/dev/null; echo here > "$out/lsblk-from"; fi
  # Without the NAS's own, only ours says which filesystem is on a device, going by this container's /dev. That has what there
  # was when the container started: a stick that was plugged in since gets its place in there too, or nobody could tell which
  # one it is (storage.py goes by that).
  [ "$(cat "$out/lsblk-from")" = nas ] || for d in "$SYS"/class/block/*/dev; do
    n=${d%/dev}; n=${n##*/}
    { IFS=: read -r major minor < "$d"; } 2>/dev/null || continue
    [ "$(stat -c %t:%T "$DEV/$n" 2>/dev/null)" = "$(printf %x:%x "$major" "$minor")" ] || { rm -f "$DEV/$n"; mknod "$DEV/$n" b "$major" "$minor"; } 2>/dev/null
  done
  lsblk -J -b -o "$COLS" > "$out/lsblk-here.json" 2>/dev/null
  cat /proc/1/mountinfo > "$out/mountinfo" 2>/dev/null
  cat /proc/mdstat > "$out/mdstat" 2>/dev/null
  # A share on another computer that has stopped answering keeps whoever asks about it waiting for as long as it's away. So each
  # place has five seconds to say how full it is, and the ones after it are asked all the same. (Its answer goes to a file: a pipe
  # is read until everything that timeout has started lets go of it, and that can be later than the answer.)
  # The kernel writes a space in a path as \040 and a backslash as \134; one with a tab or a line end in it (\011, \012) is left out
  awk '{print $5}' "$out/mountinfo" 2>/dev/null | sort -u | grep -Ev "$SKIPMP" | grep -v '\\01[12]' | sed 's/\\040/ /g; s/\\134/\\/g' | while IFS= read -r mp; do
    timeout -s KILL 5 stat -f -c '%S %b %a' "/proc/1/root$mp" > "$out/usage.one" 2>/dev/null && printf '%s\t%s\n' "$mp" "$(cat "$out/usage.one")"
  done > "$out/usage"
  rm -f "$out/usage.one"
  for d in /sys/fs/btrfs/*/; do
    [ -d "$d/devices" ] || continue
    u=$(basename "$d")
    prof=$(ls -d "$d"allocation/data/*/ 2>/dev/null | xargs -n1 basename 2>/dev/null | tr '\n' ' ')
    devs=$(ls "$d/devices" 2>/dev/null | tr '\n' ' ')
    miss=0; errs=0
    for di in "$d"devinfo/*/; do
      [ -d "$di" ] || continue
      [ "$(cat "$di/missing" 2>/dev/null)" = 1 ] && miss=$((miss + 1))
      e=$(awk '{s+=$2} END {print s+0}' "$di/error_stats" 2>/dev/null); errs=$((errs + ${e:-0}))
    done
    printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$u" "$(cat "$d/label" 2>/dev/null)" "$prof" "$devs" "$miss" "$errs"
  done > "$out/btrfs"
  for p in /proc/spl/kstat/zfs/*/state; do
    [ -f "$p" ] && printf '%s\t%s\n' "$(basename "$(dirname "$p")")" "$(cat "$p")"
  done > "$out/zfs" 2>/dev/null
  date -u +%FT%TZ > "$out/checked"
  rm -rf "$ST/storage.old"; [ -d "$ST/storage" ] && mv "$ST/storage" "$ST/storage.old"
  mv "$out" "$ST/storage"; rm -rf "$ST/storage.old"
}

while true; do
  date -u +%s > "$ST/health-alive"
  # First what's mounted where, which takes a moment: Nasby waits for it when it starts, to know which disk is in each
  # place (storage.py). The drives' SMART data can take minutes, when they have to wake up for it.
  slast=$(cat "$ST/storage/at" 2>/dev/null || echo 0)
  snow=$(date -u +%s)
  if [ -f "$ST/storage-request" ] || [ $((snow - slast)) -ge 300 ]; then
    rm -f "$ST/storage-request"; mkdir -p "$ST/storage"
    storage; echo "$snow" > "$ST/storage/at"
  fi
  if [ "${DRIVE_HEALTH:-on}" = "off" ]; then
    rm -rf "$ST/smart"; mkdir -p "$ST/smart"; echo off > "$ST/smart/off"
  else
    rm -f "$ST/smart/off"
    last=$(cat "$ST/smart/checked-at" 2>/dev/null || echo 0)
    now=$(date -u +%s)
    if [ -f "$ST/health-request" ] || [ $((now - last)) -ge $((EVERY * 60)) ]; then
      # "Check now" writes something into it; the end of a self-test only makes the file, and wakes no other drive
      asked=; [ -s "$ST/health-request" ] && asked=1
      rm -f "$ST/health-request"
      check
      echo "$now" > "$ST/smart/checked-at"
    fi
  fi
  if [ -f "$ST/health-test" ]; then
    read -r dev typ < "$ST/health-test" || true
    rm -f "$ST/health-test"
    case "$dev" in *..*|*[!A-Za-z0-9/_-]*) dev="" ;; /dev/?*) ;; *) dev="" ;; esac
    # What smartctl's own types are written with, and nothing else ("sat+megaraid,8", "areca,2/3"): it goes onto its command line
    case "$typ" in ''|*[!A-Za-z0-9,_+/-]*) typ=auto ;; esac
    if [ -n "$dev" ]; then
      smartctl -t short -d "$typ" "$dev" > /dev/null 2>&1
      tnow=$(date -u +%s)
      echo $((tnow + 180)) > "$ST/smart/test-until"
      # And which drive it's on, a line for each test that's under way ("<when it's done> <device> <type>": the drives on a
      # RAID controller are all reached by one device): a drive's page says "Testing" of its own alone. (An older Nasby
      # reads the time above, and says it of every drive.)
      { awk -v now="$tnow" -v dev="$dev" -v typ="$typ" '$1 > now && !($2 == dev && $3 == typ)' "$ST/smart/test-on" 2>/dev/null; echo "$((tnow + 180)) $dev $typ"; } > "$ST/smart/test-on.new" \
        && mv "$ST/smart/test-on.new" "$ST/smart/test-on"
    fi
  fi
  tuntil=$(cat "$ST/smart/test-until" 2>/dev/null || echo 0)
  if [ "$tuntil" != 0 ] && [ "$(date -u +%s)" -ge "$tuntil" ]; then
    rm -f "$ST/smart/test-until" "$ST/smart/test-on"; touch "$ST/health-request"      # the last test is done: read the results
  fi
  [ -n "$ONCE" ] && exit 0
  for n in 1 2 3 4 5 6; do sleep 5; { [ -f "$ST/health-test" ] || [ -f "$ST/storage-request" ]; } && break; done      # half a minute, or till a self-test or a look at the storage is asked for
done
