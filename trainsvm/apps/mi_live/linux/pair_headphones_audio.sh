#!/bin/bash
# ONE TIME: pair the EEG headphones with the Jetson as an AUDIO device.
# Why: the headphones switch themselves OFF after ~2.5 min when no audio device is connected.
# After this, "2 - START MI Live (headset)" keeps the audio link connected so they stay on.
#   bash pair_headphones_audio.sh                 (uses 46:64:02:D6:EA:24, the headphones' audio address)
#   bash pair_headphones_audio.sh AA:BB:CC:DD:EE:FF
ADDR="${1:-46:64:02:D6:EA:24}"
echo "== Put the headphones ON, switched on, in pairing mode if needed (light blinking). Laptop/phone Bluetooth OFF. =="
bluetoothctl power on >/dev/null
bluetoothctl agent NoInputNoOutput >/dev/null 2>&1; bluetoothctl default-agent >/dev/null 2>&1
echo "searching 20 s ..."
bluetoothctl --timeout 20 scan on >/dev/null 2>&1
if ! bluetoothctl info "$ADDR" >/dev/null 2>&1; then
    echo "NOT FOUND: $ADDR. Audio devices seen:"; bluetoothctl devices
    echo "Switch the headphones off and on (or hold the button for pairing mode) and run this again."; exit 1
fi
bluetoothctl pair "$ADDR" 2>&1 | tail -1
bluetoothctl trust "$ADDR" 2>&1 | tail -1
bluetoothctl connect "$ADDR" 2>&1 | tail -1
echo "$ADDR" > "$HOME/.mi_live_headphones_audio"
if bluetoothctl info "$ADDR" | grep -q "Connected: yes"; then
    echo "== OK: headphones connected as audio ($ADDR). They will stay on while MI Live runs. =="
else
    echo "== Paired, but not connected right now. MI Live will keep trying to connect them. =="
fi
