#!/bin/bash
# MI Live with the headphones AND the bot: your EEG steers LEFT / RIGHT (MI Live -> UDP -> linux/bot_bridge.py),
# a phone on the same Wi-Fi drives FORWARD / BACK, the Arduino runs the motors. BOT=gpio: no Arduino. Log: ~/.mi_live_bot.log
. "$(dirname "$0")/_common.sh"
. "$(dirname "$0")/_bot.sh"
start_bot || exit 1
bash "$MI_ROOT/run_headset.sh" --udp 127.0.0.1:5005 "$@"
