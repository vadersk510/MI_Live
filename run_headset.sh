#!/bin/bash
# MI Live with the headphones on THIS computer. No training here: models come from the laptop.
# Driver used, in this order:
#   1. BrainBit NeuroSDK2 for this processor (libs/linux/<cpu>/libneurosdk2.so)          -> --source headset
#   2. Neiry Capsule driver (capsule_bridge; on the Jetson through box64, install_box64.sh) -> --source net
# Another person: SUBJECT=Name ./run_headset.sh      Test without headphones: CAPSULE_TYPE=sinwave ./run_headset.sh
. "$(dirname "$0")/_common.sh"
SUBJECT="${SUBJECT:-Sushanth}"
BEST="$MI_ROOT/trainsvm/data/mi_bci/Sushanth/decoders_live/live_2026-11-01_082414.json"   # Sushanth's best model
if [ -z "${MODEL:-}" ] && [ "$SUBJECT" = "Sushanth" ] && [ -f "$BEST" ]; then MODEL="$BEST"; fi
BRIDGE_DIR="$MI_APP/capsule_bridge"
BRIDGE_LOG="$HOME/.mi_live_bridge.log"

if (cd "$MI_APP" && python3 -c "import milive; from milive.driver import status; import sys; sys.exit(0 if status()['ok'] else 1)") 2>/dev/null; then
    mi_run live.py --source headset --no-train --subject "$SUBJECT" ${MODEL:+--model "$MODEL"} "$@"
    exit $?
fi
RUNNER=""
[ "$(uname -m)" = "x86_64" ] || RUNNER="box64"
if [ -x "$BRIDGE_DIR/capsule_bridge" ] && { [ -z "$RUNNER" ] || command -v box64 >/dev/null 2>&1; }; then
    # only ONE driver at a time: stop a driver (and its restart loop) left over from an earlier MI Live
    PIDFILE="$HOME/.mi_live_bridge.pid"
    if [ -f "$PIDFILE" ]; then kill "$(cat "$PIDFILE")" 2>/dev/null; rm -f "$PIDFILE"; fi
    ANC=" $$ "; a=$$                                    # this script and the programs that started it
    while [ "$a" -gt 1 ] 2>/dev/null; do a=$(ps -o ppid= -p "$a" | tr -d ' '); ANC="$ANC$a "; done
    for p in $(pgrep -f '^(/usr)?(/bin/)?bash [^ ]*run_headset\.sh( |$)'); do   # loops of older MI Live windows
        case "$ANC" in *" $p "*) ;; *) kill "$p" 2>/dev/null ;; esac
    done
    pkill -f "capsule_bridge --port 5006" 2>/dev/null
    pkill -f bt_audio_keeper.sh 2>/dev/null           # old helper (25 Nov): it fought the EEG search
    pkill -f "eeg_watchdog.sh" 2>/dev/null
    sleep 1
    : > "$BRIDGE_LOG"
    # audio link OFF first: while the headphones are connected as audio, the EEG search cannot find them
    if [ "${MI_AUDIO:-1}" = 1 ] && command -v bluetoothctl >/dev/null 2>&1; then
        A="${HEADPHONES_AUDIO:-$(cat "$HOME/.mi_live_headphones_audio" 2>/dev/null)}"; A="${A:-46:64:02:D6:EA:24}"
        if ( timeout 5 bluetoothctl info "$A" ) 2>/dev/null | grep -q "Connected: yes"; then
            echo "[audio] $(date +%H:%M:%S) audio link OFF before the EEG search" >> "$BRIDGE_LOG"
            ( timeout 10 bluetoothctl disconnect "$A" ) >/dev/null 2>&1; sleep 2
        fi
    fi
    PARENT=$$
    (   # keep the driver running while THIS MI Live runs; restart it if it stops or gets stuck
        trap 'pkill -f "capsule_bridge --port 5006" 2>/dev/null; exit 0' TERM INT HUP
        n=0
        while kill -0 "$PARENT" 2>/dev/null; do
            "$BRIDGE_DIR/run_bridge.sh" --port 5006 ${CAPSULE_TYPE:+--type "$CAPSULE_TYPE"} &
            CP=$!
            while kill -0 "$CP" 2>/dev/null; do
                if ! kill -0 "$PARENT" 2>/dev/null; then       # MI Live closed: stop the driver too
                    pkill -f "capsule_bridge --port 5006" 2>/dev/null; exit 0
                fi
                sleep 1
            done
            wait "$CP"; rc=$?; n=$((n + 1))
            kill -0 "$PARENT" 2>/dev/null || exit 0
            echo "[bridge] $(date +%H:%M:%S) driver stopped (exit $rc) - starting it again (restart $n)"
            sleep 1
        done
    ) >> "$BRIDGE_LOG" 2>&1 &
    BPID=$!
    echo "$BPID" > "$PIDFILE"
    bash "$MI_ROOT/keep_awake.sh" $$ "$BRIDGE_LOG" >> "$BRIDGE_LOG" 2>&1 &   # audio after EEG -> headphones stay on
    KPID=$!
    bash "$MI_ROOT/eeg_watchdog.sh" $$ "$BRIDGE_LOG" >> "$BRIDGE_LOG" 2>&1 &   # EEG back within 30 s, always
    WPID=$!
    trap 'kill $BPID $KPID $WPID 2>/dev/null; pkill -f "capsule_bridge --port 5006" 2>/dev/null; rm -f "$PIDFILE"' EXIT HUP INT TERM
    mi_run live.py --source net --port 5006 --no-train --subject "$SUBJECT" ${MODEL:+--model "$MODEL"} \
        --net-hint "Connecting to the headphones with the Neiry driver (switch them on; 10-30 s). Progress: $BRIDGE_LOG" "$@"
    exit $?
fi
mi_message error "No headphones driver for this computer yet.
Run '8 - Install headphones driver (box64)' once (needs internet), then start MI Live again.
Until then: '6 - MI Live via laptop (relay)'."
exit 1
