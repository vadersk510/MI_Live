# MI Live – EEG-controlled robot on a Jetson

Motor-imagery BCI: the **Neiry EEG headphones** stream EEG to an **NVIDIA Jetson Orin Nano**. **MI Live**
decodes LEFT / RIGHT imagery and steers an **Arduino robot**, while a phone page on the same Wi-Fi drives
FORWARD / BACK. At power-on the Jetson connects to Wi-Fi, switches Bluetooth on and starts everything by itself.

Author: M S Rakshith (USN 1SI24EC134), 2nd-year ECE.

> **Private repo.** It contains Neiry's Capsule library (`libCapsuleClient.so`) and a test subject's EEG
> recordings (Sushanth). Don't make it public without removing both.

---

## Set up a brand-new Jetson (from an empty SD card)

1. **Flash JetPack 6.x** (tested: 6.2.1, Ubuntu 22.04) onto the SD card with NVIDIA's SD card image, boot,
   create the user and log in to the desktop. Connect to the internet.
2. **Get this repo onto the Jetson at `~/Desktop/MI_Live`:**
   ```bash
   sudo apt install -y git gh
   gh auth login                      # GitHub account -> HTTPS -> log in with a web browser
   git clone https://github.com/<your-account>/MI_Live.git ~/Desktop/MI_Live
   ```
   (Or on github.com: **Code → Download ZIP**, unzip it and rename the folder to `~/Desktop/MI_Live`.)
3. **Plug in** the ASUS USB-BT500 Bluetooth dongle and the Arduino (USB).
4. **Run the one-shot setup** (~30–45 min; it asks for your password and the Wi-Fi password):
   ```bash
   bash ~/Desktop/MI_Live/setup_new_jetson.sh
   ```
5. After the reboot: switch the headphones **ON**, then pair their audio side once (MI Live closed):
   ```bash
   bash ~/Desktop/MI_Live/fix_headphones_bt.sh
   ```
6. Check: `bash ~/Desktop/MI_Live/test.sh` → all tests pass.

`setup_new_jetson.sh` runs these existing scripts in order. If one step fails, you can re-run just that one:

| Step | Script | What it does |
|---|---|---|
| 1 | `setup_linux.sh` | apt packages, Python packages (`requirements-linux.txt`), `bluetooth`/`dialout` groups, desktop icons, check |
| 2 | *(in setup_new_jetson.sh)* | Bluetooth audio plugins on (JetPack turns them off), `pulseaudio-module-bluetooth`, built-in radio off when the dongle is used |
| 3 | `install_box64.sh` | builds **box64** so the ARM Jetson can run Neiry's x86-64 driver (`capsule_bridge`) |
| 4 | `setup_bot.sh` | Arduino serial permission, removes `brltty` |
| 5 | `arduino_flash/flash_arduino.sh` | uploads `eeg_bot_l293d.hex` (4 motors, L293D shield) |
| 6 | `setup_autostart.sh` | Wi-Fi saved system-wide, Bluetooth on at boot, auto-login, MI Live + bot at power-on |

Skip steps with e.g. `SKIP="3 5" bash setup_new_jetson.sh`. Another Wi-Fi: `WIFI_SSID="Name" bash setup_autostart.sh`.

---

## Hardware

| Part | Notes |
|---|---|
| Jetson Orin Nano dev kit | JetPack 6.2.1, user `eeg` (any user works) |
| ASUS USB-BT500 Bluetooth dongle | RTL8761B; built-in Bluetooth disabled by udev rule `81-disable-builtin-bt.rules` |
| Neiry headphones (LEHeadPhones2 / USAMS-YX05) | two Bluetooth sides: **AUDIO** (USAMS-YX05, classic) and **EEG** (BLE, 4 ch A1 C3 C4 A2 @ 250 Hz) |
| Arduino Uno + L293D motor shield, 4 motors | serial over USB; firmware in `arduino_flash/` |
| Phone | control page `http://<jetson-ip>:8080` on the same Wi-Fi |

## Daily use – desktop icons

