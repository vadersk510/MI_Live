#!/bin/bash
# A real BCI IV 2b recording drives the bot (good for a demo; needs the 2b .mat files).
. "$(dirname "$0")/_common.sh"
. "$(dirname "$0")/_bot.sh"
start_bot || exit 1
mi_run live.py --source replay2b --udp 127.0.0.1:5005 "$@"
