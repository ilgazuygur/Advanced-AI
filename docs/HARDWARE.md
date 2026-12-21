# Hardware: Motors, Sensors, Wiring

All hardware code is in [`robot/hardware.py`](../robot/hardware.py). The robot never decides where to go. This file only turns the server's `(v, ω)` command into motor power and turns raw sensor readings into clean distances.

---

## 1. Parts

| Part | Purpose |
|---|---|
| Raspberry Pi 4 | Runs `car_client.py` |
| 3x VL53L0X time-of-flight sensors | Left / Center / Right distance |
| MPU-6050 | Gyro (turn rate and yaw) |
| L298N dual H-bridge | Drives both motors |
| 2x yellow TT gear motors | Wheels (no encoders) |
| Two separate batteries | One for the motors, one for the Pi |
| Laser-cut chassis (xTool) | Body and sensor mounts |
| Breadboard + jumper wires | Shared VIN/GND line for the sensors |

**Robot size:** 21 cm long, 9.5 cm wide. **Distance between the wheels:** 13 cm (`WHEEL_SEPARATION = 0.13`).

> [Image: Robot from the top, with parts labeled]
> [Image: Breadboard and wiring close-up]

---

## 2. Pin map

| Connection | GPIO | Notes |
|---|---|---|
| Left motor | forward 19, backward 13, enable (PWM) 18 | L298N channel A |
| Right motor | forward 5, backward 6, enable (PWM) 12 | L298N channel B |
| ToF XSHUT Left / Center / Right | 4 / 17 / 27 | Each sensor is switched on one by one at startup |
| ToF I2C addresses | 0x30 / 0x31 / 0x32 | Assigned by software at startup |
| MPU-6050 | I2C 0x68 | Same I2C bus as the ToF sensors |
| I2C bus | SDA GPIO2, SCL GPIO3 | Bus 1 |

**Power:** The motors and the Pi run on **separate batteries**. When they shared one weak battery, the motors stuttered, one wheel wouldn't start and the Pi rebooted. The L298N ground must still be connected to the Pi's ground.

**Sensor power:** All three ToF sensors share one VIN/GND line on the breadboard. This line was the cause of the sensor dropouts (see [Problems](TESTING_AND_PROBLEMS.md)), so it has to be firmly seated and strain-relieved.

---

## 3. Motors

### 3.1 From `(v, ω)` to wheel speeds

The server sends a forward speed `v` (m/s) and a turn rate `ω` (rad/s, positive = left). Standard differential-drive math turns them into wheel speeds:

```
left  = v − ω · 0.13 / 2
right = v + ω · 0.13 / 2
```

The model only ever sends 5 commands:

| Action | v (m/s) | ω (rad/s) |
|---|---|---|
| Forward | 0.20 | 0 |
| Curve left | 0.12 | +1.5 |
| Curve right | 0.12 | −1.5 |
| Turn left in place | 0 | +2.5 |
| Turn right in place | 0 | −2.5 |

### 3.2 From wheel speed to motor power

The TT motors have no encoders, so we can't measure wheel speed. Instead, each wheel speed is turned into a multiple of a **tested normal power** (`teker_orani`):

- Below 0.05 m/s (`MIN_HIZ`) → the wheel stops.
- Otherwise → `max(1, |speed| / 0.20)` times the normal power, with the sign giving the direction.

This means a wheel never runs below its normal power. TT motors don't turn at all below a certain PWM, so lower values would only make the motor hum without moving.

### 3.3 Balancing the two motors

The two motors aren't equally strong: one is much stronger than the other. Instead of replacing hardware, we balanced them in software. The values were found with a gyro-based forward/backward test (driving straight and watching how fast the robot drifts sideways):

| Setting | Value | Meaning |
|---|---|---|
| `SOL_BAS` | 0.50 | Left motor's kick-start power |
| `SOL_GUC` | 0.35 | Left motor's normal power |
| `RAMPA` | 0.3 s | Time for the left motor to go from 0.50 down to 0.35 |
| `SAG_GUC` | 0.30 | Right motor's normal power (no kick-start needed) |
| `DURMA_SURESI` | 0.15 s | If the left motor was stopped at least this long, the next start gets a kick again |
| `MAX_DUTY` | 0.75 | No motor ever goes above this |

The weaker motor needs extra power to **start**, but once it's turning it would overtake the other one at the same power. The kick-start ramp solves both problems. A direction change also triggers a new kick.

### 3.4 What each action does to the wheels

Putting 3.1 – 3.3 together (left power shown as kick-start → normal):

| Action | Left wheel speed | Right wheel speed | Left power | Right power | What the robot does |
|---|---|---|---|---|---|
| Forward | 0.20 m/s | 0.20 m/s | 0.50 → 0.35 | 0.30 | Drives straight |
| Curve left | 0.02 m/s (below 0.05 → stop) | 0.22 m/s | 0 | 0.33 | Pivots forward around the left wheel |
| Curve right | 0.22 m/s | 0.02 m/s (→ stop) | 0.54 → 0.38 | 0 | Pivots forward around the right wheel |
| Turn left in place | −0.16 m/s | +0.16 m/s | −0.50 → −0.35 | +0.30 | Spins left |
| Turn right in place | +0.16 m/s | −0.16 m/s | +0.50 → +0.35 | −0.30 | Spins right |

