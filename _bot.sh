# Shared by the "+ BOT" starters. Starts the bot program next to MI Live:
#   default      linux/bot_bridge.py: EEG steering + phone (Wi-Fi) drive -> Arduino over USB (eeg_bot.ino)
#   BOT=gpio     linux/gpio_bot.py:   motor driver straight on the Jetson's pins (no Arduino)
# Extra settings:  BOT_ARGS="--speed 160"      Log: ~/.mi_live_bot.log
BOT_LOG="$HOME/.mi_live_bot.log"
start_bot() {
    pkill -f "linux/bot_bridge.py" 2>/dev/null; pkill -f "linux/gpio_bot.py" 2>/dev/null; sleep 0.5
    if [ "${BOT:-arduino}" = gpio ]; then
        python3 "$MI_APP/linux/gpio_bot.py" --port 5005 ${BOT_ARGS:-} > "$BOT_LOG" 2>&1 &
    else
        python3 "$MI_APP/linux/bot_bridge.py" --udp-port 5005 ${BOT_ARGS:-} > "$BOT_LOG" 2>&1 &
    fi
    BOT_PID=$!
    sleep 1.5
    if ! kill -0 "$BOT_PID" 2>/dev/null; then
        mi_message error "The bot program could not start:

$(tail -n 4 "$BOT_LOG")

First time? Run 'B0 - Bot setup (once)' and reboot."
        return 1
    fi
    trap 'kill $BOT_PID 2>/dev/null' EXIT
    URL=$(grep -o "http://[0-9.]*:[0-9]*" "$BOT_LOG" | head -n 1)
    if [ -n "$URL" ]; then
        MSG="Phone (same Wi-Fi): open $URL  -  COMMAND switches ON / OFF (or Space on the Jetson); while ON, 2 s steady LEFT / RIGHT = one turn. Hold FORWARD / BACK to drive."
        if command -v notify-send >/dev/null 2>&1; then notify-send "EEG Bot" "$MSG" 2>/dev/null
        elif command -v zenity >/dev/null 2>&1; then (zenity --info --title="EEG Bot" --text="$MSG" 2>/dev/null &); fi
        echo "$MSG"
    fi
}
