#!/bin/bash
# ONCE: lets MI Live switch the Jetson's header pins for the bot (no microcontroller). Then reboot.
echo "== Bot setup: Jetson.GPIO library + permission to use the pins (asks for your password) =="
if python3 -c "import Jetson.GPIO" 2>/dev/null; then
    echo "OK    Jetson.GPIO is installed"
else
    echo "...   installing Jetson.GPIO (needs internet)"
    sudo pip3 install Jetson.GPIO || { echo "PROBLEM: could not install Jetson.GPIO"; exit 1; }
fi
sudo groupadd -f -r gpio && sudo usermod -aG gpio "$USER" && echo "OK    $USER is in the gpio group"
RULES=$(python3 -c "import Jetson.GPIO, os; print(os.path.join(os.path.dirname(Jetson.GPIO.__file__), '99-gpio.rules'))" 2>/dev/null)
if [ -f "$RULES" ]; then
    sudo cp "$RULES" /etc/udev/rules.d/ && sudo udevadm control --reload-rules && sudo udevadm trigger
    echo "OK    pin permission rules installed"
else
    echo "NOTE  99-gpio.rules not found next to Jetson.GPIO (JetPack usually has them already)"
fi
echo "== Done. REBOOT the Jetson now (sudo reboot), then run 'B2 - Bot wheel test'. =="
