// =====================================================================================================
//  EEG BOT - Arduino Uno / Nano motor controller for MI Live on the Jetson
// =====================================================================================================
//  Who decides what:
//    STEERING  (LEFT / RIGHT / none) .... from the EEG: MI Live on the Jetson
//    DRIVE     (FORWARD / BACK / STOP) .. from a phone over Wi-Fi: web page served by the Jetson
//  The Jetson merges both (linux/bot_bridge.py) and sends ONE line over USB serial, 20 times a second:
//
//      <drive><steer><speed>\n     drive F / B / S,  steer L / R / C (centre),  speed 000-255
//      e.g.  "FL180"  = forward, steering left, speed 180      "SC000" = stand still
//
//  Also understood (for testing):
//    single letters from MI Live's own "Serial port" box:  L / R / S / F  + newline  (steering only)
//    Serial Monitor keys (115200 baud, "Newline"):  w = forward  x = back  a = left  d = right  s = stop
//
//  How it moves (easy to control with slow, noisy EEG decisions):
//    standing still + LEFT/RIGHT  -> turns on the spot, gently (SPIN_PWM)
//    moving + LEFT/RIGHT          -> smooth curve: the inside wheel slows to ARC_INNER of the speed
//    LEFT always turns the robot's NOSE to the left, also when reversing
//    every speed change is ramped (no jerks, no current spikes, less wheel slip), stopping ramps faster
//    motors get at least MIN_PWM so slow commands still move the wheels
//
//  Safety:
//    no valid line for LINK_TIMEOUT_MS (Jetson / USB / program stopped) -> STOP
//    optional emergency-stop button on pin 2 (to GND): pressed -> STOP while held
//    LED 13 on = commands arriving
// =====================================================================================================

// ---------------- PINS (L298N; TB6612FNG uses the same pins, see the README) ----------------
const uint8_t ENA  = 5;    // left motor speed  (PWM)   L298N ENA (remove the ENA jumper)   | TB6612 PWMA
const uint8_t IN1  = 7;    // left motor dir A          L298N IN1                           | TB6612 AIN1
const uint8_t IN2  = 8;    // left motor dir B          L298N IN2                           | TB6612 AIN2
const uint8_t ENB  = 6;    // right motor speed (PWM)   L298N ENB (remove the ENB jumper)   | TB6612 PWMB
const uint8_t IN3  = 9;    // right motor dir A         L298N IN3                           | TB6612 BIN1
const uint8_t IN4  = 10;   // right motor dir B         L298N IN4                           | TB6612 BIN2
const uint8_t STBY = 4;    // TB6612 STBY (kept HIGH); not used by the L298N
const uint8_t ESTOP = 2;   // optional push button to GND (normally open)
const uint8_t LED  = 13;

// ---------------- TUNING ----------------
const int  MIN_PWM          = 70;    // below this the motors only hum (set with the 'w' test: lowest that moves)
const int  SPIN_PWM         = 150;   // turning on the spot
const float ARC_INNER       = 0.35;  // inside wheel speed while curving (0 = pivot on it, 1 = straight)
const int  DEFAULT_SPEED    = 180;   // for the Serial Monitor keys
const int  ACCEL_STEP       = 6;     // PWM units per 10 ms when speeding up  (0 -> 255 in ~0.4 s)
const int  DECEL_STEP       = 15;    // ... when slowing down / stopping      (255 -> 0 in ~0.17 s)
const unsigned long LINK_TIMEOUT_MS   = 500;
const unsigned long MANUAL_TIMEOUT_MS = 2000;   // Serial Monitor keys last a bit longer
const bool INVERT_LEFT  = false;     // a wheel turns the wrong way? set true (or swap its two motor wires)
const bool INVERT_RIGHT = false;

// ---------------- STATE ----------------
char drive = 'S', steer = 'C';
int  speedCmd = 0;
float curL = 0, curR = 0;            // ramped speeds, -255..255
unsigned long lastCmd = 0, timeout = LINK_TIMEOUT_MS, lastRamp = 0, lastReport = 0;
char line[16]; uint8_t len = 0;

void setMotor(uint8_t en, uint8_t a, uint8_t b, float v, bool inv) {
  if (inv) v = -v;
  int mag = (int)(v < 0 ? -v : v);
  if (mag < 1) { digitalWrite(a, LOW); digitalWrite(b, LOW); analogWrite(en, 0); return; }   // coast
  int pwm = MIN_PWM + (long)mag * (255 - MIN_PWM) / 255;                                        // dead-band
  digitalWrite(a, v > 0 ? HIGH : LOW);
  digitalWrite(b, v > 0 ? LOW : HIGH);
  analogWrite(en, constrain(pwm, 0, 255));
}

