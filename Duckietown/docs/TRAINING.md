# Training the Model

The robot is driven by a small neural network trained with **reinforcement learning (PPO)** in simulation. This page explains how we got there, how the final model works, and how to train it again.

---

## 1. How we got to PPO

We tried three approaches, in this order.

### 1.1 Rule-based avoider (October)
Fixed distance thresholds with a 3-out-of-4 vote. It worked for simple obstacles, but it isn't AI, and the course required the robot to be driven by an AI algorithm.

### 1.2 Behavior cloning (November – early December)
The idea: drive the robot by hand, record what the sensors saw and what we pressed, and train a network to copy us.

- Controls for data collection: W/S throttle and A/D steering as on/off toggles, Space to stop.
- **The first real dataset was unusable.** The model trained on it stayed at 28% accuracy. The center sensor was giving false close readings at the time, and the recorded commands didn't line up in time with the sensor values.
- We switched to generating the data in simulation with a rule-based "teacher," trained a small 16-16 MLP on it, and improved it with DAgger (letting the model drive and having the teacher correct it).
- After about an hour of hand-driving and retraining, the model copied our driving style well: with an obstacle placed in front, it mostly did what we would have done.

Its limit: a cloned driver can only be as good as the person it copies, and it has never seen what happens after a mistake.

### 1.3 PPO with a shared server brain (December)
Instead of copying us, the robot learns by trial and error in simulation: it gets points for driving forward and a big penalty for crashing. This is the course framework's own method (Stable-Baselines3 PPO) and the standard sim-to-real approach in Duckietown research.

1. A shared two-robot model was trained in the course's `pai_gym` simulator (`training/multi_car/`, 2.5 million steps).
2. When we ran the real `hardware.py` motor and filter code inside a simulation loop, that model crashed often above 0.3 m/s. The course simulator doesn't model this robot's kick-start motor ramp, its filter, or its motor dead zone.
3. We wrote a fast simulator that copies **this robot's** motor and filter code exactly, and trained the final model in it (`training/final_model/`).

---

## 2. The final model: `server/policy_final.json`

| Property | Value |
|---|---|
| Method | PPO (Stable-Baselines3) |
| Input | 9 numbers: Left/Center/Right distance × last 3 readings (newest first), each divided by 1.5 m and capped at 1 |
| Policy network | 9 → 24 → 24 → 5, tanh |
| Value network (training only) | 64 → 64 |
| Output | 1 of 5 actions (see [Hardware](HARDWARE.md#31-from-v-ω-to-wheel-speeds)) |
| Decision rate | 20 per second |
| Training length | 22 × 500,000 = 11 million steps, 64 robots in parallel |
| Learning rate | 0.001, falling linearly to 0.00005 |
| Other | γ = 0.99, entropy 0.005, batch 2048, 8 epochs per update |

The last 3 readings act as a short memory: from them the network can tell whether something is getting closer and how fast.

Weights are rounded to 2 decimals to keep the file small. Over 4,000 random inputs, the rounded model chose the same action as the full-precision one.

---

## 3. The training simulator: `training/final_model/env.c`

Written in C so that 11 million steps take roughly 10–20 minutes on two CPU cores.

**The world:** a 2 × 2 m walled arena with 0–5 obstacles (boxes and cylinders, 4–11 cm). A quarter of them move and bounce off the walls.

**The sensors:** each ToF is modelled as a 5-ray cone. Noise, dropouts and phantom low readings are added, and then **the exact same filter as `hardware.py`** cleans them (below 50 mm rule, 2 m limit, median of 3).

**The motors:** commands go through **the exact same math as `hardware.py`**: wheel-speed ratio, 0.50 → 0.35 kick-start ramp on the left, 0.30 on the right, 0.75 cap. The 7 cm forward-blocking rule from `car_client.py` is also applied.

**Domain randomization.** Every episode draws new values for:

| What | Range | Why |
|---|---|---|
| Top speed at normal power | 0.10 – 0.50 m/s | Batteries run down, floors differ |
| Motor dead zone | 0.05 – 0.22 PWM | TT motors don't move below a threshold |
| Each motor's strength | ±13% | Motors aren't identical |
| Robot radius | 9 – 14 cm | Collision margin |
| Sensor position (forward) | 4 – 11 cm | Mounting differences |
| Side sensor angle | 20° – 46° | Mounting differences |
| Sensor offset | ±2 cm | Calibration error |
| Sensor dropout rate | 0 – 4% | Loose wiring |
| Command delay | 1 – 4 steps (50–200 ms) | Wi-Fi latency |

**Reward:** distance driven forward (turning in place earns nothing), and **−10 for a crash**. An episode ends on a crash or after 1,000 steps (50 s).

---

## 4. Results

Measured in simulation, with the real `hardware.py` motor and filter code in the loop:

| Robot speed | Earlier 2.5M shared model | Final model |
|---|---|---|
| 0.2 m/s | 0 collisions/min | 0 collisions/min |
| 0.3 m/s | 2.6 | 0 |
| 0.4 m/s | 5.1 | 0.1 |

The final model was also tested with the real `brain_server.py` and `car_client.py` running together in real time against a simulated robot, including a sensor freezing mid-drive and the server being killed abruptly. In both cases the robot stopped.

---

## 5. Training data

There is **no separate training dataset file**, and this is expected for PPO. The simulator generates experience on the fly, the model learns from it and throws it away. What you need to reproduce the model is in the repository: the simulator (`env.c`) and the training script (`train.py`).

The real-world data is the server's telemetry log (`server/logs/*.jsonl`, see [Server](SERVER.md#7-logs)). The earlier multi-robot training's progress is in `training/multi_car/train_log.csv` (steps, average lifetime, crash rate and crash type every 10,000 steps).

---

## 6. Calibration

- **Robot side:** the motor balancing values and the sensor filter settings in `hardware.py` are the robot's calibration. How they were found is explained in [Hardware](HARDWARE.md).
- **Simulator side:** `design/calibration.json` holds the measured values the course simulator should use (motor difference, latency, sensor offset, noise, dropout, robot radius). It is still at its **nominal** defaults because no ruler or speed measurements were made. Instead of calibrating to one measured value, the final model was trained across a wide range of each (domain randomization above), so it doesn't depend on exact numbers.

---

## 7. How to train again

Inside this repository's `.venv` (needs `stable-baselines3`, `gymnasium`, `torch`):

```bash
cd training/final_model
gcc -O3 -march=native -shared -fPIC env.c -o env.so -lm
SCALE=0.1 python train.py 1     # quick check, ~50,000 steps
python train.py 22              # full training, 11 million steps
```

Every 500,000 steps it prints the crash rate and saves a checkpoint. At the end it writes `policy_new.json`. To use it, copy it to the server:

```bash
scp policy_new.json pi@<server_ip>:~/Advanced-AI/Duckietown/server/policy_final.json
```

The running server picks up the new model within 2 seconds.

The earlier pipelines are still available: `training/train_and_export.sh` (course simulator, single robot) and `training/multi_car/train_multi.py` (two robots sharing one brain, with `watch_multi.py` to watch training live).
