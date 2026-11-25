#!/bin/bash
# MI Live without a headset: hold the Left / Right arrow keys to "imagine".
. "$(dirname "$0")/_common.sh"
mi_run live.py --source sim --no-train "$@"
