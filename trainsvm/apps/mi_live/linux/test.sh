#!/bin/bash
cd "$(dirname "$0")/trainsvm/apps/mi_live" && python3 -m pytest -q -p no:cacheprovider tests "$@"
