#!/system/bin/sh
# hostwatch.sh (technolexa): the root duties hassmic's satellite does on an Echo besides voice, for when TECHO5 Panel
# owns the mic and hassmic's satellite stays off. Written for and run on an Echo Show 5 1st gen (checkers, Fire OS
# 6574.1 build 8149) under echo-dot-assist (hassmic); see docs/install.md "Hand over from hassmic".
#
# Started once per boot by the hassmic.conf hook (device/hassmic.conf.fragment) in place of the satellite: hassmic's
# init service "hassmic" (root, u:r:su:s0, oneshot at sys.boot_completed) runs main.sh satellite, which sources
# hassmic.conf; while /data/local/technolexa/hassmic-satellite-off exists the hook starts this and exits.
# Only stock Fire OS tools (toybox, am, svc, settings, hwclock) and hassmic's own lockdown.sh; nothing of hassmic's is
# changed.
#
#   clock     Home Assistant's HTTP Date header (GET /manifest.json: no login, so no "Login attempt failed" in HA as
#             /api/'s 401 would make), from the addresses in hostwatch.conf beside this script, tried in order:
#             HA_TAILNET (optional: HA through a tunnel such as a Tailscale node on the Echo) then HA_LAN
#             ("<address>:<port>" on the LAN). At start, then every 30 min; set when 2 s or more off (the header has
#             whole seconds), RTC written too. Android's own time sync cannot get out (hassmic's egress lock). After a
#             power cut the Show 5 starts days behind (its clock does not survive), and Tailscale then refuses its
#             control server's certificate as not yet valid: keep a LAN address here so the clock can recover.
#   android   Amazon's WifiDiags off after every system_server start: its captive-portal test fails behind the egress
#             lock and it then bounces the Wi-Fi link (hassmic device.conf ANDROID_BROADCASTS, main.sh android_tell).
#   cloud     Amazon's cloud/updater daemons that start after "on boot" stopped (lockdown.sh services), checked each
#             minute.
#   firewall  The egress lock checked every 30 s (lockdown.sh check); wrong twice in a row: rules loaded and the
#             firewall service restarted, as hassmic's netwatch fwcheck does.
#   internet  Says (once, at start) if TECHO5 Panel lost its egress slot (hassmic device.conf KIOSK_PACKAGE).
#   wi-fi     Android's Wi-Fi sleep policy kept at "never" (2); address changes logged; 5 minutes without an address
#             while Wi-Fi is on: Wi-Fi switched off and on once (not again for 30 min).
#   memory    One line an hour: system_server's PSS against its soft limit in Amazon's memory guardrail
#             (perfrecoveryd, which SIGTERMs a listed process over its soft limit once the Echo has been idle 15 min,
#             and without Alexa it always is), its pid and the uptime (a new pid, uptime on: it was restarted; uptime
#             from 0: a reboot), MemAvailable, and whether perfrecoveryd runs (newer echo-dot-assist builds stop it).
#             Only logged: read these lines from your own monitoring (docs/gotchas.md "memory guardrail").
#
# Log: /data/local/technolexa/hostwatch.log (one old copy, .1). Stop: kill "$(cat /data/local/technolexa/hostwatch.pid)".
# Never "pkill -f hostwatch": it matches the shell that runs it.

ROOT=/data/local/technolexa
LOG=$ROOT/hostwatch.log
PIDF=$ROOT/hostwatch.pid
LOG_MAX=262144
HA_TAILNET=
HA_LAN=
CLOCK_EVERY=1800
CLOCK_RETRY=30
CLOCK_MIN_OFF=2
FW_EVERY=30
CLOUD_EVERY=60
WIFI_NOADDR=300
WIFI_TOGGLE_GAP=1800
WLAN=wlan0
MEM_EVERY=3600
GUARD=/system/etc/perfrecoveryd/perfrecoveryd_memory_guardrail.json

D=/data/local/hassmic/ota/current
[ -f $D/lockdown.sh ] || D=/system/hassmic

say() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> $LOG; }
up() { cut -d. -f1 /proc/uptime; }

[ -f $ROOT/hostwatch.conf ] && . $ROOT/hostwatch.conf

# one copy: a second start (the hook runs again on "start hassmic") leaves the running one alone
if [ -f $PIDF ]; then
    p=$(cat $PIDF 2>/dev/null)
    case "$p" in ''|*[!0-9]*) ;; *)
        case "$(tr '\0' ' ' < /proc/$p/cmdline 2>/dev/null)" in *hostwatch.sh*) exit 0;; esac;;
    esac
fi
echo $$ > $PIDF

# hassmic's lists for this model: ANDROID_BROADCASTS (and the service lists lockdown.sh reads itself)
CLOUD_SERVICES= ALEXA_SERVICES= UPDATE_SERVICES= UPDATE_ONDEMAND= ANDROID_BROADCASTS= KIOSK_PACKAGE=
. $D/device.conf 2>/dev/null || say "!! $D/device.conf not readable: no Android broadcasts, no daemon list"
WATCHED="$ALEXA_SERVICES $UPDATE_SERVICES $UPDATE_ONDEMAND $CLOUD_SERVICES"

