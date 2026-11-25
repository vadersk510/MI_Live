/*
  eeg_bot_l293d.ino  -  MI Live EEG bot, 4 motors / 4 wheels, Arduino Uno + L293D Motor Driver Shield (Adafruit v1 / clone)

  Library: "Adafruit Motor Shield library" (v1, AFMotor.h)  ->  Arduino IDE: Tools > Manage Libraries,
           search "Adafruit Motor Shield library" (NOT the "V2" one - that is for the I2C shield).

  Same serial link as before (USB, 115200 baud, one line per command, ~20 lines/s from the Jetson):
     <M><T><NNN>\n     M = F (forward) / B (back) / S (stand still)
                       T = L (left) / C (centre) / R (right)
                       NNN = speed 000-255 (from the phone slider)
     examples: FC200  forward straight    FL180  forward curving left
               SL000  turn left on the spot      SC000  stop
  Also accepted: words LEFT / RIGHT / STOP / FORWARD / BACK, and single keys for Serial Monitor
     w = forward, x = back, a = left, d = right, s = stop   (each key drives for 1.5 s)
  Reply, 10 times a second:  ST <MT> <leftPWM> <rightPWM> [NOLINK] [ESTOP]   (PWM is signed, -255..255)

  Safety: no valid command for 0.5 s -> stop.  Optional push button D2 -> GND = emergency stop.

  Shield pins used by the library (do NOT use them for anything else):
     D4, D7, D8, D12 (74HC595 shift register),  D11 = M1 speed, D3 = M2 speed, D6 = M4 speed, D5 = M3 speed
  Free pins: D0/D1 (USB serial), D2, D13, A0-A5 (and D9/D10 if the servo headers are unused).
*/

#include <AFMotor.h>

// ----------------------------- settings ---------------------------------------------------------
// 4 motors / 4 wheels (skid steer). Both motors on a side always get the same command.
//   Left side  : M1 = left FRONT,  M2 = left REAR    (the two terminal blocks on one edge of the shield)
//   Right side : M4 = right FRONT, M3 = right REAR   (the two terminal blocks on the other edge)
// For a 2-wheel bot set FOUR_WD = false (then only M1 = left and M4 = right are used).
const bool    FOUR_WD      = true;
const uint8_t LEFT_PORT    = 1;      // M1  left front
const uint8_t LEFT_PORT_2  = 2;      // M2  left rear
const uint8_t RIGHT_PORT   = 4;      // M4  right front
const uint8_t RIGHT_PORT_2 = 3;      // M3  right rear

// If ONE wheel spins the wrong way, flip only its flag here (instead of swapping its two wires).
const bool INV_LEFT_FRONT  = false;  // M1
const bool INV_LEFT_REAR   = false;  // M2
const bool INV_RIGHT_FRONT = false;  // M4
const bool INV_RIGHT_REAR  = false;  // M3

const int  MIN_PWM        = 90;      // below this the motor only hums (L293D loses ~2 V). Tune 70-120.
const int  TURN_PWM       = 180;     // turning on the spot (4WD skid-steer needs more push to turn)
const int  INNER_PERCENT  = 35;      // inside wheel speed in a curve, % of the outside wheel
const int  ACCEL_STEP     = 6;       // PWM per 10 ms when speeding up  (~0.4 s to full)
const int  DECEL_STEP     = 15;      // PWM per 10 ms when slowing down (~0.17 s to stop)
const unsigned long LINK_TIMEOUT_MS = 500;   // stop if the Jetson goes quiet
const unsigned long MANUAL_HOLD_MS  = 1500;  // how long a Serial Monitor key drives
const unsigned long STATUS_MS       = 100;   // status line rate
const bool    USE_ESTOP  = true;     // button D2 -> GND (internal pull-up; harmless if no button)
const uint8_t ESTOP_PIN  = 2;
const int     DEFAULT_KEY_SPEED = 180;
// --------------------------------------------------------------------------------------------------

