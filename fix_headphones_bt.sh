#!/bin/bash
# Fix the EEG headphones' Bluetooth on the Jetson, in one go.   Run:  bash fix_headphones_bt.sh
# (asks for your password once; switch the headphones ON first and keep them close)
#
# The headphones are TWO Bluetooth devices in one:
#   * the AUDIO side  "USAMS-YX05"        -> pair + trust + connect here, so the keep-alive tone can reach it
#                                            (they switch themselves off without music)
#   * the EEG side    "Headphone 83xxxx"  -> must NOT be paired by the system: MI Live's driver connects to
#                                            it itself. A system pairing blocks it (the same fault as on the
#                                            laptop: "AccessDenied / Cannot create BLE device").
# What it does:
#   1. checks the dongle, unblocks + restarts Bluetooth, switches the adapter on
#   2. scans, finds both sides
#   3. removes any system pairing of the EEG side; pairs + trusts + connects the audio side
#   4. saves the audio address for keep_awake.sh (connects the audio AFTER the EEG streams + keep-alive tone),
#      then switches the audio OFF again: while it is on, the EEG search cannot find the headphones
#   5. checks the audio output exists (bluez sink) and plays one test tone
#   6. checks the autostart is on
# Everything is written to ~/mi_live_bt_report.txt - send that file if something is still wrong.
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"
REPORT="$HOME/mi_live_bt_report.txt"
MACFILE="$HOME/.mi_live_headphones_audio"          # the file keep_awake.sh / run_headset.sh read
exec > >(tee "$REPORT") 2>&1
ok()   { echo "OK      $*"; }
warn() { echo "WARNING $*"; }
bad()  { echo "PROBLEM $*"; }
step() { echo; echo "== $*"; }
bt()   { timeout "${T:-8}" bluetoothctl "$@" 2>/dev/null; }
echo "MI Live headphones Bluetooth fix - $(date)"
[ "$(id -un)" != root ] || { echo "Run as your normal user: bash fix_headphones_bt.sh"; exit 1; }
pkill -f bt_audio_keeper.sh 2>/dev/null
if pgrep -f "live.py --source" >/dev/null 2>&1 || pgrep -f "capsule_bridge" >/dev/null 2>&1; then
    echo "Close MI Live first (its driver holds the headphones), then run this again."; exit 1
fi

step "1. Bluetooth dongle and adapter"
lsusb 2>/dev/null | grep -iE "bluetooth|asus|realtek|0b05|0bda|8087|0a12" | sed 's/^/        usb: /'
sudo rfkill unblock bluetooth 2>/dev/null
rfkill list bluetooth 2>/dev/null | grep -iE "blocked: yes" && warn "Bluetooth still blocked (rfkill)"
if ! systemctl is-active --quiet bluetooth; then
    warn "bluetooth service was not running - starting it"; sudo systemctl enable --now bluetooth
fi
CTRLS="$(bt list)"
if [ -z "$CTRLS" ]; then
    warn "no adapter seen - restarting Bluetooth once"
    sudo modprobe btusb 2>/dev/null; sudo systemctl restart bluetooth; sleep 4; CTRLS="$(bt list)"
fi
[ -n "$CTRLS" ] || { bad "NO Bluetooth adapter. Unplug the dongle, wait 5 s, plug it into another USB port, run again."; exit 1; }
echo "$CTRLS" | sed 's/^/        /'
# more than one adapter: use the USB dongle (the built-in one is meant to be off)
USBHCI=""
for h in /sys/class/bluetooth/hci*; do
    [ -e "$h" ] || continue
    readlink -f "$h/device" | grep -q usb && USBHCI="$(cat "$h/address" 2>/dev/null)"
done
if [ "$(echo "$CTRLS" | wc -l)" -gt 1 ] && [ -n "$USBHCI" ]; then
    bt select "$USBHCI" >/dev/null; ok "two adapters - using the USB dongle $USBHCI"
fi
for _ in 1 2 3 4 5; do bt show | grep -q "Powered: yes" && break; bt power on >/dev/null; sleep 1; done
bt show | grep -q "Powered: yes" && ok "adapter on: $(bt show | grep Controller)" || { bad "adapter will not switch on"; exit 1; }
bt agent on >/dev/null; bt default-agent >/dev/null; bt pairable on >/dev/null

step "2. Looking for the headphones (20 s) - they must be ON"
T=25 bt --timeout 20 scan on >/dev/null
DEV="$(bt devices)"
echo "$DEV" | grep -iE "usams|yx05|headphone|lehead|neiry" | sed 's/^/        /'
AUDIO="$(echo "$DEV" | grep -iE "usams|yx05" | head -n1 | awk '{print $2}')"
EEG="$(echo "$DEV" | grep -iE "Headphone|LEHead|Neiry" | grep -viE "usams|yx05" | awk '{print $2}')"
[ -z "$AUDIO" ] && [ -f "$MACFILE" ] && AUDIO="$(cat "$MACFILE")" && warn "audio side not seen now - using the saved $AUDIO"
[ -n "$AUDIO" ] && ok "audio side: $AUDIO" || bad "audio side (USAMS-YX05) not found: headphones off, or still connected to the laptop / phone (switch THEIR Bluetooth off)"
[ -n "$EEG" ] && ok "EEG side: $(echo $EEG)" || warn "EEG side not seen in the scan (normal if MI Live is already connected to it)"