| Icon | Starts |
|---|---|
| **B4 – START MI Live + BOT (headset)** | the full system: headphones EEG → MI Live → bot, phone drives (`run_headset_bot.sh`) – the same thing autostart runs |
| 2 – START MI Live (headset) | MI Live with the headphones, no bot |
| B2 / 3 – simulator | arrow keys instead of EEG |
| B3 / 4 – real 2b EEG demo | a recorded BCI Competition IV 2b session steers |
| B1 – Bot wheel test | motors only (lift the wheels) |
| 5 – CHECK setup | checks Python, packages, models, driver, Bluetooth |

Logs: `~/.mi_live_bridge.log` (headphones driver, audio keep-alive, watchdog), `~/.mi_live_bot.log`,
`~/.mi_live_autostart.log`, `~/.mi_live_last_run.log`.

## Repository layout

```
MI_Live/                         <- clone to ~/Desktop/MI_Live
├── setup_new_jetson.sh          one-shot setup for a blank Jetson
├── setup_linux.sh  install_box64.sh  setup_bot.sh  setup_gpio.sh  setup_autostart.sh  install_desktop_icons.sh
├── run_headset_bot.sh           B4: MI Live + headphones + bot   (run_*.sh = the other icons)
├── run_headset.sh               starts the headphones driver loop + keep_awake.sh + eeg_watchdog.sh + MI Live
├── autostart.sh                 power-on start (Wi-Fi wait, Bluetooth on, B4)
├── keep_awake.sh  bt_sink.sh    headphones' audio link + 17 kHz keep-alive tone every 20 s
├── eeg_watchdog.sh              restarts the driver if no EEG for 22 s
├── fix_headphones_bt.sh  bt_diag.sh  fix_bluetooth.sh  pair_headphones_audio.sh   Bluetooth tools
├── test.sh  check_setup.sh
├── CLAUDE.md                    hand-over notes (state of the work, known Bluetooth facts)
├── arduino_flash/               eeg_bot_l293d.ino/.hex + flash_arduino.sh
└── trainsvm/
    ├── apps/mi_live/            MI Live (Python): live.py, milive/, tests/, tools/, models/
    │   ├── capsule_bridge/      Neiry Capsule driver bridge (C++ source + built x86-64 binary + libs for box64)
    │   ├── linux/               Linux copies of the starters, bot_bridge.py (Arduino + phone page), gpio_bot.py, phone/
    │   ├── bot_examples/        Arduino sketches (older 2-motor versions)
    │   └── _out/train2b_cache_notch/   BCI IV 2b demo data (B01–B09)
    ├── apps/mi_bci/             earlier MI-BCI app (training paradigm, SVM)
    ├── data/                    subject data: Sushanth's sessions + his live decoder (used by run_headset.sh)
    └── hardware/eeg_headphones/brain_bit/pyneurosdk2-1.0.15/   BrainBit SDK (tried first; no ARM64 lib, so
                                                                  the Jetson falls back to capsule_bridge)
```

The top-level `*.sh` files and `trainsvm/apps/mi_live/linux/*.sh` are the same starters in two places
(the icons use the top-level ones). Keep them in step when you change one.

## Known issues (25 Nov 2026)

- **EEG drops ~10 s after connecting.** Kernel log: `unexpected SMP command 0x0b from c0:73:...` – the
  headphones' EEG side asks to **pair** about 2 s after connecting; the adapter is `Pairable: no` with no
  pairing agent, so the headphones drop the link. Planned fix: a small always-on pairing agent that only
  accepts the headphones' two addresses, plus `keep_awake.sh` re-pairing the audio side.
- **The Neiry library wipes all Bluetooth pairings** (`removeAllKnowingDevices`) on every search, including
  the audio side → no sound card → the keep-alive tone can't play → the headphones switch off.
  `bt_sink.sh` switches the audio to music mode (A2DP) when a sound card exists; re-pairing is still to do.
- The USB ports next to the dongle showed `device descriptor read/64, error -32` resets – check cables /
  power (the Arduino with motors on the same hub).
- Details and history: `CLAUDE.md`.

## Not in this repo

- `~/Desktop/eeg_headphones/` – vendor downloads (Windows Bluetooth driver installers, full Neiry SDK,
  licence key). Not needed on the Jetson; keep your own copy.
- Logs, `__pycache__`, `_out/command_log.csv`, backups (`*.bak*`) – see `.gitignore`.
- The BCI IV 2b `.mat` files (only the preprocessed cache `_out/train2b_cache_notch/` is included).