AF_DCMotor mL(LEFT_PORT,  MOTOR12_1KHZ);
AF_DCMotor mR(RIGHT_PORT, MOTOR12_1KHZ);
AF_DCMotor mL2(FOUR_WD ? LEFT_PORT_2  : LEFT_PORT,  MOTOR12_1KHZ);
AF_DCMotor mR2(FOUR_WD ? RIGHT_PORT_2 : RIGHT_PORT, MOTOR12_1KHZ);

char  cmdMove = 'S', cmdTurn = 'C';
int   cmdSpeed = 0;
int   targetL = 0, targetR = 0;      // signed -255..255
int   curL = 0, curR = 0;
int   appliedL = 9999, appliedR = 9999;
unsigned long lastCmdMs = 0, holdMs = LINK_TIMEOUT_MS;
unsigned long lastRampMs = 0, lastStatusMs = 0;
bool  linkOk = false, estop = false;

char  lineBuf[24];
uint8_t lineLen = 0;

// Map the phone's 0-255 speed onto the range where the motors actually turn.
int scaleSpeed(int s) {
  if (s <= 0) return 0;
  if (s > 255) s = 255;
  return MIN_PWM + (long)s * (255 - MIN_PWM) / 255;
}

int innerOf(int outer) {
  int v = (long)outer * INNER_PERCENT / 100;
  if (v > 0 && v < MIN_PWM) v = MIN_PWM;   // keep the inner wheel turning instead of stalling
  return v;
}

void computeTargets() {
  int v = scaleSpeed(cmdSpeed);
  if (cmdMove == 'S' || v == 0) {                    // standing still
    if (cmdTurn == 'L')      { targetL = -TURN_PWM; targetR =  TURN_PWM; }
    else if (cmdTurn == 'R') { targetL =  TURN_PWM; targetR = -TURN_PWM; }
    else                     { targetL = 0;         targetR = 0; }
    return;
  }
  int outer = v, inner = innerOf(v);
  int sgn = (cmdMove == 'F') ? 1 : -1;
  int l = outer, r = outer;
  // Forward + LEFT: slow the left wheel.  Back + LEFT: slow the RIGHT wheel, so the front still turns left.
  if (cmdTurn == 'L') { if (sgn > 0) l = inner; else r = inner; }
  if (cmdTurn == 'R') { if (sgn > 0) r = inner; else l = inner; }
  targetL = sgn * l;
  targetR = sgn * r;
}

void setCommand(char m, char t, int s, unsigned long hold) {
  cmdMove = m; cmdTurn = t; cmdSpeed = s;
  lastCmdMs = millis(); holdMs = hold; linkOk = true;
  computeTargets();
}

void parseLine(char *s) {
  // trim spaces / CR
  while (*s == ' ' || *s == '\r') s++;
  int n = strlen(s);
  while (n > 0 && (s[n-1] == ' ' || s[n-1] == '\r')) s[--n] = 0;
  if (n == 0) return;
  for (int i = 0; i < n; i++) s[i] = toupper(s[i]);

  if (n == 1) {                                       // Serial Monitor keys
    switch (s[0]) {
      case 'W': setCommand('F', 'C', DEFAULT_KEY_SPEED, MANUAL_HOLD_MS); return;
      case 'X': setCommand('B', 'C', DEFAULT_KEY_SPEED, MANUAL_HOLD_MS); return;
      case 'A': setCommand('S', 'L', 0, MANUAL_HOLD_MS); return;
      case 'D': setCommand('S', 'R', 0, MANUAL_HOLD_MS); return;
      case 'S': setCommand('S', 'C', 0, LINK_TIMEOUT_MS); return;
    }
  }
  if (!strcmp(s, "LEFT"))    { setCommand('S', 'L', 0, LINK_TIMEOUT_MS); return; }
  if (!strcmp(s, "RIGHT"))   { setCommand('S', 'R', 0, LINK_TIMEOUT_MS); return; }
  if (!strcmp(s, "STOP"))    { setCommand('S', 'C', 0, LINK_TIMEOUT_MS); return; }
  if (!strcmp(s, "FORWARD")) { setCommand('F', 'C', DEFAULT_KEY_SPEED, LINK_TIMEOUT_MS); return; }
  if (!strcmp(s, "BACK"))    { setCommand('B', 'C', DEFAULT_KEY_SPEED, LINK_TIMEOUT_MS); return; }

  // <M><T><NNN>
  if (n >= 2 && strchr("FBS", s[0]) && strchr("LCR", s[1])) {
    int sp = 0;
    for (int i = 2; i < n; i++) { if (s[i] < '0' || s[i] > '9') return; sp = sp * 10 + (s[i] - '0'); if (sp > 999) return; }
    if (sp > 255) sp = 255;
    setCommand(s[0], s[1], sp, LINK_TIMEOUT_MS);
  }
  // anything else is ignored (does NOT refresh the link timer)
}