void targets(float &tl, float &tr) {
  float b = constrain(speedCmd, 0, 255);
  if (drive == 'F' || drive == 'B') {
    float s = (drive == 'F') ? b : -b;
    if (steer == 'L')      { tl = s * ARC_INNER; tr = s; }        // nose left: left (inside) wheel slower
    else if (steer == 'R') { tl = s; tr = s * ARC_INNER; }
    else                   { tl = s; tr = s; }
    if (drive == 'B' && steer != 'C') { float t = tl; tl = tr; tr = t; }   // reversing: nose still turns the asked way
  } else {
    if (steer == 'L')      { tl = -SPIN_PWM; tr = SPIN_PWM; }     // on the spot
    else if (steer == 'R') { tl = SPIN_PWM;  tr = -SPIN_PWM; }
    else                   { tl = 0; tr = 0; }
  }
}

float ramp(float cur, float tgt) {
  bool slowing = (fabs(tgt) < fabs(cur)) || (tgt * cur < 0);
  float step = slowing ? DECEL_STEP : ACCEL_STEP;
  if (cur < tgt) return min(cur + step, tgt);
  if (cur > tgt) return max(cur - step, tgt);
  return cur;
}

void handleLine(const char *s, uint8_t n) {
  if (n == 5 && strchr("FBS", s[0]) && strchr("LRC", s[1]) && isdigit(s[2]) && isdigit(s[3]) && isdigit(s[4])) {
    drive = s[0]; steer = s[1]; speedCmd = atoi(s + 2); timeout = LINK_TIMEOUT_MS; lastCmd = millis(); return;
  }
  if (n == 1) {
    char c = s[0];
    switch (c) {                                   // MI Live's own serial letters: steering only
      case 'L': steer = 'L'; break;
      case 'R': steer = 'R'; break;
      case 'S': case 'F': steer = 'C'; break;
      case 'w': drive = 'F'; steer = 'C'; speedCmd = DEFAULT_SPEED; break;   // Serial Monitor test keys
      case 'x': drive = 'B'; steer = 'C'; speedCmd = DEFAULT_SPEED; break;
      case 'a': steer = 'L'; break;
      case 'd': steer = 'R'; break;
      case 's': drive = 'S'; steer = 'C'; break;
      default: return;
    }
    timeout = (c >= 'a') ? MANUAL_TIMEOUT_MS : LINK_TIMEOUT_MS;
    lastCmd = millis();
  }
}

void setup() {
  uint8_t outs[] = {ENA, IN1, IN2, ENB, IN3, IN4, STBY, LED};
  for (uint8_t i = 0; i < sizeof(outs); i++) { pinMode(outs[i], OUTPUT); digitalWrite(outs[i], LOW); }
  digitalWrite(STBY, HIGH);
  pinMode(ESTOP, INPUT_PULLUP);
  Serial.begin(115200);
  Serial.println(F("EEG BOT ready: <F|B|S><L|R|C><000-255>, or w/x/a/d/s"));
}

void loop() {
  while (Serial.available()) {                      // read whole lines
    char c = Serial.read();
    if (c == '\n' || c == '\r') { if (len) { line[len] = 0; handleLine(line, len); len = 0; } }
    else if (len < sizeof(line) - 1) line[len++] = c;
    else len = 0;                                   // too long: garbage, drop it
  }
  unsigned long now = millis();
  bool alive = (now - lastCmd) < timeout;
  bool estop = digitalRead(ESTOP) == LOW;
  if (!alive) { drive = 'S'; steer = 'C'; }
  digitalWrite(LED, alive ? HIGH : LOW);

  if (now - lastRamp >= 10) {                       // 100 Hz ramp
    lastRamp = now;
    float tl = 0, tr = 0;
    if (!estop) targets(tl, tr);
    if (estop) { curL = 0; curR = 0; }              // emergency stop: immediately
    else { curL = ramp(curL, tl); curR = ramp(curR, tr); }
    setMotor(ENA, IN1, IN2, curL, INVERT_LEFT);
    setMotor(ENB, IN3, IN4, curR, INVERT_RIGHT);
  }
  if (now - lastReport >= 200) {                    // status for the Jetson log, 5 per second
    lastReport = now;
    Serial.print(F("ST ")); Serial.print(drive); Serial.print(steer); Serial.print(' ');
    Serial.print((int)curL); Serial.print(' '); Serial.print((int)curR);
    Serial.println(estop ? F(" ESTOP") : (alive ? F("") : F(" NOLINK")));
  }
}
