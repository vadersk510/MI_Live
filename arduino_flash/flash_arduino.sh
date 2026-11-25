#!/usr/bin/env bash
# Upload eeg_bot_l293d.hex (4-motor L293D shield bot) to an Arduino Uno plugged into this Jetson by USB.
# Usage:  bash flash_arduino.sh            (finds the port by itself)
#         bash flash_arduino.sh /dev/ttyACM0
set -u
cd "$(dirname "$0")"
HEX="eeg_bot_l293d.hex"

echo "== 1/4 avrdude (the upload tool)"
if ! command -v avrdude >/dev/null 2>&1; then
  echo "   installing avrdude (asks for your password once)..."
  sudo apt-get update -qq && sudo apt-get install -y avrdude || { echo "!! could not install avrdude (internet?)"; exit 1; }
fi

echo "== 2/4 Arduino port"
PORT="${1:-}"
if [ -z "$PORT" ]; then
  PORT=$(ls /dev/ttyACM* /dev/ttyUSB* 2>/dev/null | head -1)
fi
if [ -z "$PORT" ]; then
  echo "!! No Arduino found (/dev/ttyACM* or /dev/ttyUSB*)."
  echo "   - use a DATA USB cable (the one that uploads from the laptop), plug it into the Arduino's USB socket"
  echo "   - if dmesg shows 'brltty', run: sudo apt remove -y brltty   then replug"
  exit 1
fi
echo "   using $PORT"

echo "== 3/4 freeing the port"
if command -v fuser >/dev/null 2>&1 && fuser "$PORT" >/dev/null 2>&1; then
  echo "!! $PORT is in use (MI Live or Serial Monitor is open). Close it and run this again."
  exit 1
fi
SUDO=""
[ -w "$PORT" ] || { echo "   no permission on $PORT yet (log out/in after 'B0 - Bot setup'); using sudo"; SUDO="sudo"; }

echo "== 4/4 uploading (motor battery should be OFF)"
# Genuine Uno / most clones: 115200.  Old-bootloader clones (Nano style): 57600.
for BAUD in 115200 57600; do
  echo "   trying $BAUD baud..."
  if $SUDO avrdude -p atmega328p -c arduino -P "$PORT" -b "$BAUD" -D -U "flash:w:$HEX:i" 2>&1 | tee /tmp/avrdude.log | grep -E "bytes of flash (written|verified)|error|not in sync|programmer is not responding"; then
    if grep -q "bytes of flash verified" /tmp/avrdude.log; then
      echo
      echo "OK  Uploaded and verified. The Arduino now runs the 4-motor L293D bot program."
      echo "    Test: wheels lifted, battery ON, then:  python3 -c \"import serial,time;s=serial.Serial('$PORT',115200,timeout=.3);time.sleep(2);print(s.read(200).decode(errors='ignore'))\""
      echo "    You should see 'EEG_BOT L293D ready' and 'ST SC 0 0 NOLINK' lines."
      exit 0
    fi
  fi
done
echo
echo "!! Upload failed at both speeds. Full log: /tmp/avrdude.log"
echo "   Check: board is an Uno (ATmega328P), cable carries data, MI Live closed. Paste the log to Claude."
exit 1
