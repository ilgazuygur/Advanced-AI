# Duckietown Robot: Server-Driven Obstacle Avoidance with a Learned Policy

**Course:** Advanced AI Concepts, Hisar School (instructor: Sedat Yalçın)
**Project owners:** Doruk Ersoy, Ilgaz Uygur
**Timeline:** September – December 2026
**Status:** Working. The robot is driven by the server with a trained PPO model and avoids obstacles on the field.

> [Image: The robot on the field]

---

## Repository layout

| Path | What it is |
|---|---|
| `robot/hardware.py` | Everything that touches the robot's hardware: motors, ToF sensors, gyro, sensor filter, safety stops |
| `robot/car_client.py` | Runs on the robot. Sends sensor readings to the server and applies the commands it receives |
| `robot/imu_test.py` | Stand-alone MPU-6050 test |
| `server/brain_server.py` | Runs on the server. The shared "brain" that drives every robot |
| `server/policy_final.json` | **The final trained model** (PPO, 24-24 neurons) |
| `server/policy_latest.json` | Earlier shared model (500k steps), kept for comparison |
| `server/fleet.json` | Robot names, IPs and ports on the school network |
| `server/fleet_sim.json` | Same, for testing on a laptop with simulated robots |
| `training/final_model/` | Simulator (`env.c`) and training script (`train.py`) that produced `policy_final.json` |
| `training/multi_car/` | Earlier two-robot training (shared policy, NPC robots), training log and checkpoint |
| `training/train_and_export.sh` | Training through the course's `pai_gym` simulator |
| `design/calibration.json` | Simulator calibration file (see [Calibration](docs/TRAINING.md#6-calibration)) |
| `pai_robot/`, `pai_gym/` | The course's robot interface and simulator, which the server and training code build on |

Detailed documentation:

1. [Architecture: components, control cycle, timing, states, failure modes, design decisions](docs/ARCHITECTURE.md)
2. [Hardware: motors, sensors, wiring](docs/HARDWARE.md)
3. [Server, protocol and safety](docs/SERVER.md)
4. [Training the model](docs/TRAINING.md)
5. [Testing, problems and fixes](docs/TESTING_AND_PROBLEMS.md)

---

## 1. Goal

We set out to build a camera-less, Duckietown-style robot car that drives on a field and avoids obstacles using only distance sensors. The course's requirements were:

- The robots share a common "brain." Decisions are made by a separate **server** device, not by the robot itself (similar to FRC's FMS).
- The server is a standalone device, not a laptop.
- The robot is driven by an **AI algorithm**, not by hand-written rules.
- Long-term: the robot has a target location, maps the field as it drives, and remembers corridors that led the wrong way.

This repository covers the first major milestone: **the robot is driven by the server using a trained model and avoids obstacles.**

---

## 2. System architecture

*Full details (control cycle, timing, state diagrams, failure modes, design decisions): [Architecture](docs/ARCHITECTURE.md).*

The robot makes no decisions. It reads its sensors, sends the readings to the server, and executes the command it receives.

```
┌──────────────────── ROBOT (Raspberry Pi 4) ───────────────────┐
│ 3x VL53L0X ToF  →  filter (median)  →  car_client.py          │
│ MPU-6050 gyro                            │   ▲                │
│ L298N + 2 TT motors  ←  hardware.py  ←───┘   │                │
└──────────────────────────────────────────────┼────────────────┘
       3 distances + gyro, 20 times/s (UDP 5005)│  drive command (v, ω)
                                               ▼
┌──────────────────── SERVER (Raspberry Pi 4) ──────────────────┐
│ brain_server.py  →  --mode rule           (hand-written rules)│
│                  →  --policy policy_final.json  (PPO model)   │
│                  →  logs/*.jsonl          (all telemetry)     │
└───────────────────────────────────────────────────────────────┘
```

Every robot listed in `fleet.json` is driven by the same model. Each robot keeps only its own short memory (its last 3 readings).

**Safety rules:**
- No command for **0.5 s** (server stopped or Wi-Fi lost) → the robot stops.
- Center sensor closer than **7 cm** → forward commands are blocked, turning is still allowed.
- A sensor stops answering → motors stop and that sensor is restarted once per second.
- SSH session drops or the program is closed (SIGHUP/SIGTERM) → motors stop.

> [Image: Architecture diagram]

---

## 3. What we did

| When | Stage | What happened |
|---|---|---|
| September | Line following | Set up the Pi, wrote motor and sensor tests and an IR line follower. Looked into MQTT when the shared-brain requirement came in |
| October | Building and remote driving | Built the chassis on the laser cutter, set up the server Pi and its HisarField hotspot, drove the robot from the server with WASD over UDP, fixed swapped and reversed wheels in the pin map |
| October | Rule-based avoidance | The IR module never worked, so we moved to 3 ToF sensors and a rule-based avoider. Fixed reboots and stuttering with separate batteries |
| November | Sensors and behavior cloning | Traced ToF failures to wiring, logged hand-driving data, found the first dataset unusable, trained a cloned driver on simulated data |
| Early December | Behavior cloning works | After about an hour of hand-driving and retraining, the robot copied our driving style. Balanced the motors in software |
| December | Server architecture and PPO | Moved all decisions to the server, adapted `hardware.py` (filter, timeouts, stop on sensor failure), trained the shared PPO model, then the final model in our own simulator |
| December 21 | Fully working | Fixed the sensors' shared power wiring, passed the tap/wiggle cable test, drove the robot from the server with the final model |

The full story of each problem and fix is in [Testing, problems and fixes](docs/TESTING_AND_PROBLEMS.md).

---

## 4. Tools and materials

| Category | What we used |
|---|---|
| Computers | 2x Raspberry Pi 4 (robot and server), laptops for SSH and training |
| Sensors | 3x VL53L0X ToF, MPU-6050 gyro |
| Actuators | L298N motor driver, 2x TT gear motors |
| Power | Separate batteries for motors and Pi |
| Fabrication | xTool laser cutter (chassis and mounts), breadboard, jumper wires |
| Robot software | Python, gpiozero, adafruit-circuitpython-vl53l0x, smbus2 |
| Server software | Python, numpy, UDP sockets |
| Training | Stable-Baselines3 (PPO), Gymnasium, PyTorch, C simulator, the course's `pai_gym` |
| Debugging | SSH, `i2cdetect`, `pinctrl`, `nmap`, our own sensor and cable test scripts |

---

## 5. Setup

Clone this repository to `~/physical-ai` on the server Pi and on every robot.

**Robot** (Raspberry Pi 4, I2C enabled with `sudo raspi-config`):
```bash
python3 -m venv ~/carenv
~/carenv/bin/pip install gpiozero lgpio adafruit-blinka adafruit-circuitpython-vl53l0x smbus2
```

**Server** (Raspberry Pi 4): only numpy is needed, the model runs without PyTorch.
```bash
sudo apt install -y python3-numpy
```
Then put each robot's name and IP in `server/fleet.json`.

**Training** (laptop):
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r pai_gym/requirements.txt stable-baselines3
```

---

## 6. How to run

The robot, the server and the laptop must be on the same network. **For the first test, keep the wheels off the ground.**

**On the robot:**
```bash
ssh pi@<robot_ip>
cd ~/physical-ai/robot && ~/carenv/bin/python car_client.py --name <robot_name>
```
The robot prints `sunucu bekleniyor` (waiting for server). `<robot_name>` must match a name in `server/fleet.json`.

**On the server:**
```bash
ssh pi@<server_ip>
cd ~/physical-ai/server
python3 brain_server.py --repo ~/physical-ai --only <robot_name> --policy policy_final.json
```
- Use `--mode rule` instead of `--policy ...` for a safe rule-based test.
- Leave out `--only` to drive every robot in `fleet.json`.
- **Ctrl+C on the server stops every robot.**
- `CEVRIMDISI` (offline) on the server screen means the robot program isn't running or its IP changed.

**Testing on a laptop without hardware:**
```bash
cd robot && python car_client.py --name sim1 --sim --repo .. --port 5101
cd server && python brain_server.py --repo .. --fleet fleet_sim.json --only sim1 --policy policy_final.json
```

**Recommended order on a new day:** sensor test → cable test → rule mode with wheels in the air → rule mode on the ground → model. Details in [Testing](docs/TESTING_AND_PROBLEMS.md).

---

## 7. Result

The robot is driven by the server with `policy_final.json`. The sensors no longer drop out while the motors are running, and the robot sees obstacles and changes direction. If the server shuts down or a sensor stops answering, the robot stops on its own.

| Robot speed | Earlier model | Final model |
|---|---|---|
| 0.2 m/s | 0 collisions/min | 0 collisions/min |
| 0.3 m/s | 2.6 | 0 |
| 0.4 m/s | 5.1 | 0.1 |

*(Measured in simulation with the real `hardware.py` motor and filter code in the loop.)*

> [Video: The robot avoiding obstacles on the field]
> [Image: Server screen while driving]

---

## 8. Data that lives on the devices

Some data is produced on the robots and the server and is not in this repository:

- **Server telemetry:** every run of `brain_server.py` writes all sensor readings and commands to `server/logs/<date>.jsonl` on the server. This is the real-world driving data.
- **Hand-driving data:** CSV files from the behavior-cloning stage, in `~/veri` on the robot. This data turned out to be unusable for training (see [Problems](docs/TESTING_AND_PROBLEMS.md)).

To copy them to a laptop:
```bash
scp -r pi@<server_ip>:~/physical-ai/server/logs ./server_logs
scp -r pi@<robot_ip>:~/veri ./hand_driving_data
```

---

## 9. Next steps

- **Driving to a target.** How the robot knows where the target is remains an open design question.
- **Mapping the field** and remembering wrong corridors. The gyro's yaw is already sent to the server and will be useful here.
- **Real calibration measurements** (sensor distances with a ruler, motor speeds) to replace the nominal values in `design/calibration.json`.

---

## Credits

`pai_robot/` and `pai_gym/` come from the course's [physical-ai](https://github.com/yalcins/physical-ai) framework by Sedat Yalçın (`pai_gym` includes simulator options added for this project). Server/robot architecture adapted from [dorukersoy09/SelfDriving-car](https://github.com/dorukersoy09/SelfDriving-car).
