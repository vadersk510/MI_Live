#!/bin/bash
# EEG watchdog, started by run_headset.sh:  eeg_watchdog.sh <starter pid> <bridge log>      (25 Nov 2026)
# Makes sure the headphones' EEG is back within 30 s after any drop.
#   The bridge already reconnects by itself (no EEG for 5 s -> reconnect, ~3-10 s). This catches the cases
#   where it does not come back: no "headphones connected ... samples/s" status for 22 s ->
#     1st time: stop the bridge; run_headset.sh starts a fresh one 1 s later
#     2nd time in a row: also switch the Bluetooth adapter off and on (clears a stuck BlueZ link)
# Every action is written to the bridge log as "[watchdog] ...".
PARENT="$1"; LOG="$2"
LIMIT="${EEG_WATCHDOG_S:-22}"
[ -n "$LOG" ] || exit 0
say() { echo "[watchdog] $(date +%H:%M:%S) $*"; }
healthy() {   # the bridge's last status line (every 5 s) says connected with a real sample rate
    local l r
    l="$(grep -E '^\[bridge\] .*samples/s to MI Live' "$LOG" 2>/dev/null | tail -n 1)"
    echo "$l" | grep -q "headphones connected" || return 1
    r="$(echo "$l" | grep -oE '[0-9]+ samples/s' | grep -oE '^[0-9]+')"
    [ "${r:-0}" -ge 100 ]
}
nstat() { local n; n=$(grep -c -E '^\[bridge\] .*samples/s to MI Live' "$LOG" 2>/dev/null); echo "${n:-0}"; }

sleep "${EEG_WATCHDOG_START:-15}"                # first connection after power-on: give the search time
t_ok=$(date +%s); kicks=0; seen=$(nstat); bad=0
while kill -0 "$PARENT" 2>/dev/null; do
    now=$(date +%s)
    n=$(nstat)
    [ "$n" -lt "$seen" ] && seen=0                          # log was reset
    if [ "$n" -gt "$seen" ] && healthy; then                # a NEW status line that says "connected, ~250/s"
        [ "$bad" = 1 ] && say "EEG back ($((now - t_ok)) s without)"
        t_ok=$now; kicks=0; bad=0
    fi
    seen=$n
    [ $((now - t_ok)) -ge 8 ] && bad=1
    if [ $((now - t_ok)) -ge "$LIMIT" ]; then
        kicks=$((kicks + 1))
        if [ "$kicks" -ge 2 ]; then
            say "no EEG for $LIMIT s again - Bluetooth adapter off/on + fresh driver"
            ( timeout 5 bluetoothctl power off ) >/dev/null 2>&1; sleep 1
            ( timeout 5 bluetoothctl power on ) >/dev/null 2>&1
            kicks=0
        else
            say "no EEG for $LIMIT s - starting a fresh driver"
        fi
        pkill -f "capsule_bridge --port 5006" 2>/dev/null
        t_ok=$(date +%s)
    fi
    sleep 2
done
