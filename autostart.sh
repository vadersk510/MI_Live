#!/bin/bash
# Started at power-on (after the automatic login) by ~/.config/autostart/mi-live.desktop - see setup_autostart.sh.
# 1. waits for the Wi-Fi (up to 60 s; MI Live starts anyway without it, only the phone page needs it)
# 2. makes sure Bluetooth is on
# 3. starts MI Live: with the bot (Arduino + phone page) or without, as chosen in setup_autostart.sh.
#    MI Live's headphones driver then searches for the headphones and connects by itself, and keeps
#    reconnecting if they drop - just switch the headphones on.
# Log: ~/.mi_live_autostart.log      Turn off: bash setup_autostart.sh off
ROOT="$(cd "$(dirname "$0")" && pwd)"
LOG="$HOME/.mi_live_autostart.log"
[ -f "$LOG" ] && [ "$(stat -c %s "$LOG" 2>/dev/null || echo 0)" -gt 1000000 ] && mv -f "$LOG" "$LOG.old"
exec >> "$LOG" 2>&1
say() { echo "[autostart] $(date '+%Y-%m-%d %H:%M:%S') $*"; }
MODE="$(cat "$HOME/.mi_live_autostart" 2>/dev/null)"; MODE="${MODE:-bot}"
say "start (mode: $MODE)"
[ "$MODE" = off ] && { say "autostart is off - nothing to do"; exit 0; }

# only one MI Live: if one is already open (started by hand), don't start a second
if pgrep -f "live.py --source" >/dev/null 2>&1; then say "MI Live is already running - not starting another"; exit 0; fi

# Wi-Fi: NetworkManager connects by itself (setup_autostart.sh made it automatic); wait for it a little
if command -v nmcli >/dev/null 2>&1; then
    for _ in $(seq 60); do
        nmcli -t -f STATE general 2>/dev/null | grep -q '^connected' && break
        sleep 1
    done
    say "network: $(nmcli -t -f STATE general 2>/dev/null)  wifi: $(nmcli -t -f ACTIVE,SSID dev wifi 2>/dev/null | grep '^yes' | cut -d: -f2)"
fi

# Bluetooth: adapter on (the boot service does this too; harmless to repeat)
if command -v bluetoothctl >/dev/null 2>&1; then
    for _ in $(seq 20); do
        ( timeout 5 bluetoothctl show ) 2>/dev/null | grep -q "Powered: yes" && break
        ( timeout 5 bluetoothctl power on ) >/dev/null 2>&1
        sleep 1
    done
    say "bluetooth: $( ( timeout 5 bluetoothctl show ) 2>/dev/null | grep -E 'Controller|Powered' | tr '\n' ' ')"
fi

pkill -f bt_audio_keeper.sh 2>/dev/null     # old helper (25 Nov): the audio is managed by keep_awake.sh now

sleep 3      # let the desktop finish loading
case "$MODE" in
    headset) say "starting MI Live (headphones)";               exec bash "$ROOT/run_headset.sh" ;;
    *)       say "starting MI Live + bot (headphones, Arduino, phone page)"; exec bash "$ROOT/run_headset_bot.sh" ;;
esac