Because the inner wheel falls below `MIN_HIZ`, the "curve" actions are really forward pivots on one wheel. That's sharper than a true curve, which helps on a small field.

> These values belong to one specific set of motors. A different robot must be re-tuned: change the four values at the top of `hardware.py`.

---

## 4. ToF distance sensors (VL53L0X)

### 4.1 Startup and addressing

All three sensors have the same default I2C address (0x29), so they can't be switched on together. At startup:

1. All XSHUT pins are pulled low (all sensors off).
2. For each sensor in turn: XSHUT high → wait 0.1 s → open it at 0x29 → change its address to 0x30 / 0x31 / 0x32 → start continuous measuring.
3. Each sensor gets up to 3 attempts. The screen shows `ToF sol: hazir` (ready) or `BASLAMADI` (didn't start) with the error.

Each read has a **0.15 s timeout** (`TOF_TIMEOUT`). Without it, a frozen sensor would freeze the whole program, and the motors would keep running with the last command.

### 4.2 Filter

Raw VL53L0X readings had two problems on this robot: phantom close readings (the center sensor showed 20–40 mm in open space) and occasional invalid values (8190 or 0). Each sensor has its own filter (`Filtre`):

| Raw reading | What the filter does |
|---|---|
| No answer (timeout or I2C error) | Counted as an error. After 3 errors in a row, the sensor's history is cleared |
| Below 50 mm (`MIN_MM`) | Suspicious. Only after **3 in a row** is it accepted: as "close" (50 mm) if the previous filtered value was ≤ 120 mm (`YAKIN_MM`), otherwise as "empty" (4 m) |
| 50 mm – 2 m | Valid |
| Above 2 m (`TOF_LIMIT`) | Counted as "empty" (4 m) |

The output is the **median of the last 3 accepted readings**.

**Example 1: noise in open space** (raw mm → filtered mm)

| Raw | 400 | 380 | *timeout* | 30 | 30 | 30 | 250 | 8190 | 260 |
|---|---|---|---|---|---|---|---|---|---|
| Filtered | 400 | 390 | 390 | 390 | 390 | **4000** | 2125 | 4000 | 260 |

One timeout and two 30 mm phantoms are ignored. The third 30 mm in a row is accepted as "empty" because the last real value was far away. 8190 (sensor's "invalid") becomes "empty".

**Example 2: an obstacle getting closer** (2 cm per reading)

| Raw | 150 | 130 | 110 | 90 | 70 | 50 | 45 | 40 | 35 | 30 |
|---|---|---|---|---|---|---|---|---|---|---|
| Filtered | 150 | 140 | 130 | 110 | 90 | 70 | 70 | 70 | **50** | 50 |

The median lags about one reading behind. Readings under 50 mm are held at the last valid value until three arrive in a row. Once the object is closer than 50 mm, the robot knows it's really close because the previous value was already under 120 mm.

**Known limitation:** if an object appears suddenly within 5 cm (for example a hand pushed in from the side), the previous value is still "far," so the filter treats it as a phantom and reports "empty." On the field this doesn't happen at driving speed, since obstacles come closer gradually. The side sensors and the 7 cm forward stop still use the same filtered values, so the robot relies on seeing obstacles before they're that close. The idea behind the "previous value" rule: a real object comes closer gradually (400 → 200 → 100 → 40 mm), while a phantom reading jumps straight from "empty" to 30 mm.

### 4.3 When a sensor fails

If any sensor has no valid value, the robot treats itself as unsafe (`saglam = False`):

1. The motors stop immediately and stay stopped, whatever the server sends.
2. A sensor that failed 3 times in a row is restarted through its XSHUT pin, at most once per second (`TEKRAR_SURE`).
3. The screen shows `sol sensoru sustu, araba durdu, yeniden deniyorum` (left sensor went silent, car stopped, retrying).
4. As soon as all three sensors give values again, driving continues.

### 4.4 Calibration

We didn't make a ruler calibration table. At 10–20 cm the readings were accurate enough for obstacle avoidance, so the filter settings above act as the robot's sensor calibration. The simulator's nominal calibration values are in `design/calibration.json` (see [Training](TRAINING.md#calibration)).

---

## 5. Gyro (MPU-6050)

- At startup, register 0x6B is set to 0 to wake the chip, and the gyro range is set to ±250 °/s (131 LSB per °/s).
- **The robot must stand still for the first second.** During that second, the gyro's zero offset is measured on all three axes and subtracted from every later reading.
- Yaw (heading in degrees) is calculated by adding up the z-axis turn rate over time.
- The turn rate and yaw are sent to the server with every message. The current model doesn't use them yet, but they're the basis for mapping later.
- If the MPU-6050 isn't found, the robot prints a warning and keeps driving without a gyro.

`robot/imu_test.py` tests the gyro on its own.

---

## 6. Shutting down safely

`hardware.py` turns SIGHUP (SSH closed) and SIGTERM (program killed) into a normal exit, so the `finally` block always stops the motors and switches the sensors off. To shut down the Pi itself: `sudo shutdown now`, then wait for the green LED to stop blinking before removing power.
