capsule_bridge - headphones driver for Linux, using Neiry's Capsule library (libCapsuleClient.so, x86_64)
Reads the LEHeadPhones2 over Bluetooth and sends the raw EEG (A1, C3, C4, A2, uV, 250/s) to MI Live (port 5006).
x86_64 Linux PC: runs directly.  Jetson (ARM64): runs under box64 (bash install_box64.sh once).
"2 - START MI Live (headset)" starts it automatically when the BrainBit driver for this processor is missing.
Test without headphones:  [box64] ./capsule_bridge --type sinwave --seconds 15
Log while MI Live runs: ~/.mi_live_bridge.log
Tested 2026-11-02 on x86_64 Linux with Neiry's simulated device: 248.5 samples/s, no gaps, values in uV.
NOT yet tested with the real headphones or under box64.

2 Nov 2026 (later): on the Jetson the search hung (box64 could not pass GDBusObjectProxy to the ARM GLib). Fix:
run_bridge.sh makes box64 EMULATE x86-64 GLib/GIO from Ubuntu 22.04 (x86libs/), and libCapsuleClient.so had its unused
GTK/Pango/Cairo/fontconfig dependencies removed (patchelf; it calls none of them). The original library is still in
hardware/eeg_headphones/Capsule_2.0.59/CapsuleAPI/Linux/Lib/.

2 Nov 2026 (evening): the stream stopped after ~20 s on the Jetson. The bridge now
 - prints a clock time on every line,
 - restarts the connection by itself if no EEG arrives for 5 s, or if the headphones disconnect
   (look for "reconnecting" in ~/.mi_live_bridge.log),
 - CAPSULE_SCALE=<number> multiplies the values if the signal-check shows the wrong size.

3 Nov 2026: three safety layers so the signal keeps coming:
 1. no EEG for 5 s, or the headphones drop -> the bridge releases them, searches and connects again (~3 s gap)
 2. the bridge itself gets stuck (20 s) or gets no EEG for 45 s -> it quits ...
 3. ... and run_headset.sh starts it again after 3 s (MI Live accepts the new connection by itself)
Units are now found from the sample-to-sample change (volts / millivolts / microvolts), and every 5 s the log shows
"signal A1 .. C3 .. C4 .. A2 .. uV" (normal EEG: about 2-30). Battery and mode changes are logged too.
If drops are frequent: bash linux/fix_bluetooth.sh (Wi-Fi power save off, USB auto-sleep off, Bluetooth restart).

3 Nov 2026 (later):
 - Only ONE driver runs: starting MI Live stops drivers / restart loops left from an earlier window
   (two drivers took the headphones from each other -> drop ~8 s after reopening).
 - The headphones switch OFF after ~2.5 min with no audio device. Pair them once as audio
   (bash pair_headphones_audio.sh, address 46:64:02:D6:EA:24); keep_awake.sh then keeps the audio link
   connected while MI Live runs ("[awake]" lines in ~/.mi_live_bridge.log).
