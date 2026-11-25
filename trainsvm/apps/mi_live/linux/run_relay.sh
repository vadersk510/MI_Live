#!/bin/bash
# MI Live with EEG relayed from the laptop (run tools\eeg_bridge.py there). Use until the ARM64 driver is here.
. "$(dirname "$0")/_common.sh"
SUBJECT="${SUBJECT:-Sushanth}"
BEST="$MI_ROOT/trainsvm/data/mi_bci/Sushanth/decoders_live/live_2026-11-01_082414.json"   # Sushanth's best model
if [ -z "${MODEL:-}" ] && [ "$SUBJECT" = "Sushanth" ] && [ -f "$BEST" ]; then MODEL="$BEST"; fi
mi_run live.py --source net --no-train --subject "$SUBJECT" ${MODEL:+--model "$MODEL"} "$@"
