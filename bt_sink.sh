# Helpers for the headphones' AUDIO output. Sourced by keep_awake.sh and fix_headphones_bt.sh.   (25 Nov 2026)
#
# Found 25 Nov 2026 (mi_live_bt_report.txt): the audio side connects ("Connected: yes"), but the sound system
# makes NO audio output (sink) for it - the headphones' sound profile stays "off". Then the 17 kHz keep-alive
# tone has nowhere to play and the headphones switch themselves off after ~2.5 min.
#
#   hp_sink <mac>       prints the headphones' audio output, if there is one
#   hp_fix_sink <mac>   makes one: sound system watches Bluetooth + headphones switched to music mode (A2DP)
#   hp_report <mac>     what the sound system sees (written into the report)
# Only A2DP (music) profiles are used: the "headset" (call) profile is 8-16 kHz, a 17 kHz tone cannot pass it.

_hp_m() { echo "$1" | tr ':' '_'; }

hp_sink() {
    local m s
    m="$(_hp_m "$1")"
    s="$(pactl list short sinks 2>/dev/null | awk '{print $2}' | grep -i '^bluez' | grep -i "$m" | head -n1)"
    [ -n "$s" ] || s="$(pactl list short sinks 2>/dev/null | awk '{print $2}' | grep -i '^bluez' | head -n1)"
    [ -n "$s" ] && echo "$s"
}

hp_card() { pactl list short cards 2>/dev/null | awk '{print $2}' | grep -i '^bluez' | grep -i "$(_hp_m "$1")" | head -n1; }

hp_fix_sink() {
    local s c p
    s="$(hp_sink "$1")"; [ -n "$s" ] && { echo "$s"; return 0; }
    pactl info >/dev/null 2>&1 || return 1                       # no sound server (not logged in to the desktop)
    # PulseAudio must watch Bluetooth (PipeWire does this by itself)
    if pactl info 2>/dev/null | grep -q "^Server Name: pulseaudio" &&
       ! pactl list short modules 2>/dev/null | grep -q "module-bluetooth-discover"; then
        pactl load-module module-bluetooth-discover >/dev/null 2>&1; sleep 3
    fi
    c="$(hp_card "$1")"
    [ -n "$c" ] || { sleep 3; c="$(hp_card "$1")"; }
    [ -n "$c" ] || return 1
    # switch the headphones to music mode (names differ: PulseAudio a2dp_sink, PipeWire a2dp-sink)
    for p in a2dp_sink a2dp-sink a2dp_sink_sbc a2dp-sink-sbc a2dp_sink_aac a2dp-sink-aac; do
        pactl set-card-profile "$c" "$p" >/dev/null 2>&1 || continue
        sleep 1
        s="$(hp_sink "$1")"; [ -n "$s" ] && { echo "$s"; return 0; }
    done
    return 1
}

hp_report() {
    local c
    echo "        sound server: $(pactl info 2>/dev/null | grep '^Server Name' | cut -d: -f2- | sed 's/^ //')"
    if pactl list short modules 2>/dev/null | grep -q bluetooth; then echo "        Bluetooth module loaded in the sound server"
    else echo "        Bluetooth module NOT loaded in the sound server"; fi
    c="$(hp_card "$1")"
    if [ -n "$c" ]; then
        echo "        headphones' sound card: $c"
        pactl list cards 2>/dev/null | awk -v c="$c" '$1 == "Name:" { on = ($2 == c) } on' |
            grep -E "^[[:space:]]*(Active Profile:|[A-Za-z0-9_-]+: .*available)" | sed 's/^[[:space:]]*/          /'
    else
        echo "        no sound card for the headphones: the sound system does not see their audio side"
    fi
}
