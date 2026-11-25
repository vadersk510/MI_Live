#!/bin/bash
# ONCE: lets MI Live talk to the Arduino over USB. Then reboot.
echo "== Bot setup (asks for your password) =="
python3 -c "import serial" 2>/dev/null && echo "OK    pyserial installed" || { pip3 install --user pyserial && echo "OK    pyserial installed"; }
sudo usermod -aG dialout "$USER" && echo "OK    $USER may use the USB serial ports (dialout group)"
if dpkg -s brltty >/dev/null 2>&1; then
    echo "...   removing 'brltty' (a braille-display helper that grabs Arduino Nano clones on Ubuntu 22.04)"
    sudo apt-get remove -y brltty >/dev/null && echo "OK    brltty removed"
fi
echo "Arduino ports now: $(ls /dev/ttyACM* /dev/ttyUSB* 2>/dev/null | tr '\n' ' ')"
echo "== Done. REBOOT the Jetson (sudo reboot), then 'B1 - Bot wheel test'. =="
