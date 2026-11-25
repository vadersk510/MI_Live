#!/bin/bash
# Jetson (ARM64) only: installs box64 so the Jetson can run Neiry's x86-64 Linux driver for the headphones
# (apps/mi_live/capsule_bridge). Run once, needs internet, takes ~10-25 min (box64 is compiled here).
cd "$(dirname "$0")" || exit 1
BR="trainsvm/apps/mi_live/capsule_bridge"
chmod +x "$BR/capsule_bridge" 2>/dev/null
if [ "$(uname -m)" != "aarch64" ]; then
    echo "This computer is $(uname -m): box64 is not needed (the driver runs directly)."; exit 0
fi
if command -v box64 >/dev/null 2>&1; then
    echo "== box64 already installed"
else
    echo "== 1/3 build tools"
    sudo apt-get update
    sudo apt-get install -y git cmake build-essential python3
    MODEL="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null)"
    case "$MODEL" in
        *Orin*)          OPT="-D TEGRA_T234=1" ;;
        *Xavier*)        OPT="-D TEGRA_T194=1" ;;
        *Nano*|*TX1*)    OPT="-D TEGRAX1=1" ;;
        *)               OPT="-D ARM_DYNAREC=ON" ;;
    esac
    echo "== 2/3 building box64 for: ${MODEL:-ARM64} ($OPT)"
    SRC="$HOME/.cache/box64-src"
    if [ -d "$SRC/.git" ]; then git -C "$SRC" pull --ff-only; else git clone --depth 1 https://github.com/ptitSeb/box64 "$SRC"; fi
    mkdir -p "$SRC/build" && cd "$SRC/build" || exit 1
    cmake .. $OPT -D CMAKE_BUILD_TYPE=RelWithDebInfo && make -j"$(nproc)" && sudo make install || { echo "box64 build FAILED - send the lines above to Claude"; exit 1; }
    sudo systemctl restart systemd-binfmt 2>/dev/null || true
    cd - >/dev/null || exit 1
fi
echo "== 3/3 ARM64 libraries the Neiry driver uses through box64"
for p in libgtk2.0-0 libglib2.0-0 libudev1 libfontconfig1 libfreetype6 libharfbuzz0b libpango-1.0-0 \
         libpangocairo-1.0-0 libpangoft2-1.0-0 libcairo2 libgdk-pixbuf-2.0-0 libgdk-pixbuf2.0-0 libatk1.0-0; do
    sudo apt-get install -y "$p" >/dev/null 2>&1 && echo "  ok  $p" || echo "  --  $p (not available, usually fine)"
done
echo
echo "== test: box64 + Neiry driver with Neiry's SIMULATED device (12 s, no headphones needed)"
chmod +x "$BR/run_bridge.sh" 2>/dev/null
"$BR/run_bridge.sh" --type sinwave --search 5 --seconds 12 --port 5997 2>&1 | grep -E "\[bridge\]|rror" | head -20
echo
echo "== test 2: the Bluetooth search through Linux Bluetooth (BlueZ), 30 s - headphones may be OFF for this test"
"$BR/run_bridge.sh" --type headphones --search 10 --seconds 30 --port 5997 2>&1 | grep -E "\[bridge\]|BLE|bluez|rror" | head -12
echo "Test 2 is OK if it says 'search finished: ...' (0 devices is fine with the headphones off)."
echo "If it says 'PROBLEM: the Bluetooth search did not finish', send these lines to Claude."
echo
echo "If you see 'CONNECTED: 6 EEG channels at 250.0 Hz' and 'streaming started' above: box64 works."
echo "Then: headphones ON, double-click '2 - START MI Live (headset)'."
