#!/bin/bash
# Makes the Jetson's Bluetooth steadier for the EEG headphones. Run once per boot if the signal keeps dropping:
#   bash fix_bluetooth.sh
# What it does (nothing permanent, a reboot undoes it):
#   1. Wi-Fi power saving OFF  (the Jetson's Wi-Fi and Bluetooth share one Realtek chip and one antenna)
#   2. USB auto-sleep OFF      (the Bluetooth part sits on USB inside the Jetson; sleeping can drop the link)
#   3. Bluetooth restarted and switched on
echo "== making Bluetooth steadier (asks for your password) =="
for w in $(ls /sys/class/net 2>/dev/null | grep -E '^wl'); do
    sudo iw dev "$w" set power_save off 2>/dev/null && echo "Wi-Fi $w: power saving off"
done
echo -1 | sudo tee /sys/module/usbcore/parameters/autosuspend >/dev/null && echo "USB auto-sleep: off"
for d in /sys/bus/usb/devices/*; do
    if [ -d "$d/power" ] && ls "$d" 2>/dev/null | grep -q ':' && grep -qs "btusb" "$d"/*/uevent 2>/dev/null; then
        echo on | sudo tee "$d/power/control" >/dev/null && echo "Bluetooth USB $(basename "$d"): always on"
    fi
done
sudo rfkill unblock bluetooth 2>/dev/null
sudo systemctl restart bluetooth && sleep 2
bluetoothctl power on >/dev/null 2>&1
echo "Bluetooth adapters:"; bluetoothctl list
echo "== done. Now switch the headphones OFF and ON, then start MI Live (icon 2). =="
