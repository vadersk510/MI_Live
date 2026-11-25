#!/bin/bash
# A real BCI IV 2b session replayed as if live (needs the 2b .mat files, see README_LINUX.txt).
. "$(dirname "$0")/_common.sh"
mi_run live.py --source replay2b "$@"
