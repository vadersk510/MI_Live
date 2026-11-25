#!/bin/bash
# ONE TIME (asks for your password): the Jetson starts everything by itself when it is powered on.
#
#   bash setup_autostart.sh            power-on -> Wi-Fi "Rakshith" -> Bluetooth on -> MI Live + bot (Arduino, phone page)
#   bash setup_autostart.sh headset    the same, but MI Live without the bot
#   bash setup_autostart.sh wifi       only (re)save the Wi-Fi (e.g. its password changed)
#   bash setup_autostart.sh status     show what is set
#   bash setup_autostart.sh off        undo: no automatic login / MI Live at power-on (the Wi-Fi stays saved)
#   WIFI_SSID="Other name" bash setup_autostart.sh       a different Wi-Fi
#
# What it sets up:
#   1. Wi-Fi  : "Rakshith" saved for the whole system (not only for your login), connects by itself at power-on,
#               keeps retrying for ever when out of range, power saving off. You type the password here once,
#               it stays on this Jetson (NetworkManager, readable by root only).
#   2. Bluetooth: switched on at every power-on (BlueZ AutoEnable + the mi-live-boot service, which also turns
#               Wi-Fi/USB power saving off, as fix_bluetooth.sh did by hand). The built-in Bluetooth stays off:
#               your ASUS dongle setup (udev rule 81-disable-builtin-bt.rules) is not touched.
#   3. Automatic login for this user, no screen lock, no sleep/blank screen (a robot has no keyboard).
#   4. MI Live starts after the login (~/.config/autostart/mi-live.desktop -> autostart.sh). Its headphones
#      driver searches for the headphones and connects by itself - switch them on any time.
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"
ETC="${MI_ETC:-/etc}"                 # (tests only: another folder instead of /etc)
SUDO="${MI_SUDO-sudo}"
SBIN="${MI_SBIN:-/usr/local/sbin}"
SSID="${WIFI_SSID:-Rakshith}"
ME="$(id -un)"
ACTION="${1:-bot}"
ok()   { echo "OK      $*"; }
warn() { echo "WARNING $*"; }
bad()  { echo "PROBLEM $*"; }
step() { echo; echo "== $*"; }

[ "$ME" != root ] || { echo "Run it as your normal user:  bash setup_autostart.sh   (it asks for the password itself)"; exit 1; }
case "$ACTION" in bot|headset|wifi|status|off) ;; *) sed -n '2,9p' "$0"; exit 1 ;; esac

# set_ini FILE SECTION KEY VALUE: sets KEY=VALUE in [SECTION], keeps everything else (backup FILE.mi-live.bak once)
set_ini() {
    $SUDO python3 - "$@" <<'PY'
import os, re, shutil, sys
path, sec, key, val = sys.argv[1:5]
lines = open(path).read().splitlines() if os.path.exists(path) else []
if os.path.exists(path) and not os.path.exists(path + ".mi-live.bak"):
    shutil.copy2(path, path + ".mi-live.bak")
out, in_sec, done, seen = [], False, False, False
for ln in lines:
    m = re.match(r"\s*\[(.+)\]\s*$", ln)
    if m:
        if in_sec and not done:
            out.append(f"{key}={val}"); done = True
        in_sec = m.group(1).strip() == sec
        seen = seen or in_sec
        out.append(ln); continue
    if in_sec and not done and re.match(rf"\s*#?\s*{re.escape(key)}\s*=", ln):
        out.append(f"{key}={val}"); done = True; continue
    out.append(ln)
if not done:
    if in_sec:
        out.append(f"{key}={val}")
    else:
        if out and out[-1].strip():
            out.append("")
        out += [f"[{sec}]", f"{key}={val}"]
os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
open(path, "w").write("\n".join(out) + "\n")
PY
}
get_ini() {   # get_ini FILE SECTION KEY
    python3 - "$@" <<'PY' 2>/dev/null
import configparser, sys
c = configparser.ConfigParser(strict=False, interpolation=None); c.optionxform = str
c.read(sys.argv[1]); print(c.get(sys.argv[2], sys.argv[3], fallback=""))
PY
}

