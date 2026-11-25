MI Live on Linux / NVIDIA Jetson - the complete app, without training
=====================================================================
Window, signal check, calm calibration (recorded, saved day-wise), cued test, free mode with LEFT / RIGHT
decisions, bot output (UDP or serial). Training stays on the laptop; Sushanth's best model is included and
opens automatically:
  trainsvm/data/mi_bci/Sushanth/decoders_live/live_2026-11-01_082414.json

NEEDS: JetPack 5 or 6 (Ubuntu 20.04 / 22.04, Python 3.8 or newer), a monitor, internet once for setup.

1. SETUP (once)
     tar -xzf MI_Live_linux.tar.gz && cd MI_Live
     bash setup_linux.sh                 installs python3-tk, PortAudio, BlueZ, numpy, scipy, scikit-learn ...
     bash test.sh                        should end with "47 passed"

2. THE HEADPHONES WITHOUT THE LAPTOP (Neiry Capsule driver + box64) - NEW 2 Nov 2026
   Neiry's Capsule SDK (which came with the headphones) has a Linux driver, built for x86-64 only. The Jetson runs it
   through box64 (an x86-64 emulator for ARM). Once:   bash install_box64.sh   (icon "8 - Install headphones driver")
   It builds box64 (10-25 min), installs the libraries it needs and ends with a test against Neiry's simulated
   device ("CONNECTED: 6 EEG channels at 250.0 Hz"). After that "2 - START MI Live (headset)" starts the driver by
   itself (log: ~/.mi_live_bridge.log) and MI Live receives the EEG on the Jetson - no laptop.
   Test the whole route without headphones:   CAPSULE_TYPE=sinwave ./run_headset.sh
   Tested on x86-64 Linux with the simulated device (248.5 samples/s, no gaps). Not yet tested under box64 or with
   the real headphones - if it fails, send ~/.mi_live_bridge.log to Claude; the laptop relay (icon 6) still works.

   UPDATE 3 Nov 2026 (tested with the real headphones on the Jetson: 4 channels, 250/s):
     - once:            bash pair_headphones_audio.sh   (icon 9) - else the headphones switch OFF after ~2.5 min
     - after each boot: bash fix_bluetooth.sh           (Wi-Fi power save off, USB sleep off, Bluetooth restart)
     - turn the laptop's / phone's Bluetooth OFF (they grab the headphones when the link drops)
     - the driver reconnects by itself (5 s without EEG), restarts itself if stuck, and only one driver runs
     - log: grep -E "\[bridge\]|\[awake\]" ~/.mi_live_bridge.log | tail -20
       good contact: "signal A1 .. C3 .. C4 .. A2 .. uV" all about 2-30

   (Other option, if BrainBit ever sends it: THE BRAINBIT DRIVER FOR ARM64)
   BrainBit's public Linux driver is for x86_64 PCs only (checked 1 Nov 2026: github.com/BrainbitLLC/linux_neurosdk2
   has x86_64 files only; their only ARM64 build is for ANDROID (unity_neurosdk2, arm64-v8a) and does NOT work on
   the Jetson's Ubuntu). So the Jetson needs libneurosdk2.so BUILT FOR LINUX AARCH64, from BrainBit
   (developer support). When you have it, copy it to
     trainsvm/hardware/eeg_headphones/brain_bit/pyneurosdk2-1.0.15/neurosdk/libs/linux/aarch64/libneurosdk2.so
   (or install BrainBit's .deb if they give you one), then
     bash check_setup.sh                 shows: driver found, built for aarch64, Bluetooth adapter, ... OK
   The app checks this by itself and explains what is missing when you press Scan.

3. RUN - like on Windows: double-click an icon
   setup_linux.sh puts these on the desktop and in the applications menu (search "MI Live"):
     1 - SETUP MI Live (first time only)   2 - START MI Live (headset)   3 - MI Live simulator (no headset)
     4 - MI Live demo (real 2b EEG)        5 - CHECK setup               6 - MI Live via laptop (relay)
     7 - LEFT-RIGHT screen (via laptop)
   First time a desktop icon is used: right-click it -> "Allow Launching". Icons missing? bash install_desktop_icons.sh
   The same from a terminal:
     ./run_headset.sh                    the full app with the headphones (Scan, Connect, 1. Signal check ...)
                                         subject = Sushanth; another person: SUBJECT=Name ./run_headset.sh
     ./run_mind_display.sh --source headset    only the big LEFT / RIGHT screen with Sushanth's model
     ./run_simulator.sh                  no headset (Left / Right arrow keys)
     ./run_relay.sh                      until the driver arrives: EEG relayed from the Windows laptop
                                         (on the laptop: python tools\eeg_bridge.py ; Jetson over USB-C = 192.168.55.1)

4. NEW RECORDINGS -> TRAINING ON THE LAPTOP -> MODEL BACK TO THE JETSON
   Recordings are saved in  trainsvm/data/mi_bci/<Name>/  and  trainsvm/data/subjects/<Name>/<date>/session_NN/.
   Copy both folders to the same place on the laptop, train there (MI Live: "Retrain my model", option 2),
   then copy the new live_*.json from the laptop's data/mi_bci/<Name>/decoders_live/ to the same folder here.
   It appears in the app's Model list at the next start.

NOTE: Sushanth's model is NOT READY: 50.6 % on blocks it never saw (462 trials, 4 days) - about chance, so the
LEFT / RIGHT shown will mostly be guesses. It improves only if his recordings start to show the left/right pattern
(GOOD signal, stable Bluetooth, the real-squeeze block). Retrain on the laptop and copy the new model here.