step "3. Pairings"
for m in $EEG; do
    [ "$m" = "$AUDIO" ] && continue
    if bt info "$m" | grep -qE "Paired: yes|Bonded: yes|Connected: yes|Trusted: yes"; then
        bt disconnect "$m" >/dev/null; bt remove "$m" >/dev/null
        ok "removed the system pairing of the EEG side $m (MI Live connects to it itself)"
    else
        ok "EEG side $m is not paired by the system (good)"
    fi
done
if [ -n "$AUDIO" ]; then
    bt info "$AUDIO" | grep -q "Paired: yes" || { T=20 bt pair "$AUDIO" >/dev/null; sleep 2; }
    bt trust "$AUDIO" >/dev/null
    for _ in 1 2 3; do
        bt info "$AUDIO" | grep -q "Connected: yes" && break
        T=15 bt connect "$AUDIO" >/dev/null; sleep 3
    done
    I="$(bt info "$AUDIO")"
    echo "$I" | grep -E "Name|Paired|Trusted|Connected" | sed 's/^/        /'
    echo "$I" | grep -q "Connected: yes" && ok "audio side connected" || bad "audio side did not connect - switch the headphones off and on, run again"
    echo "$AUDIO" > "$MACFILE"; ok "saved $AUDIO in $MACFILE (MI Live connects it after the EEG is streaming)"
fi

step "4. Audio output for the keep-alive tone"
. "$ROOT/bt_sink.sh" 2>/dev/null || { hp_sink() { pactl list short sinks 2>/dev/null | awk '{print $2}' | grep '^bluez_' | head -n1; }; hp_fix_sink() { hp_sink; }; hp_report() { :; }; }
SINK=""
for _ in 1 2 3 4 5; do SINK="$(hp_sink "${AUDIO:-x}")"; [ -n "$SINK" ] && break; sleep 2; done
if [ -z "$SINK" ] && [ -n "$AUDIO" ] && pactl info >/dev/null 2>&1; then
    # 25 Nov 2026: connected, but the sound profile was "off" -> no output -> the tone could not play
    echo "        no audio output yet - switching the headphones to music mode (A2DP)"
    SINK="$(hp_fix_sink "$AUDIO")"
    [ -n "$SINK" ] && ok "headphones switched to music mode (A2DP) - MI Live does this by itself from now on"
fi
[ -n "$AUDIO" ] && pactl info >/dev/null 2>&1 && hp_report "$AUDIO"
if [ -n "$SINK" ]; then
    ok "headphones' audio output: $SINK"
    python3 - "$SINK" <<'PY' && ok "test tone played (you may hear nothing: 17 kHz is very high)"
import math, struct, subprocess, sys, tempfile, wave
fs, f = 44100, 17000.0
n = int(fs * 0.4); r = int(fs * 0.05)
y = [0.08 * math.sin(2 * math.pi * f * i / fs) * min(1, i / r, (n - i) / r) for i in range(n)]
p = tempfile.mktemp(suffix=".wav")
with wave.open(p, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(fs)
    w.writeframes(b"".join(struct.pack("<h", int(v * 32767)) for v in y))
subprocess.run(["paplay", "--device=" + sys.argv[1], p], check=True, timeout=10)
PY
elif ! pactl info >/dev/null 2>&1; then
    bad "no sound server (pactl) - log in to the desktop first, then run again"
else
    bad "no Bluetooth audio output. If 'pulseaudio-module-bluetooth' is missing:  sudo apt install pulseaudio-module-bluetooth  then reboot"
    dpkg -l 2>/dev/null | grep -E "pulseaudio-module-bluetooth|pipewire-audio|libspa-0.2-bluetooth" | awk '{print "        installed: "$2}'
fi

if [ -n "$AUDIO" ]; then bt disconnect "$AUDIO" >/dev/null; ok "audio switched OFF again: MI Live finds the EEG first, then turns the audio on"; fi

step "5. Autostart"
AS="$HOME/.config/autostart/mi-live.desktop"
[ -f "$AS" ] && ok "MI Live starts at power-on (mode: $(cat "$HOME/.mi_live_autostart" 2>/dev/null || echo bot))" \
    || warn "autostart is OFF - run:  bash $ROOT/setup_autostart.sh"
systemctl is-enabled --quiet mi-live-boot.service 2>/dev/null && ok "mi-live-boot service on" || warn "mi-live-boot service off - run: bash $ROOT/setup_autostart.sh"
[ -f "$ROOT/eeg_watchdog.sh" ] && [ -f "$ROOT/keep_awake.sh" ] && ok "EEG watchdog + audio keep-awake present" || warn "eeg_watchdog.sh / keep_awake.sh missing - install the full update"

echo
echo "Done. Report saved: $REPORT"
echo "Next: start MI Live (or reboot to test the power-on start). The info line should show 250 samples/s and 'keep-alive OK'."