rotate_log() {
    [ "$(wc -c < $LOG 2>/dev/null || echo 0)" -gt $LOG_MAX ] || return 0
    cp $LOG $LOG.1 && : > $LOG && say "== log rotated, previous part in $LOG.1"
}

# "<our epoch when the answer came> <HA's epoch>" from HA at $1 ("<address>:<port>"), or nothing. toybox nc quits when
# its input ends, so the input stays open a few seconds; the answer is read as it arrives.
ha_date() {
    (printf 'GET /manifest.json HTTP/1.0\r\nHost: localhost\r\n\r\n'; sleep 4) | timeout 10 toybox nc -w 8 ${1%:*} ${1##*:} 2>/dev/null |
    while IFS= read -r l; do
        case "$l" in
        [Dd]ate:*)
            l=$(echo "${l#*:}" | tr -d '\r'); l=${l# }
            # TZ=UTC, not -u: this toybox ignores -u when it parses (it read 03:53 GMT in the local time zone,
            # 12 h off). Only a time that prints back as the same header counts.
            t=$(TZ=UTC date -D '%a, %d %b %Y %T GMT' -d "$l" +%s 2>/dev/null)
            [ -n "$t" ] && [ "$(TZ=UTC date -d @$t '+%a, %d %b %Y %T GMT' 2>/dev/null)" = "$l" ] && echo "$(date +%s) $t"
            break;;
        esac
    done
}

clock_ok= clock_via= clock_lost=
clock_check() {
    local l t d now a via
    for via in $HA_TAILNET $HA_LAN; do
        set -- $(ha_date $via)
        [ $# = 2 ] && break
    done
    if [ $# != 2 ]; then
        # said once until it answers again: a clock days behind (a power cut) shows here first
        [ -n "$clock_lost" ] || say "clock: Home Assistant not reached at $(echo $HA_TAILNET $HA_LAN); ours reads $(date -u '+%Y-%m-%d %H:%M:%S') UTC"
        clock_lost=1 clock_via=
        return 1
    fi
    clock_lost=
    l=$1 t=$2
    [ "$via" = "$clock_via" ] || { [ -z "$clock_via" ] && [ "$via" = "$HA_TAILNET" ] || say "clock: Home Assistant answers at $via"; clock_via=$via; }
    case "$t" in ''|*[!0-9]*) return 1;; esac
    if [ ${#t} -ne 10 ] || [ $t -lt 1767225600 ]; then say "clock: Home Assistant said $t, not a time of ours, ignored"; return 1; fi
    d=$((t - l))
    if [ $d -lt $CLOCK_MIN_OFF ] && [ $d -gt -$CLOCK_MIN_OFF ]; then
        [ -n "$clock_ok" ] || say "clock: within ${CLOCK_MIN_OFF} s of Home Assistant"
        clock_ok=1; return 0
    fi
    now=$(( $(date +%s) + d ))
    if ! date -u @$now > /dev/null 2>&1 || [ $(( $(date +%s) - now )) -gt 2 ] || [ $(( now - $(date +%s) )) -gt 2 ]; then
        say "clock: could not be set (HA $t at $via, ours then $l)"; return 1
    fi
    hwclock -w -u 2>/dev/null
    a=behind; [ $d -lt 0 ] && { d=$((-d)); a=ahead; }
    say "clock: set from Home Assistant at $via, was $d s $a"
    clock_ok=1
}

told= seen= wait=0
android_tell() {
    local ss t act kv out
    [ -n "$ANDROID_BROADCASTS" ] && [ "$(getprop sys.boot_completed)" = 1 ] || return 0
    ss=$(pidof system_server) && [ -n "$ss" ] && [ "$ss" != "$told" ] || return 0
    [ "$ss" = "$seen" ] || { seen=$ss wait=3; }
    [ $wait -gt 0 ] && { wait=$((wait - 1)); return 0; }
    for t in $ANDROID_BROADCASTS; do
        act=${t%%/*} kv=${t#*/}
        out=$(timeout 10 am broadcast -a "$act" --ez "${kv%%=*}" "${kv#*=}" < /dev/null 2>&1)
        case "$out" in *'Broadcast completed'*) continue;; esac
        say "android: $act not sent, again in a minute: $(echo "$out" | tail -n 1 | tr -d '\r' | cut -c1-120)"
        wait=6; return 0
    done
    told=$ss
    say "android: WifiDiags told (system_server $ss): $(echo $ANDROID_BROADCASTS | sed 's/com\.amazon\.android\.service\.//g')"
}

cloud_check() {
    local s on=
    for s in $WATCHED; do [ "$(getprop init.svc.$s)" = running ] && on="$on $s"; done
    [ -n "$on" ] || return 0
    sh $D/lockdown.sh services > /dev/null 2>&1
    say "cloud: stopped Amazon's$on"
}

fwmiss=0
fw_check() {
    local why i
    if why=$(sh $D/lockdown.sh check 2>&1); then fwmiss=0; return 0; fi
    fwmiss=$((fwmiss + 1))
    [ $fwmiss -ge 2 ] || return 0
    fwmiss=0
    say "== firewall: rules wrong on two looks (${why:-no reason given}): rules loaded, firewall service restarted"
    stop hassmic_fw
    i=0; while [ "$(getprop init.svc.hassmic_fw)" = running ] && [ $i -lt 20 ]; do sleep 1; i=$((i + 1)); done
    sh $D/lockdown.sh > /dev/null 2>&1
    start hassmic_fw
}

# "settings" starts a Java VM (~0.5 s): this one each ten minutes, wifi_on only once the address is gone
wifi_policy() {
    local p
    p=$(settings get global wifi_sleep_policy 2>/dev/null | tr -d '\r')
    [ -n "$p" ] && [ "$p" != 2 ] || return 0
    settings put global wifi_sleep_policy 2 && say "wi-fi: sleep policy was $p, set to 2 (never)"
}

addr= noaddr_since= toggled=-100000
wifi_check() {
    local a n
    a=$(ifconfig $WLAN 2>/dev/null | sed -n 's/.*inet addr:\([0-9.]*\).*/\1/p')
    [ "$a" = "$addr" ] || { say "wi-fi: ${a:-no address}${addr:+ (was $addr)}"; addr=$a; }
    n=$(up)
    if [ -n "$a" ]; then noaddr_since=; return 0; fi
    [ -n "$noaddr_since" ] || noaddr_since=$n
    [ "$(settings get global wifi_on 2>/dev/null | tr -d '\r')" = 1 ] || return 0
    [ $((n - noaddr_since)) -ge $WIFI_NOADDR ] && [ $((n - toggled)) -ge $WIFI_TOGGLE_GAP ] || return 0
    toggled=$n
    say "wi-fi: no address for $((n - noaddr_since)) s, switched off and on"
    svc wifi disable; sleep 3; svc wifi enable
}

mem_check() {
    local pss lim avail
    pss=$(timeout 30 dumpsys meminfo system_server 2>/dev/null | sed -n 's/^ *TOTAL *\([0-9][0-9]*\).*/\1/p' | head -n 1)
    lim=$(sed -n '/"system_server"/,/}/s/.*"soft_memory_limit": *\([0-9][0-9]*\).*/\1/p' $GUARD 2>/dev/null | head -n 1)
    avail=$(sed -n 's/^MemAvailable: *\([0-9][0-9]*\).*/\1/p' /proc/meminfo)
    say "memory: system_server pss_kb=${pss:-?} soft_limit_kb=${lim:-none} pid=$(pidof system_server) up_s=$(up) mem_available_kb=${avail:-?} perfrecoveryd=$(getprop init.svc.perfrecoveryd)"
}

i=0
while [ "$(getprop sys.boot_completed)" != 1 ] && [ $i -lt 300 ]; do sleep 2; i=$((i + 1)); done
rotate_log
say "== hostwatch start, uptime $(up)s, hassmic files from $D, time zone $(getprop persist.sys.timezone), clock $(date -u '+%Y-%m-%d %H:%M:%S') UTC, HA at $(echo $HA_TAILNET $HA_LAN)"
[ -n "$HA_TAILNET$HA_LAN" ] || say "!! no Home Assistant address (HA_LAN in $ROOT/hostwatch.conf): the clock is not kept"
# TECHO5's internet (radar, base map) is hassmic's one-app egress slot: device.conf KIOSK_PACKAGE, set by hand in
# hassmic's installed copy, which a hassmic update replaces. Said once per boot, not repaired from here.
[ "$KIOSK_PACKAGE" = app.techo5.panel ] ||
    say "!! TECHO5 Panel has no internet (radar fails): $D/device.conf KIOSK_PACKAGE=${KIOSK_PACKAGE:-empty}, a hassmic update? technolexa docs/install.md"
cloud_check

next_clock=0 next_fw=0 next_cloud=$(( $(up) + CLOUD_EVERY )) next_policy=0 next_mem=$(( $(up) + 120 ))
while :; do
    n=$(up)
    wifi_check
    android_tell
    if [ $n -ge $next_clock ]; then
        if clock_check; then next_clock=$((n + CLOCK_EVERY)); else next_clock=$((n + CLOCK_RETRY)); fi
    fi
    [ $n -ge $next_fw ] && { fw_check; next_fw=$((n + FW_EVERY)); }
    [ $n -ge $next_cloud ] && { cloud_check; rotate_log; next_cloud=$((n + CLOUD_EVERY)); }
    [ $n -ge $next_policy ] && { wifi_policy; next_policy=$((n + 600)); }
    [ $n -ge $next_mem ] && { mem_check; next_mem=$((n + MEM_EVERY)); }
    sleep 10
done
