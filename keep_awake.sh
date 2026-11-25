#!/bin/bash
# Audio link manager for the EEG headphones, started by run_headset.sh:  keep_awake.sh <starter pid> <bridge log>
#
# Found 5 Nov 2026: while the headphones are connected to the Jetson as AUDIO, the EEG search finds nothing
# (they stop announcing the EEG part), and the EEG driver's search knocks the audio off. So:
#   1. audio OFF while the EEG driver is searching / reconnecting
#   2. EEG streaming for 10 s  -> audio ON, so the headphones do not switch themselves off (~2.5 min)
#   3. while the audio is ON: a quiet 17 kHz tone every 20 s (0.4 s, soft edges) into the headphones only,
#      so they think music is playing (25 Nov 2026)
#   4. EEG drops within 30 s of turning audio on -> audio OFF, wait 60 s of steady EEG, then try again
#      (25 Nov: no longer "off for the whole session" - without audio the headphones switch off by themselves)
# Only ONE audio manager: the old bt_audio_keeper.sh (connected the audio every 10 s, even during the EEG search,
# which made the EEG drop right after connecting) is stopped here.
# MI_AUDIO=0 ./run_headset.sh  never touches the audio link.   KEEPALIVE_HZ=15000 / KEEPALIVE_S=20 change the tone.
PARENT="$1"; LOG="$2"
ADDR="${HEADPHONES_AUDIO:-$(cat "$HOME/.mi_live_headphones_audio" 2>/dev/null)}"
ADDR="${ADDR:-46:64:02:D6:EA:24}"
HZ="${KEEPALIVE_HZ:-17000}"; EVERY="${KEEPALIVE_S:-20}"
[ "${MI_AUDIO:-1}" = 1 ] || exit 0
command -v bluetoothctl >/dev/null 2>&1 || exit 0
[ -n "$LOG" ] || exit 0
pkill -f bt_audio_keeper.sh 2>/dev/null

say() { echo "[audio] $(date +%H:%M:%S) $*"; }
bt() { ( timeout 15 bluetoothctl "$@" ) 2>/dev/null; }
audio_on() { bt info "$ADDR" | grep -q "Connected: yes"; }
known() { bt info "$ADDR" | grep -q "Paired: yes"; }
count() { local n; n=$(grep -c -E "$1" "$LOG" 2>/dev/null); echo "${n:-0}"; }

WAV="$(mktemp --suffix=_keepalive.wav)"
python3 - "$WAV" "$HZ" <<'PY'
import math, struct, sys, wave
fs, f = 44100, float(sys.argv[2]); n = int(fs * 0.4); r = int(fs * 0.05)
with wave.open(sys.argv[1], "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(fs)
    w.writeframes(b"".join(struct.pack("<h", int(0.08 * 32767 * math.sin(2 * math.pi * f * i / fs)
                                                  * (0.5 - 0.5 * math.cos(math.pi * min(1, i / r, (n - i) / r)))))
                           for i in range(n)))
PY
trap 'rm -f "$WAV"' EXIT
# 25 Nov 2026: the audio side connected but had no audio output (sound profile "off"), so the tone never
# played. hp_fix_sink (bt_sink.sh) switches the headphones to music mode (A2DP) first.
. "$(dirname "$0")/bt_sink.sh" 2>/dev/null || hp_fix_sink() { pactl list short sinks 2>/dev/null | awk '{print $2}' | grep -i '^bluez' | head -n1; }
tone() {   # play into the headphones' own audio output only
    local sink
    sink="$(hp_fix_sink "$ADDR")"
    [ -n "$sink" ] || return 1
    timeout 5 paplay --device="$sink" "$WAV" 2>/dev/null
}

t_audio=0; streams_seen=0; drops_at_audio=0; t_stream=0; t_block=0; t_tone=0; tone_ok=""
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

    # audio was turned on and the EEG dropped soon after: audio off, try again after 60 s of steady EEG
    if [ "$t_audio" -gt 0 ] && [ "$drops" -gt "$drops_at_audio" ] && [ $((now - t_audio)) -le 30 ]; then
        t_audio=0; t_block=$((now + 60))
        say "the EEG dropped right after the audio link came on - audio OFF, next try after 60 s of steady EEG"
        audio_on && bt disconnect "$ADDR" >/dev/null
    fi
    [ "$t_audio" -gt 0 ] && [ $((now - t_audio)) -gt 30 ] && t_audio=0

    # EEG streaming steadily for 10 s: bring the audio link up so the headphones stay on
    if [ "$t_stream" -gt 0 ] && [ $((now - t_stream)) -ge 10 ] && [ "$now" -ge "$t_block" ] && ! audio_on; then
        if known; then
            say "EEG is streaming - connecting the audio link ($ADDR) so the headphones stay on"
            bt connect "$ADDR" >/dev/null
            drops_at_audio=$(count '^\[bridge\] .*(DISCONNECTED|reconnecting|driver stopped|no EEG)'); t_audio=$(date +%s)
            if audio_on; then say "audio link connected"; t_tone=0; else say "audio link did not connect - trying again in 30 s"; t_block=$((now + 30)); fi
        elif [ "$t_block" -lt 2000000000 ]; then
            say "headphones audio $ADDR is not paired - pair once: bash ~/Desktop/MI_Live/fix_headphones_bt.sh (EEG works without it)"
            t_block=2000000000
        fi
    fi

    # keep-alive tone every $EVERY s while the audio is connected and the EEG is streaming
    if [ "$t_stream" -gt 0 ] && [ $((now - t_tone)) -ge "$EVERY" ] && audio_on; then
        t_tone=$now
        if tone; then [ "$tone_ok" = yes ] || say "keep-alive tone ${HZ} Hz every ${EVERY} s: playing"; tone_ok=yes
        else [ "$tone_ok" = no ] || say "keep-alive tone could NOT play: no audio output for the headphones even after switching them to music mode (A2DP) - run bash ~/Desktop/MI_Live/fix_headphones_bt.sh and send ~/mi_live_bt_report.txt"; tone_ok=no; fi
    fi
    sleep 2
done
