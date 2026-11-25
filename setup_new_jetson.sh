#!/bin/bash
# =====================================================================================================
#  MI Live - set up a NEW Jetson from zero, in one go.            Run:  bash setup_new_jetson.sh
# =====================================================================================================
# For: Jetson Orin Nano dev kit, JetPack 6.x (Ubuntu 22.04) flashed fresh on the SD card, desktop logged in,
#      internet on (Wi-Fi or cable). Put this folder at ~/Desktop/MI_Live first (see README.md).
# Takes ~30-45 min (box64 is compiled on the Jetson). Asks for your password (sudo) and, at the end, the
# Wi-Fi password - you type them; nothing is stored in this repo.
#
# Steps (each one is an existing script, so you can also run them one by one):
#   1. setup_linux.sh          system + Python packages, bluetooth/dialout groups, desktop icons, check
#   2. Bluetooth for the EEG headphones: audio plugins on (JetPack disables them), PulseAudio Bluetooth,
#      USB dongle instead of the built-in radio (optional)
#   3. install_box64.sh        box64, so the ARM Jetson can run Neiry's x86-64 headphones driver
#   4. setup_bot.sh            Arduino over USB (dialout group, removes brltty)
#   5. arduino_flash/          upload the 4-motor L293D firmware (optional, Arduino plugged in)
#   6. setup_autostart.sh      power-on -> Wi-Fi -> Bluetooth -> MI Live + bot, automatic login
#   7. reboot
# Skip steps:  SKIP="3 5" bash setup_new_jetson.sh
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT" || exit 1
SKIP=" ${SKIP:-} "
LOG="$HOME/mi_live_setup.log"
exec > >(tee -a "$LOG") 2>&1
step() { echo; echo "=================================================================="; echo "== $*"; echo "=================================================================="; }
skip() { case "$SKIP" in *" $1 "*) echo "(skipped: SKIP contains $1)"; return 0 ;; esac; return 1; }
ask()  { local a; read -r -p "$1 [y/N] " a; case "$a" in y|Y|yes|YES) return 0 ;; esac; return 1; }

echo "MI Live new-Jetson setup - $(date)   folder: $ROOT   log: $LOG"
[ "$(id -un)" != root ] || { echo "Run as your normal user (not sudo):  bash setup_new_jetson.sh"; exit 1; }
[ -f trainsvm/apps/mi_live/live.py ] || { echo "This is not the MI_Live folder (trainsvm/apps/mi_live/live.py missing)."; exit 1; }
case "$ROOT" in "$HOME/Desktop/MI_Live") ;; *) echo "NOTE: the usual place is ~/Desktop/MI_Live (CLAUDE.md, icons). Here: $ROOT" ;; esac

# git / ZIP downloads can lose the 'executable' mark: put it back
chmod +x ./*.sh arduino_flash/*.sh trainsvm/apps/mi_live/linux/*.sh trainsvm/apps/mi_live/capsule_bridge/*.sh \
         trainsvm/apps/mi_live/capsule_bridge/capsule_bridge 2>/dev/null
mkdir -p trainsvm/apps/mi_live/capsule_bridge/x86libs/gio-modules trainsvm/apps/mi_live/capsule_bridge/logs \
         trainsvm/apps/mi_live/_out logs

step "1/7  Packages, Python, groups, desktop icons (setup_linux.sh)"
skip 1 || bash setup_linux.sh

step "2/7  Bluetooth for the EEG headphones"
if ! skip 2; then
    # JetPack starts bluetoothd with '--noplugin=audio,a2dp,avrcp': then the headphones' AUDIO side gets no
    # sound card and the 17 kHz keep-alive tone cannot play (the headphones switch off after ~2.5 min).
    NV=/lib/systemd/system/bluetooth.service.d/nv-bluetooth-service.conf
    if [ -f "$NV" ] && grep -q -- "--noplugin" "$NV"; then
        sudo cp -n "$NV" "$NV.mi-live.bak"
        sudo sed -i 's/ --noplugin=[^ ]*//' "$NV" && echo "OK      Bluetooth audio plugins switched on ($NV)"
        sudo systemctl daemon-reload
    else
        echo "OK      Bluetooth audio plugins already on"
    fi
    sudo apt-get install -y pulseaudio-module-bluetooth iw rfkill && echo "OK      PulseAudio Bluetooth module installed"
    # USB Bluetooth dongle (ASUS USB-BT500) instead of the built-in radio (IMC Networks 13d3:3549 on the Orin Nano kit)
    if lsusb | grep -qiE "0b05:190e|USB-BT500"; then
        echo "        found the ASUS USB-BT500 dongle"
        if ask "Switch OFF the Jetson's built-in Bluetooth so only the dongle is used (recommended with the dongle)?"; then
            echo 'ACTION=="add", SUBSYSTEM=="usb", ATTR{idVendor}=="13d3", ATTR{idProduct}=="3549", ATTR{authorized}="0"' \
                | sudo tee /etc/udev/rules.d/81-disable-builtin-bt.rules >/dev/null
            for d in /sys/bus/usb/devices/*; do
                [ "$(cat "$d/idVendor" 2>/dev/null):$(cat "$d/idProduct" 2>/dev/null)" = "13d3:3549" ] && echo 0 | sudo tee "$d/authorized" >/dev/null
            done
            echo "OK      built-in Bluetooth off (udev rule 81-disable-builtin-bt.rules)"
        fi
        [ -f /lib/firmware/rtl_bt/rtl8761bu_fw.bin ] || echo "WARNING the dongle's firmware rtl_bt/rtl8761bu_fw.bin is missing: sudo apt install linux-firmware"
    else
        echo "NOTE    no ASUS USB-BT500 dongle plugged in - the built-in Bluetooth stays on (plug the dongle in and run step 2 again to switch)"
    fi
    sudo rfkill unblock bluetooth 2>/dev/null
    sudo systemctl restart bluetooth; sleep 2
    timeout 5 bluetoothctl show 2>/dev/null | grep -E "Controller|Powered" | sed 's/^/        /'
fi

step "3/7  box64 + Neiry headphones driver (install_box64.sh, ~10-25 min)"
skip 3 || bash install_box64.sh

step "4/7  Arduino over USB (setup_bot.sh)"
skip 4 || bash setup_bot.sh

step "5/7  Arduino firmware (4 motors, L293D shield)"
if ! skip 5; then
    if ls /dev/ttyACM* /dev/ttyUSB* >/dev/null 2>&1 && ask "Arduino plugged in - upload the bot firmware now?"; then
        bash arduino_flash/flash_arduino.sh
    else
        echo "later:  bash $ROOT/arduino_flash/flash_arduino.sh   (Arduino Uno on USB, MI Live closed)"
    fi
fi

step "6/7  Start everything at power-on (setup_autostart.sh)"
if ! skip 6; then
    echo "Wi-Fi name used: ${WIFI_SSID:-Rakshith}   (another one:  WIFI_SSID=\"Name\" bash setup_autostart.sh)"
    bash setup_autostart.sh
fi

step "7/7  Done"
echo "Log: $LOG"
echo "After the reboot: switch the headphones ON. MI Live + bot start by themselves (~1 min after power-on)."
echo "Pair the headphones' audio side once (MI Live closed):  bash $ROOT/fix_headphones_bt.sh"
echo "Tests:  bash $ROOT/test.sh"
if ask "Reboot now?"; then sudo reboot; fi
