#!/bin/bash
# Collects what Claude needs to find why the EEG drops and why the headphones' audio has no sound card. (25 Nov 2026)
# Close MI Live first, headphones ON.   Run:  bash ~/Desktop/MI_Live/bt_diag.sh      (asks for your password once)
# Writes ~/bt_diag.txt only - changes nothing except connecting + disconnecting the headphones' audio once.
OUT="$HOME/bt_diag.txt"
A="$(cat "$HOME/.mi_live_headphones_audio" 2>/dev/null)"; A="${A:-46:64:02:D6:EA:24}"
sec() { echo; echo "===== $*"; }
{
echo "bt_diag $(date)"
sec "kernel messages: Bluetooth / USB (last 80)"
sudo dmesg -T 2>/dev/null | grep -iE "bluetooth|hci|btusb|btrtl|rtl8761|usb 1-|usb 2-|disconnect|reset" | tail -n 80
sec "bluetoothd log, last 40 min"
sudo journalctl -b -u bluetooth --since "-40 min" --no-pager 2>/dev/null | tail -n 120
sec "bluetoothd command line + Jetson override (audio plugins must NOT be disabled)"
ps -o args= -C bluetoothd
cat /lib/systemd/system/bluetooth.service.d/*.conf 2>/dev/null
cat /etc/systemd/system/bluetooth.service.d/*.conf 2>/dev/null
sec "BlueZ main.conf (non-comment lines)"
grep -vE '^\s*(#|$)' /etc/bluetooth/main.conf 2>/dev/null
sec "adapter"
timeout 5 bluetoothctl show
sec "USB power saving (btusb)"
cat /sys/module/usbcore/parameters/autosuspend
for d in /sys/bus/usb/devices/*; do
    grep -qs btusb "$d"/*/uevent 2>/dev/null && echo "$d $(cat "$d/product" 2>/dev/null) power=$(cat "$d/power/control" 2>/dev/null)"
done
sec "sound server"
pactl info 2>/dev/null | grep -E "Server Name|Server Version|Default Sink"
ps -o pid,args= -C pulseaudio,pipewire,pipewire-pulse,wireplumber 2>/dev/null
pactl list short modules 2>/dev/null | grep -iE "blue|bluez"
sec "audio side BEFORE connecting"
timeout 5 bluetoothctl info "$A"
sec "connecting the audio side ($A) for the test"
timeout 15 bluetoothctl connect "$A"
sleep 6
timeout 5 bluetoothctl info "$A" | grep -E "Connected|UUID"
sec "sound cards + outputs while connected"
pactl list short cards 2>/dev/null
pactl list short sinks 2>/dev/null
pactl list cards 2>/dev/null | grep -A40 -i "bluez" | grep -E "Name:|Active Profile|available"
sec "bluetoothd log during the connect"
sudo journalctl -u bluetooth --since "-1 min" --no-pager 2>/dev/null | tail -n 30
timeout 10 bluetoothctl disconnect "$A" >/dev/null
echo; echo "done - audio side disconnected again"
} > "$OUT" 2>&1
echo "Saved $OUT - tell Claude it is ready."