find_wifi() {   # the saved NetworkManager connection whose SSID is $SSID
    nmcli -t -f NAME,TYPE connection show 2>/dev/null | while IFS= read -r line; do
        t="${line##*:}"; n="${line%:*}"; n="${n//\\:/:}"
        [ "$t" = "802-11-wireless" ] || continue
        [ "$(nmcli -g 802-11-wireless.ssid connection show "$n" 2>/dev/null)" = "$SSID" ] && { echo "$n"; break; }
    done
}

ask_password() {
    local pw pw2
    for _ in 1 2 3; do
        read -r -s -p "Password of the Wi-Fi \"$SSID\" (nothing is shown while you type; Enter alone = no password): " pw; echo
        if [ -z "$pw" ]; then PW=""; return 0; fi
        if [ ${#pw} -lt 8 ] || [ ${#pw} -gt 63 ]; then echo "  a Wi-Fi password has 8-63 characters - try again"; continue; fi
        read -r -s -p "Type it again: " pw2; echo
        [ "$pw" = "$pw2" ] && { PW="$pw"; return 0; }
        echo "  the two did not match - try again"
    done
    return 1
}

do_wifi() {
    step "1. Wi-Fi \"$SSID\": connect by itself at power-on"
    command -v nmcli >/dev/null 2>&1 || { bad "NetworkManager (nmcli) not found - Wi-Fi not set"; return 1; }
    nmcli radio wifi on >/dev/null 2>&1
    local con km psk need_pw=0 sec
    con="$(find_wifi)"
    PW=""
    if [ -z "$con" ]; then
        sec="$(nmcli -t -f SSID,SECURITY dev wifi list --rescan yes 2>/dev/null | grep -F "$SSID:" | head -n 1 | cut -d: -f2)"
        if [ -n "$sec" ]; then ok "\"$SSID\" is in range (security: ${sec:---})"; else warn "\"$SSID\" is not in range right now - saving it anyway"; fi
        ask_password || { bad "no password saved - run again: bash setup_autostart.sh wifi"; return 1; }
        if [ -n "$PW" ]; then
            $SUDO nmcli connection add type wifi con-name "$SSID" ifname "*" ssid "$SSID" \
                wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PW" >/dev/null || { bad "could not save the Wi-Fi"; return 1; }
        else
            $SUDO nmcli connection add type wifi con-name "$SSID" ifname "*" ssid "$SSID" >/dev/null \
                || { bad "could not save the Wi-Fi"; return 1; }
        fi
        con="$SSID"
        ok "saved \"$SSID\""
    else
        ok "\"$SSID\" is already saved (as \"$con\")"
        km="$(nmcli -g 802-11-wireless-security.key-mgmt connection show "$con" 2>/dev/null)"
        psk="$($SUDO nmcli -s -g 802-11-wireless-security.psk connection show "$con" 2>/dev/null)"
        if [ -n "$km" ] && [ "$km" != "none" ] && { [ -z "$psk" ] || [ "${FORCE_WIFI_PASSWORD:-0}" = 1 ]; }; then
            echo "  its password is kept for your login only, so it can't connect before you log in -"
            echo "  type it once more to store it for the whole system:"
            ask_password || { bad "no password saved - run again: bash setup_autostart.sh wifi"; return 1; }
            need_pw=1
        fi
    fi
    km="$(nmcli -g 802-11-wireless-security.key-mgmt connection show "$con" 2>/dev/null)"
    local args=(connection.autoconnect yes connection.autoconnect-priority 100 connection.autoconnect-retries 0
                connection.permissions "" 802-11-wireless.powersave 2)
    if [ -n "$km" ] && [ "$km" != "none" ]; then
        args+=(802-11-wireless-security.psk-flags 0)
        [ "$need_pw" = 1 ] && [ -n "$PW" ] && args+=(802-11-wireless-security.psk "$PW")
    fi
    $SUDO nmcli connection modify "$con" "${args[@]}" || { bad "could not change the Wi-Fi settings"; return 1; }
    PW=""
    ok "connects by itself at power-on, for every user, retries for ever, power saving off"
    if nmcli -t -f GENERAL.CONNECTION dev show 2>/dev/null | grep -q ":$con\$"; then
        ok "connected to \"$SSID\" now"
    elif ( timeout 40 $SUDO nmcli connection up "$con" ) >/dev/null 2>&1; then
        ok "connected to \"$SSID\" now"
    else
        warn "could not connect to \"$SSID\" right now (out of range, or wrong password)."
        echo "        It keeps trying by itself. If the password was wrong: FORCE_WIFI_PASSWORD=1 bash setup_autostart.sh wifi"
    fi
}

do_bluetooth() {
    step "2. Bluetooth on at every power-on (+ Wi-Fi / USB power saving off)"
    if [ -d "$ETC/bluetooth" ]; then
        set_ini "$ETC/bluetooth/main.conf" Policy AutoEnable true && ok "BlueZ: AutoEnable=true ($ETC/bluetooth/main.conf)"
    else
        warn "$ETC/bluetooth not found (BlueZ not installed?)"
    fi
    $SUDO mkdir -p "$SBIN" "$ETC/systemd/system"
    $SUDO tee "$SBIN/mi-live-boot.sh" >/dev/null <<'EOF'
#!/bin/bash
# MI Live boot helper (setup_autostart.sh): Bluetooth on, Wi-Fi / USB power saving off. Runs as root at power-on.
# The Jetson's built-in Bluetooth stays off (udev rule 81-disable-builtin-bt.rules); only the dongle is used.
rfkill unblock bluetooth 2>/dev/null
if command -v iw >/dev/null 2>&1; then
    for w in $(ls /sys/class/net 2>/dev/null | grep -E '^wl'); do iw dev "$w" set power_save off 2>/dev/null; done
fi
echo -1 > /sys/module/usbcore/parameters/autosuspend 2>/dev/null
for d in /sys/bus/usb/devices/*; do
    if [ -d "$d/power" ] && grep -qs "btusb" "$d"/*/uevent 2>/dev/null; then echo on > "$d/power/control" 2>/dev/null; fi
done
for _ in $(seq 15); do
    timeout 5 bluetoothctl show 2>/dev/null | grep -q "Powered: yes" && break
    timeout 5 bluetoothctl power on >/dev/null 2>&1
    sleep 1
done
timeout 5 bluetoothctl show 2>/dev/null | grep -E "Controller|Powered"
exit 0
EOF
    $SUDO chmod 755 "$SBIN/mi-live-boot.sh"
    $SUDO tee "$ETC/systemd/system/mi-live-boot.service" >/dev/null <<EOF
[Unit]
Description=MI Live: Bluetooth on, Wi-Fi and USB power saving off (EEG headphones)
After=bluetooth.service NetworkManager.service
Wants=bluetooth.service

[Service]
Type=oneshot
ExecStart=$SBIN/mi-live-boot.sh
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
    $SUDO systemctl daemon-reload
    $SUDO systemctl enable bluetooth.service >/dev/null 2>&1
    if $SUDO systemctl enable mi-live-boot.service >/dev/null 2>&1; then ok "mi-live-boot service on (runs at every power-on)"
    else bad "could not switch on the mi-live-boot service"; fi
    $SUDO systemctl start mi-live-boot.service >/dev/null 2>&1
    if ( timeout 5 bluetoothctl show ) 2>/dev/null | grep -q "Powered: yes"; then
        ok "Bluetooth is on now: $( ( timeout 5 bluetoothctl show ) 2>/dev/null | grep Controller)"
    else
        warn "Bluetooth adapter not on right now - is the ASUS dongle plugged in?"
    fi
}

do_desktop() {
    step "3. Automatic login, no screen lock, no sleep"
    if [ -d "$ETC/gdm3" ]; then
        set_ini "$ETC/gdm3/custom.conf" daemon AutomaticLoginEnable True
        set_ini "$ETC/gdm3/custom.conf" daemon AutomaticLogin "$ME"
        ok "automatic login as \"$ME\" ($ETC/gdm3/custom.conf)"
    else
        bad "$ETC/gdm3 not found - set automatic login in Settings > Users by hand"
    fi
    if command -v gsettings >/dev/null 2>&1; then
        gsettings set org.gnome.desktop.screensaver lock-enabled false 2>/dev/null
        gsettings set org.gnome.desktop.session idle-delay 0 2>/dev/null
        gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type 'nothing' 2>/dev/null
        gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-battery-type 'nothing' 2>/dev/null
        gsettings set org.gnome.desktop.screensaver ubuntu-lock-on-suspend false 2>/dev/null
        ok "no screen lock, screen never blanks"
    fi
    $SUDO systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null 2>&1 \
        && ok "the Jetson never goes to sleep"
}

do_autostart() {
    step "4. MI Live starts by itself after power-on ($1)"
    chmod +x "$ROOT/autostart.sh" "$ROOT"/*.sh 2>/dev/null
    echo "$1" > "$HOME/.mi_live_autostart"
    mkdir -p "$HOME/.config/autostart"
    cat > "$HOME/.config/autostart/mi-live.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=MI Live (autostart)
Comment=Starts MI Live at power-on - turn off: bash $ROOT/setup_autostart.sh off
Exec=bash "$ROOT/autostart.sh"
Icon=$ROOT/trainsvm/apps/mi_live/linux/mi_live_icon.svg
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=5
EOF
    ok "~/.config/autostart/mi-live.desktop -> $ROOT/autostart.sh"
    case "$1" in
        bot) echo "        starts: headphones driver (searches and connects by itself), MI Live, the Arduino bot program and the phone page" ;;
        *)   echo "        starts: headphones driver (searches and connects by itself) and MI Live" ;;
    esac
}

do_status() {
    step "Status"
    local con; con="$(find_wifi)"
    if [ -n "$con" ]; then
        echo "Wi-Fi \"$SSID\": saved as \"$con\", autoconnect $(nmcli -g connection.autoconnect connection show "$con" 2>/dev/null),"\
             "priority $(nmcli -g connection.autoconnect-priority connection show "$con" 2>/dev/null),"\
             "for $( [ -z "$(nmcli -g connection.permissions connection show "$con" 2>/dev/null)" ] && echo "all users" || echo "one user only")"
    else echo "Wi-Fi \"$SSID\": not saved"; fi
    echo "Bluetooth AutoEnable: $(get_ini "$ETC/bluetooth/main.conf" Policy AutoEnable)   boot service: $(systemctl is-enabled mi-live-boot.service 2>/dev/null)"
    echo "Automatic login: $(get_ini "$ETC/gdm3/custom.conf" daemon AutomaticLoginEnable) ($(get_ini "$ETC/gdm3/custom.conf" daemon AutomaticLogin))"
    echo "MI Live at power-on: $( [ -f "$HOME/.config/autostart/mi-live.desktop" ] && cat "$HOME/.mi_live_autostart" 2>/dev/null || echo off)"
    echo "Last start: $(grep '\[autostart\]' "$HOME/.mi_live_autostart.log" 2>/dev/null | tail -n 3)"
}

do_off() {
    step "Autostart OFF"
    rm -f "$HOME/.config/autostart/mi-live.desktop"; echo off > "$HOME/.mi_live_autostart"
    ok "MI Live no longer starts at power-on"
    [ -d "$ETC/gdm3" ] && set_ini "$ETC/gdm3/custom.conf" daemon AutomaticLoginEnable False && ok "automatic login off"
    $SUDO systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null 2>&1 && ok "sleep allowed again"
    command -v gsettings >/dev/null 2>&1 && gsettings set org.gnome.desktop.screensaver lock-enabled true 2>/dev/null
    $SUDO systemctl disable mi-live-boot.service >/dev/null 2>&1 && ok "mi-live-boot service off"
    echo "        (the Wi-Fi \"$SSID\" stays saved and still connects by itself; Bluetooth AutoEnable stays on)"
}

echo "MI Live autostart setup - $(date '+%Y-%m-%d %H:%M')   (may ask for your password once)"
case "$ACTION" in
    status) do_status; exit 0 ;;
    off)    $SUDO true || exit 1; do_off; exit 0 ;;
    wifi)   $SUDO true || exit 1; do_wifi; exit $? ;;
esac
$SUDO true || exit 1
do_wifi
do_bluetooth
do_desktop
do_autostart "$ACTION"
echo
echo "== DONE. Test it: switch the Jetson off and on (or: sudo reboot)."
echo "   About 1 minute after power-on MI Live opens by itself. Switch the headphones on; they connect within ~30 s."
echo "   If something does not start: cat ~/.mi_live_autostart.log  and  cat ~/.mi_live_bridge.log"
echo "   Undo: bash $ROOT/setup_autostart.sh off"
