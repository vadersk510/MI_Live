#!/bin/bash
# Bot test without the headphones: the arrow keys steer, the phone drives.
. "$(dirname "$0")/_common.sh"
. "$(dirname "$0")/_bot.sh"
start_bot || exit 1
mi_run live.py --source sim --no-train --udp 127.0.0.1:5005 "$@"
