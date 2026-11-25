#!/bin/bash
# Only the big LEFT / RIGHT screen with Sushanth's model:  ./run_mind_display.sh --source headset   (or net / demo)
. "$(dirname "$0")/_common.sh"
mi_run mind_display.py "$@"
