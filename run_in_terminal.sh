#!/bin/bash
# Used by the SETUP and CHECK icons: runs one of the scripts in this folder, then keeps the window open.
cd "$(dirname "$0")" || exit 1
bash "./$1"
echo
read -r -p "Done. Press Enter to close this window. " _
