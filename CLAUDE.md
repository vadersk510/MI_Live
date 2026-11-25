# MI Live on the Jetson: context for Claude Code (handover from the claude.ai chat, 25 Nov 2026)

User: Rakshith (M S Rakshith), 2nd-year ECE. Explain simply; suggest the method first for logic changes.
Never handle passwords (Wi-Fi / sudo are typed by the user). Ask before deleting files.

## Setup
- Jetson Orin Nano dev kit, JetPack 6.2.1, user `eeg`, app in `~/Desktop/MI_Live`. ASUS USB Bluetooth dongle
  (built-in Bluetooth disabled by udev rule 81-disable-builtin-bt.rules).
- EEG headphones: Neiry LEHeadPhones2 / USAMS-YX05. Two Bluetooth sides: AUDIO (default 46:64:02:D6:EA:24,
  stored in ~/.mi_live_headphones_audio) and the EEG side (BLE).
- No BrainBit ARM64 driver -> EEG comes from `capsule_bridge` (Neiry Capsule library) under box64,
  started by `run_headset.sh`, sending to MI Live `live.py --source net --port 5006`. Log: ~/.mi_live_bridge.log
- Robot: Arduino Uno + L293D shield, 4 motors, serial lines via linux/bot_bridge.py (UDP 5005, phone page :8080).
- Autostart: setup_autostart.sh -> ~/.config/autostart/mi-live.desktop -> autostart.sh (Wi-Fi "Rakshith",
  Bluetooth on, MI Live + bot). Log: ~/.mi_live_autostart.log

## Known facts
- While the AUDIO side is connected, the EEG search cannot find the headphones, and the search knocks the audio off.
- The headphones switch themselves off after ~2.5 min without audio.
- keep_awake.sh: audio OFF during EEG search; audio ON after 10 s of EEG streaming; 17 kHz tone every 20 s while
  the audio is on; if EEG drops within 30 s of audio-on -> audio off, retry after 60 s.
- eeg_watchdog.sh: no "headphones connected ... samples/s" status for 22 s -> kill capsule_bridge (restart loop
  starts a new one after 1 s); 2nd time in a row -> bluetoothctl power off/on too.
- bt_audio_keeper.sh (24-25 Nov) was a MISTAKE: it reconnected audio every 10 s during the EEG search and caused
  "connects then drops immediately". It is retired (no-op) in MI_Live_update.tar.gz.

## Open task (where the chat stopped)
1. Install MI_Live_update.tar.gz (~/Downloads) with install_update.sh if not done; close MI Live first.
2. Run `bash ~/Desktop/MI_Live/fix_headphones_bt.sh` (headphones ON, laptop/phone Bluetooth OFF).
3. Start MI Live, watch ~/.mi_live_bridge.log: goal = EEG stays connected; after any drop it is back within 30 s;
   audio link + keep-alive tone keep the headphones on. Then reboot and check autostart (Wi-Fi + Bluetooth + app).
4. Tests: `bash ~/Desktop/MI_Live/test.sh`.

## Findings 25 Nov 2026 evening (bt_diag.sh, kernel + bluetoothd logs)
- EEG drop cause: ~2 s after every EEG connection the headphones' EEG side (C0:73:B4:5F:DE:77) sends an SMP
  Security Request ("unexpected SMP command 0x0b" in dmesg); adapter is "Pairable: no" with no pairing agent ->
  the headphones drop the link ~9 s later (17:03:42/44/51 and 17:47:10/12/21). So on LINUX the EEG side wants pairing.
- Neiry library calls removeAllKnowingDevices on every search: it deletes ALL BlueZ pairings, including the audio
  side (after a B4 run: 0 link keys, "46:64:02:D6:EA:24 not available") -> no sound card -> tone cannot play.
- bt_sink.sh (new): keep_awake.sh / fix_headphones_bt.sh switch the headphones to A2DP if the sound card exists.
- Planned (agreed method, not built yet): bt_agent.py = always-on BlueZ agent, auto-accepts pairing ONLY from the two
  headphone addresses, keeps adapter pairable; keep_awake.sh re-pairs the audio side if wiped; fix_headphones_bt.sh
  stops removing the EEG pairing.
- USB: ports next to the dongle show "device descriptor read/64, error -32" resets (cables / Arduino power?).
- Repo: everything is on GitHub (private); new Jetson -> README.md -> setup_new_jetson.sh.