int rampToward(int cur, int tgt) {
  if (cur == tgt) return cur;
  // reversing direction: brake to 0 first
  if ((cur > 0 && tgt < 0) || (cur < 0 && tgt > 0)) {
    int c = (cur > 0) ? cur - DECEL_STEP : cur + DECEL_STEP;
    if ((cur > 0 && c < 0) || (cur < 0 && c > 0)) c = 0;
    return c;
  }
  bool faster = abs(tgt) > abs(cur);
  int step = faster ? ACCEL_STEP : DECEL_STEP;
  if (cur == 0 && faster) {                           // jump straight to MIN_PWM so it doesn't hum
    int start = (tgt > 0) ? MIN_PWM : -MIN_PWM;
    return (abs(start) > abs(tgt)) ? tgt : start;
  }
  if (tgt > cur) { cur += step; if (cur > tgt) cur = tgt; }
  else           { cur -= step; if (cur < tgt) cur = tgt; }
  if (!faster && abs(cur) < MIN_PWM / 2) cur = (abs(tgt) < MIN_PWM / 2) ? tgt : cur;  // finish the stop cleanly
  return cur;
}

void driveOne(AF_DCMotor &m, int v, bool inv) {
  if (inv) v = -v;
  if (v == 0) { m.setSpeed(0); m.run(RELEASE); return; }
  m.setSpeed(abs(v));
  m.run(v > 0 ? FORWARD : BACKWARD);
}

void applyMotors() {
  if (curL == appliedL && curR == appliedR) return;
  driveOne(mL, curL, INV_LEFT_FRONT);
  driveOne(mR, curR, INV_RIGHT_FRONT);
  if (FOUR_WD) { driveOne(mL2, curL, INV_LEFT_REAR); driveOne(mR2, curR, INV_RIGHT_REAR); }
  appliedL = curL; appliedR = curR;
}

void setup() {
  Serial.begin(115200);
  if (USE_ESTOP) pinMode(ESTOP_PIN, INPUT_PULLUP);
  curL = curR = 0;
  applyMotors();
  Serial.println(F("EEG_BOT L293D ready"));
}

void loop() {
  unsigned long now = millis();

  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') { lineBuf[lineLen] = 0; parseLine(lineBuf); lineLen = 0; }
    else if (lineLen < sizeof(lineBuf) - 1) lineBuf[lineLen++] = c;
    else lineLen = 0;                                  // too long: drop it
  }

  if (linkOk && now - lastCmdMs > holdMs) {           // Jetson went quiet -> stop
    linkOk = false; cmdMove = 'S'; cmdTurn = 'C'; cmdSpeed = 0; computeTargets();
  }
  estop = USE_ESTOP && digitalRead(ESTOP_PIN) == LOW;
  if (estop) { targetL = targetR = 0; curL = curR = 0; }   // e-stop: cut instantly, no ramp

  if (now - lastRampMs >= 10) {
    lastRampMs = now;
    curL = rampToward(curL, targetL);
    curR = rampToward(curR, targetR);
  }
  applyMotors();

  if (now - lastStatusMs >= STATUS_MS) {
    lastStatusMs = now;
    Serial.print(F("ST ")); Serial.print(cmdMove); Serial.print(cmdTurn);
    Serial.print(' '); Serial.print(curL); Serial.print(' '); Serial.print(curR);
    if (!linkOk) Serial.print(F(" NOLINK"));
    if (estop)   Serial.print(F(" ESTOP"));
    Serial.println();
  }
}
