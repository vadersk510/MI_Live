# EEG bot: Jetson + Arduino + motor driver

```
 EEG headphones --Bluetooth--> JETSON: MI Live --UDP--> bot_bridge.py --USB serial--> ARDUINO --> motor driver --> 2 motors
 phone (same Wi-Fi) --http://<jetson-ip>:8080-------------^ (FORWARD / BACK, hold to drive)
```
* **Steering (LEFT / RIGHT)** comes from the EEG (MI Live).
* **Driving (FORWARD / BACK / STOP)** comes from a phone page served by the Jetson over Wi-Fi.
* The Jetson merges both and sends one line to the Arduino 20 times a second: `<F|B|S><L|R|C><000-255>`.
* The Arduino (`eeg_bot.ino`) mixes them into wheel speeds, ramps every change and stops by itself when the
  line goes quiet for 0.5 s.

## 1. Arduino -> motor driver pins

### L298N (remove the ENA and ENB jumpers, so the Arduino controls the speed)
| Arduino Uno / Nano | L298N | Purpose |
|---|---|---|
| D5 (PWM) | ENA | left motor speed |
| D7 | IN1 | left motor direction |
| D8 | IN2 | left motor direction |
| D6 (PWM) | ENB | right motor speed |
| D9 | IN3 | right motor direction |
| D10 | IN4 | right motor direction |
| GND | GND | shared ground (required) |
| - | OUT1 / OUT2 | left motor |
| - | OUT3 / OUT4 | right motor |
| - | 12V, GND | motor battery + and - |
| - | 5V | leave UNCONNECTED (the Arduino is powered by the Jetson's USB) |

### TB6612FNG (more efficient, but max 13.5 V and 1.2 A per motor)
| Arduino | TB6612FNG |
|---|---|
| D5 / D7 / D8 | PWMA / AIN1 / AIN2 (left) |
| D6 / D9 / D10 | PWMB / BIN1 / BIN2 (right) |
| D4 | STBY |
| 5V, GND | VCC, GND |
| - | VM = motor battery +, AO1/AO2 left motor, BO1/BO2 right motor |

Optional: an emergency-stop push button from **D2 to GND** (stops while pressed). LED 13 = commands arriving.

## 2. The logic in eeg_bot.ino
| Command | Wheels |
|---|---|
| standing + LEFT / RIGHT | turn on the spot at SPIN_PWM (150) |
| FORWARD / BACK | both wheels at the phone's speed |
| moving + LEFT / RIGHT | smooth curve: inside wheel at ARC_INNER (35 %) of the speed |
| LEFT while reversing | the nose still turns left |
| any change | ramped: speeding up 0 -> 255 in ~0.4 s, stopping in ~0.17 s |
| no line for 0.5 s | STOP |

Tuning at the top of the file: `MIN_PWM` (lowest PWM that still moves your motors), `SPIN_PWM`, `ARC_INNER`,
`ACCEL_STEP`, `DECEL_STEP`, `INVERT_LEFT/RIGHT`.
Test without the Jetson: Arduino IDE Serial Monitor, 115200 baud, "Newline": `w` forward, `x` back, `a` left,
`d` right, `s` stop (each lasts 2 s).

## 3. Power: three separate parts
| Part | Supply | Spec |
|---|---|---|
| Jetson Orin Nano dev kit | own battery + converter | **4S Li-ion 18650 pack (4S2P)**: 14.8 V nominal, 12.0-16.8 V, ~6-7 Ah (~90-100 Wh), 4S BMS >= 10 A. **Boost (or buck-boost) DC-DC converter set to 19.0 V, >= 5 A out (>= 100 W)**, into the 5.5 x 2.5 mm DC jack (centre +). 7.5 A fuse + switch at the battery. |
| Motors + motor driver | own battery | 12 V gear motors with L298N: **3S Li-ion 18650 pack (3S2P)**: 11.1 V nominal, 9.0-12.6 V, ~6 Ah, 3S BMS >= 10-15 A. 6 V "BO" motors: 2S pack (7.4 V). 5 A fuse + switch. 470-1000 uF / 25 V capacitor at the driver's supply input, 0.1 uF ceramic across each motor. |
| Arduino | Jetson USB | 5 V from the same USB cable that carries the data (about 50 mA). |

Why: NVIDIA's own adapter for this board is **19 V**; the carrier board's worst-case rating is **4.2 A at 19 V (~80 W)**;
the USB-C port is **data only**. A 4S pack always stays below 19 V, so the converter boosts it to a steady 19 V
even when the battery sags. Typical draw with MI Live is far below the worst case: measure yours with `tegrastats`.

Grounds: Arduino GND, driver GND and the motor battery minus meet at the driver. The USB cable also connects the
Jetson's ground to the Arduino's; that is needed for the data. For full separation of the Jetson from the motor
side, put a **USB isolator (ADuM3160 type, 12 Mbit/s)** between the Jetson and the Arduino. Keep the motor
wires away from the USB cable. Charge each pack with its own BMS/balance charger (4S = 16.8 V, 3S = 12.6 V).

## 4. On the Jetson
`B0 - Bot setup (once)` -> reboot -> `B1 - Bot wheel test` (wheels off the table) -> `B2` (arrow keys) ->
`B4 - START MI Live + BOT (headset)`. The phone page address appears in a notification and in `~/.mi_live_bot.log`.
Tip: use a **5 GHz** Wi-Fi network for the phone, so it does not crowd the EEG's 2.4 GHz Bluetooth.
