#!/usr/bin/env bash
# Read-only SSH test for PatFixIt Fleet: shows the data Fleet would collect.
# Usage: ./fleet-probe.sh user@host [user@host ...]
# Changes nothing on the servers and reads no container environment variables.
# Exit codes: 0 = all hosts answered, 1 = at least one failed, 2 = wrong use.
set -u
[[ $# -gt 0 ]] || { echo "Usage: $0 user@host [user@host ...]" >&2; exit 2; }
command -v ssh >/dev/null || { echo "ssh is not installed" >&2; exit 2; }
for h in "$@"; do
  [[ $h =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || { echo "Not a valid user@host: $h" >&2; exit 2; }
done

read -r -d '' PROBE <<'REMOTE' || true
export LC_ALL=C
cpu() { awk '/^cpu /{i=$5+$6; t=0; for(n=2;n<=9;n++) t+=$n; print i, t}' /proc/stat; }
read -r i1 t1 < <(cpu); sleep 1; read -r i2 t2 < <(cpu)
. /etc/os-release
echo "HOST        $(hostname)  |  $PRETTY_NAME  |  kernel $(uname -r)  |  up $(awk '{printf "%dd %dh", $1/86400, ($1%86400)/3600}' /proc/uptime)"
echo "CPU         $(( t2 > t1 ? 100 - 100*(i2-i1)/(t2-t1) : 0 ))%  |  load $(cut -d' ' -f1-3 /proc/loadavg)  |  $(nproc) cores"
awk '/^MemTotal/{t=$2}/^MemAvailable/{a=$2} END{printf "RAM         %d%%  |  %.1f of %.1f GB\n",(t-a)*100/t,(t-a)/1048576,t/1048576}' /proc/meminfo
df -hP / | awk 'NR==2{print "DISK /      " $5 "  |  " $4 " free"}'
[ -r /sys/class/thermal/thermal_zone0/temp ] && echo "TEMP        $(( $(cat /sys/class/thermal/thermal_zone0/temp) / 1000 )) C"
command -v systemctl >/dev/null && echo "FAILED      $(systemctl --failed --no-legend --plain 2>/dev/null | wc -l) services"
[ -e /var/run/reboot-required ] && echo "REBOOT      required"
if ! command -v docker >/dev/null; then echo "DOCKER      not installed"
else
  D=docker; docker ps >/dev/null 2>&1 || D="sudo -n docker"
  if $D ps >/dev/null 2>&1; then
    echo "DOCKER      $($D ps -q | wc -l) running of $($D ps -aq | wc -l)"
    $D ps -a --format 'table {{.Names}}\t{{.State}}\t{{.Status}}\t{{.Image}}'
    [ -n "$($D ps -q)" ] && $D stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}'
  else echo "DOCKER      no access: not running, or this user needs the docker group or passwordless sudo"; fi
fi
exit 0
REMOTE

failed=0
for h in "$@"; do
  echo "=== $h"
  if out=$(ssh -o ConnectTimeout=8 -o ServerAliveInterval=5 -o ServerAliveCountMax=3 "$h" 'bash -s' <<<"$PROBE"); then
    printf '%s\n' "$out" | tr -d '\000-\010\013-\037\177'      # text from a server is only text
  else echo "FAILED (ssh or probe, exit $?)"; failed=1; fi
  echo
done
exit "$failed"
