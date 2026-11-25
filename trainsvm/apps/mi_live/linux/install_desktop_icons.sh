#!/bin/bash
# Puts the MI Live starters on the desktop and in the applications menu, like the .bat files on Windows.
# Run once (setup_linux.sh runs it too). Moving the MI_Live folder? Run it again.
ROOT="$(cd "$(dirname "$0")" && pwd)"
ICON="$ROOT/trainsvm/apps/mi_live/linux/mi_live_icon.svg"
APPS="$HOME/.local/share/applications"
DESK="$(xdg-user-dir DESKTOP 2>/dev/null)"; [ -n "$DESK" ] && [ "$DESK" != "$HOME" ] || DESK="$HOME/Desktop"
mkdir -p "$APPS" "$DESK"
chmod +x "$ROOT"/*.sh

entry() {   # entry file-id "Name" "Comment" command terminal(true/false)
    local id="$1" name="$2" comment="$3" cmd="$4" term="$5"
    local exec_line
    if [ "$term" = "true" ]; then
        exec_line="\"$ROOT/run_in_terminal.sh\" $cmd"        # keeps the window open at the end
    else
        exec_line="\"$ROOT/$cmd\""
    fi
    cat > "$APPS/$id.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=$name
Comment=$comment
Exec=$exec_line
Path=$ROOT
Icon=$ICON
Terminal=$term
Categories=Science;
StartupNotify=true
EOF
    chmod +x "$APPS/$id.desktop"
    cp "$APPS/$id.desktop" "$DESK/$id.desktop"
    chmod +x "$DESK/$id.desktop"
    gio set "$DESK/$id.desktop" metadata::trusted true 2>/dev/null || true
}

entry mi-live-1-setup  "1 - SETUP MI Live (first time only)" "Installs what MI Live needs (once, needs internet)" setup_linux.sh  true
entry mi-live-2-start  "2 - START MI Live (headset)"         "MI Live with the headphones on this computer"      run_headset.sh  false
entry mi-live-3-sim    "3 - MI Live simulator (no headset)"  "Practice with the Left / Right arrow keys"          run_simulator.sh false
entry mi-live-4-demo   "4 - MI Live demo (real 2b EEG)"      "A real BCI IV 2b session replayed (needs the 2b files)" run_demo_2b.sh false
entry mi-live-5-check  "5 - CHECK setup"                     "Checks Python, packages, models, headset driver, Bluetooth" check_setup.sh true
entry mi-live-6-relay  "6 - MI Live via laptop (relay)"      "EEG forwarded from the Windows laptop (tools\\eeg_bridge.py)" run_relay.sh false
entry mi-live-8-box64   "8 - Install headphones driver (box64)" "Jetson: lets the headphones connect without the laptop (once, needs internet)" install_box64.sh true
entry mi-live-7-screen "7 - LEFT-RIGHT screen (via laptop)"  "Only the big LEFT / RIGHT screen, EEG from the laptop" run_mind_display.sh false
entry mi-live-9-pair   "9 - Pair headphones audio (once)"  "Pairs the headphones as audio so they do not switch off by themselves" pair_headphones_audio.sh true
# bot icons (file ids kept from the 12 Nov version, so re-installing replaces those icons instead of adding more)
entry mi-live-b1-setup "B0 - Bot setup (once)"           "Lets MI Live use the Arduino on USB (then reboot)" setup_bot.sh true
entry mi-live-b2-wheels "B1 - Bot wheel test"            "Spin, forward, curves, back through the Arduino (lift the wheels first)" bot_wheel_test.sh true
entry mi-live-b3-sim   "B2 - Bot with arrow keys (simulator)" "Arrow keys steer, the phone drives (no headset)" run_simulator_bot.sh false
entry mi-live-b4-demo  "B3 - Bot steered by real 2b EEG"  "A recorded BCI IV 2b session steers, the phone drives" run_demo_2b_bot.sh false
entry mi-live-b5-start "B4 - START MI Live + BOT (headset)" "Your EEG steers LEFT / RIGHT, the phone drives FORWARD / BACK" run_headset_bot.sh false

update-desktop-database "$APPS" >/dev/null 2>&1 || true
echo "MI Live icons are on the desktop ($DESK) and in the applications menu (search: MI Live)."
echo "If the desktop icons show a lock or ask first: right-click each one -> 'Allow Launching'."
