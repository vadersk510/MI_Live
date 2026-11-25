#!/bin/bash
# Wheel test through the Arduino: spin left / right, forward, curves, back. LIFT THE WHEELS OFF THE TABLE FIRST.
# No Arduino (motor driver on the Jetson pins)?  BOT=gpio bash bot_wheel_test.sh
. "$(dirname "$0")/_common.sh"
pkill -f "linux/bot_bridge.py" 2>/dev/null; pkill -f "linux/gpio_bot.py" 2>/dev/null; sleep 0.5
if [ "${BOT:-arduino}" = gpio ]; then
    python3 "$MI_APP/linux/gpio_bot.py" --test ${BOT_ARGS:-}
else
    python3 "$MI_APP/linux/bot_bridge.py" --test ${BOT_ARGS:-}
fi
