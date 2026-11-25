#!/bin/bash
# One-time setup on Linux / NVIDIA Jetson (JetPack 5 or 6). Needs internet and your password (sudo).
cd "$(dirname "$0")"
REQ=trainsvm/apps/mi_live/requirements-linux.txt
echo "== 1/5 system packages: Python, tkinter (window), PortAudio (beeps), BlueZ (Bluetooth), fonts"
sudo apt-get update
sudo apt-get install -y python3-pip python3-tk libportaudio2 bluez fonts-dejavu-core zenity xdg-user-dirs
echo "== 2/5 Python packages (numpy, scipy, scikit-learn, sounddevice, pyserial)"
# --upgrade: Ubuntu's own (old) scipy would otherwise "satisfy" the requirement and crash with the new numpy
python3 -m pip install --user --upgrade -r "$REQ" || python3 -m pip install --user --upgrade --break-system-packages -r "$REQ"
echo "== 3/5 permissions: Bluetooth and serial port (Arduino bot) for user $USER"
sudo usermod -aG bluetooth,dialout "$USER" 2>/dev/null || true
sudo systemctl enable --now bluetooth 2>/dev/null || true
chmod +x ./*.sh
echo "== 4/5 desktop icons (like the .bat files on Windows)"
bash install_desktop_icons.sh
echo "== 5/5 check"
python3 trainsvm/apps/mi_live/check_setup.py
echo
echo "If you were just added to the bluetooth/dialout groups, log out and log in once."
[ "$(uname -m)" = "aarch64" ] && echo "Jetson: for the headphones without the laptop, run once:  bash install_box64.sh  (icon 8)"
