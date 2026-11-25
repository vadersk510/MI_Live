# Shared by the run_*.sh starters (like _launch.bat on Windows): checks Python packages, runs the program, and
# shows a message box if it stops with an error (so nothing disappears silently when started from an icon).
MI_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MI_APP="$MI_ROOT/trainsvm/apps/mi_live"
MI_LOG="$HOME/.mi_live_last_run.log"

mi_message() {          # mi_message error|info "text"
    if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v zenity >/dev/null 2>&1; then
        zenity --"$1" --title="MI Live" --width=720 --no-markup --text="$2" 2>/dev/null
    elif [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v python3 >/dev/null 2>&1; then
        python3 - "$1" "$2" <<'PY' 2>/dev/null
import sys, tkinter as tk
from tkinter import messagebox
r = tk.Tk(); r.withdraw()
(messagebox.showerror if sys.argv[1] == "error" else messagebox.showinfo)("MI Live", sys.argv[2])
PY
    fi
    echo "$2"
}

mi_run() {              # mi_run script.py [args...]   (runs inside apps/mi_live)
    cd "$MI_APP" || { mi_message error "MI Live folder not found: $MI_APP"; return 1; }
    if ! command -v python3 >/dev/null 2>&1; then
        mi_message error "Python 3 is not installed. Run '1 - SETUP MI Live (first time only)' first."; return 1
    fi
    if ! python3 -c "import numpy, scipy, sklearn, tkinter" >/dev/null 2>&1; then
        mi_message error "Python was found but some packages are missing.
Run '1 - SETUP MI Live (first time only)' once (needs internet), then start MI Live again."; return 1
    fi
    python3 "$@" 2> >(tee "$MI_LOG" >&2)
    local rc=$?
    if [ $rc -ne 0 ]; then
        sleep 0.3
        mi_message error "MI Live stopped with an error:

$(tail -n 15 "$MI_LOG")

The full message is in $MI_LOG
If it is not clear, run '5 - CHECK setup' and send the result to Claude."
    fi
    return $rc
}
