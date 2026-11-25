#!/bin/bash
# Audio link manager for the EEG headphones, started by run_headset.sh:  keep_awake.sh <starter pid> <bridge log>
#
# Found 5 Nov 2026: while the headphones are connected to the Jetson as AUDIO, the EEG search finds nothing
# (they stop announcing the EEG part), and the EEG driver's search knocks the audio off. So:
#   1. audio OFF while the EEG driver is searching / reconnecting
#   2. EEG streaming for 10 s  -> audio ON (once), so the headphones do not switch themselves off (~2.5 min)
#   3. EEG drops within 30 s of turning audio on -> audio disturbs EEG: audio stays OFF for this session
# MI_AUDIO=0 ./run_headset.sh  never touches the audio link.
PARENT="$1"; LOG="$2"
ADDR="${HEADPHONES_AUDIO:-$(cat "$HOME/.mi_live_headphones_audio" 2>/dev/null)}"
ADDR="${ADDR:-46:64:02:D6:EA:24}"
[ "${MI_AUDIO:-1}" = 1 ] || exit 0
command -v bluetoothctl >/dev/null 2>&1 || exit 0
[ -n "$LOG" ] || exit 0

say() { echo "[audio] $(date +%H:%M:%S) $*"; }
bt() { ( timeout 15 bluetoothctl "$@" ) 2>/dev/null; }
audio_on() { bt info "$ADDR" | grep -q "Connected: yes"; }
known() { bt info "$ADDR" | grep -q "Paired: yes"; }
count() { local n; n=$(grep -c -E "$1" "$LOG" 2>/dev/null); echo "${n:-0}"; }

bad=0; tries=0; t_audio=0; streams_seen=0; drops_at_audio=0; t_stream=0
while kill -0 "$PARENT" 2>/dev/null; do
    now=$(date +%s)
    streams=$(count '^\[bridge\] streaming started')
    drops=$(count '^\[bridge\] .*(DISCONNECTED|reconnecting|driver stopped|no EEG)')
    last=$(grep -E '^\[bridge\] .*(searching|streaming started|DISCONNECTED|reconnecting|driver stopped)' "$LOG" 2>/dev/null | tail -n 1)

    if [ "$streams" -gt "$streams_seen" ]; then streams_seen=$streams; t_stream=$now; fi

    case "$last" in
        *searching*|*DISCONNECTED*|*reconnecting*|*"driver stopped"*)
            t_stream=0
            if audio_on; then say "EEG is searching - audio link OFF so the headphones can be found"; bt disconnect "$ADDR" >/dev/null; fi ;;
    esac

    # audio was turned on and the EEG dropped soon after: they do not get along on this setup
    if [ "$t_audio" -gt 0 ] && [ "$drops" -gt "$drops_at_audio" ] && [ $((now - t_audio)) -le 30 ]; then
        bad=1; t_audio=0
        say "the EEG dropped right after the audio link came on - audio stays OFF for this session (EEG first)"
        audio_on && bt disconnect "$ADDR" >/dev/null
    fi
    [ "$t_audio" -gt 0 ] && [ $((now - t_audio)) -gt 30 ] && t_audio=0

    # EEG streaming steadily for 10 s: bring the audio link up so the headphones stay on
    if [ "$bad" = 0 ] && [ "$t_stream" -gt 0 ] && [ $((now - t_stream)) -ge 10 ] && [ "$tries" -lt 3 ] && ! audio_on; then
        if known; then
            tries=$((tries + 1))
            say "EEG is streaming - connecting the audio link ($ADDR) so the headphones stay on (try $tries)"
            bt connect "$ADDR" >/dev/null
            drops_at_audio=$(count '^\[bridge\] .*(DISCONNECTED|reconnecting|driver stopped|no EEG)'); t_audio=$(date +%s)
            audio_on && say "audio link connected" || say "audio link did not connect"
        else
            [ "$tries" -lt 3 ] && say "headphones audio $ADDR is not paired - pair once: bash ~/Desktop/MI_Live/pair_headphones_audio.sh (EEG works without it)"
            tries=3
        fi
    fi
    sleep 2
done
