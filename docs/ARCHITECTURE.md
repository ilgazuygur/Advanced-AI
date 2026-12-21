# Architecture

This page explains how the whole system is put together: which parts exist, what each one is responsible for, how data moves between them, how timing works, what happens when something fails, and why we designed it this way.

---

## 1. Design principles

**1. The brain is separate from the body.**
Robots only sense and act. Every decision is made by one server. This was the course requirement ("the robots share a common brain"), and it also has practical benefits:
- A new model is copied to **one** device, not to every robot.
- All robots' data ends up in **one** log on the server.
- The robots can stay simple and cheap. The server can be upgraded without touching them.
- Later features like mapping and coordination between robots need one place that sees everything.

**2. The same code runs in simulation and on the real robot.**
The server can't tell a real robot from a simulated one: both speak the same UDP protocol. The training simulator copies the robot's motor and filter code line by line. This keeps the gap between simulation and reality as small as possible.

**3. Safety doesn't depend on the network.**
Every safety rule that matters is enforced **on the robot**, so it keeps working when the Wi-Fi or the server fails. The server can only ask the robot to move. The robot decides whether it's safe to obey.

**4. Fail stopped.**
When anything is unknown (no command, missing sensor reading, program closing), the answer is always "motors off."

---

## 2. Components

```mermaid
flowchart LR
    subgraph ROBOT["Robot (Raspberry Pi 4)"]
        direction TB
        TOF["3x VL53L0X ToF"] --> HW["hardware.py<br/>ToFArray + Filtre"]
        IMU["MPU-6050"] --> HW2["hardware.py<br/>MPU6050"]
        HW --> CC["car_client.py<br/>20 Hz loop"]
        HW2 --> CC
        CC --> SAFE["safety + watchdog"]
        SAFE --> MOT["hardware.py<br/>Motors"]
        MOT --> L298["L298N → 2 TT motors"]
    end
    subgraph SERVER["Server (Raspberry Pi 4)"]
        direction TB
        BS["brain_server.py<br/>20 Hz loop"] --> BR["Brain<br/>(policy_final.json)"]
        BS --> RULE["rule_command"]
        BS --> NPC["Wanderer (NPC)"]
        BS --> LOG["logs/*.jsonl"]
        FL["fleet.json"] --> BS
    end
    CC -- "telemetry: distances, gyro, yaw" --> BS
    BS -- "drive v, ω / stop / mode" --> CC
```

| Component | File | Runs on | Responsibility |
|---|---|---|---|
| `CarHardware` | `robot/hardware.py` | Robot | Single entry point to all hardware |
| `Motors` | `robot/hardware.py` | Robot | `(v, ω)` → wheel power, motor balancing, kick-start ramp, power cap |
| `ToFArray` | `robot/hardware.py` | Robot | Sensor startup and addressing, reading with timeout, restart on failure |
| `Filtre` | `robot/hardware.py` | Robot | Cleaning one sensor's readings (phantom filter, range limit, median) |
| `MPU6050` | `robot/hardware.py` | Robot | Wake-up, zero-offset calibration, turn rate, yaw |
| `SimHardware` | `robot/hardware.py` | Laptop | Fake robot in the 2D simulator, same interface as `CarHardware` |
| `car_client.run` | `robot/car_client.py` | Robot | Main loop: receive commands, read sensors, apply safety, drive, send telemetry |
| `brain_server.main` | `server/brain_server.py` | Server | Main loop: read telemetry from every robot, decide, send commands, log |
| `Brain` | `server/brain_server.py` | Server | Loads the model, reloads it when the file changes, gives each robot its own driver |
| `Policy` | `pai_robot/policy.py` | Server | Runs the neural network with numpy (no PyTorch needed) |
| `UdpRobot` | `pai_robot/udp.py` | Server | One robot's UDP connection as seen from the server |
| `Wanderer` | `server/brain_server.py` | Server | Random-wandering driver for NPC robots |

---

## 3. One control cycle, step by step

Both the robot and the server run their own loop at **20 Hz (every 50 ms)**. The loops aren't synchronized. Each one simply uses the newest message it has.

### On the robot (`car_client.run`)

1. **Receive.** Read every UDP packet waiting in the socket. Only the newest `drive` command is kept. Remember the server's address from whoever sent it.
2. **Sense.** `hardware.read_ranges()` reads the three ToF sensors (each with a 0.15 s timeout) and passes each reading through its filter. `read_gyro()` reads the MPU-6050 and updates yaw.
3. **Decide what to obey.**
   - Mode `random` → wander on its own (only used without a server).
   - No command for more than 0.5 s → `(0, 0)`, the watchdog.
   - Otherwise → the server's latest command.
4. **Safety.** If the center sensor sees something closer than 7 cm, forward speed is set to 0 (turning is still allowed).
5. **Drive.** `hardware.drive(v, ω)`. If any sensor is unknown, `CarHardware` refuses and stops the motors instead.
6. **Report.** Send telemetry to the server: `{"name", "r", "g", "yaw", "mode", "t"}`.
7. **Wait** until the next 50 ms tick.

### On the server (`brain_server.main`)

1. Every 2 s: check whether the model file changed. If it did, load it and give every robot a fresh driver.
2. For each robot in `fleet.json`:
   1. Read every UDP packet from it and keep the newest telemetry.
   2. Nothing for 0.5 s → mark it **offline**, send `drive(0, 0)`, clear its model memory, move to the next robot.
   3. Make sure the robot is in `remote` mode.
   4. Choose a command: model (learner), rule (no model or `--mode rule`) or wanderer (NPC).
   5. Send `drive(v, ω)`.
   6. If the telemetry was new, write one log line.
3. Once a second: print a status line per robot.
4. Wait until the next 50 ms tick.

### How the model decides (`Policy.act`)

1. Take the 3 filtered distances in metres.
2. Put them at the front of this robot's memory and keep only the last 3 readings. On the very first call, the first reading fills all three slots.
3. Join them into 9 numbers (newest first), divide by 1.5 m, and clip to 0–1. Anything farther than 1.5 m looks the same to the model.
4. Run the network: `9 → 24 (tanh) → 24 (tanh) → 5`.
5. Pick the action with the highest score (argmax) and turn it into `(v, ω)` from the action table.

This takes well under a millisecond on a Raspberry Pi 4.

---

## 4. Timing and latency

From the moment a sensor sees an obstacle until the wheels react:

| Stage | Time |
|---|---|
| Sensor measurement (continuous mode, newest value) | up to ~33 ms |
| Robot waits for its next tick and sends telemetry | 0 – 50 ms |
| Wi-Fi to server | a few ms (more when the signal is weak) |
| Server waits for its next tick, runs the model, sends command | 0 – 50 ms |
| Wi-Fi back to robot | a few ms |
| Robot waits for its next tick and applies the command | 0 – 50 ms |
| **Total** | **roughly 50 – 200 ms** |

At 0.2 m/s the robot moves 1–4 cm in that time. This is why:
- the model was trained with a random **1–4 step (50–200 ms) command delay**, so it learned to react early,
- the robot itself enforces the 7 cm forward stop, which has no network delay at all,
- the model sees the **last 3 readings**, so it can tell how fast something is approaching.

---

## 5. Startup and connection

The order in which the robot and the server are started doesn't matter.

```mermaid
sequenceDiagram
    participant R as Robot (car_client.py)
    participant S as Server (brain_server.py)
    Note over R: Starts, listens on UDP 5005,<br/>"sunucu bekleniyor"
    Note over S: Starts, reads fleet.json,<br/>loads policy_final.json
    S->>R: {"cmd":"mode","mode":"remote"}
    Note over R: Learns the server's address
    loop every 50 ms
        R->>S: {"name","r":[L,C,R],"g","yaw","mode","t"}
        S->>R: {"cmd":"drive","v":0.2,"w":0.0}
    end
    Note over S: Ctrl+C
    S->>R: {"cmd":"stop"} ×3
    Note over R: Stops. Would also stop after 0.5 s<br/>without commands (watchdog)
```

If the server starts first, it marks the robot offline and keeps sending `drive(0, 0)`. As soon as the robot program starts, the first of those packets tells the robot where the server is, and telemetry starts flowing.

---

## 6. States

### Robot

```mermaid
stateDiagram-v2
    [*] --> Waiting: start
    Waiting --> Driving: first command from server
    Driving --> Stopped: no command for 0.5 s
    Stopped --> Driving: commands resume
    Driving --> SensorFault: a sensor gives no value
    SensorFault --> Driving: all 3 sensors answer again
    Driving --> [*]: Ctrl+C / SSH closed / SIGTERM → motors off
```

In **SensorFault**, the motors stay off whatever the server sends, and the failed sensor is restarted through its XSHUT pin at most once per second.

### One ToF sensor

```mermaid
stateDiagram-v2
    [*] --> Off: XSHUT low
    Off --> Ready: XSHUT high, address set (up to 3 tries)
    Ready --> Ready: valid reading
    Ready --> Failing: no answer within 0.15 s
    Failing --> Ready: answers again
    Failing --> Restarting: 3 errors in a row, ≥1 s since last try
    Restarting --> Ready: restart succeeds
    Restarting --> Failing: restart fails
```

### Server's view of a robot

| State | When | What the server does |
|---|---|---|
| Online | Telemetry in the last 0.5 s | Decides and sends commands, logs |
| Offline (`CEVRIMDISI`) | No telemetry for 0.5 s | Sends `drive(0, 0)`, clears that robot's model memory |

---

## 7. Failure modes

| Failure | Detected by | Reaction | Time to stop |
|---|---|---|---|
| Server program crashes | Robot watchdog | Robot stops | ≤ 0.5 s |
| Server Pi loses power | Robot watchdog | Robot stops | ≤ 0.5 s |
| Wi-Fi drops | Robot watchdog | Robot stops | ≤ 0.5 s |
| Robot program crashes | Server (no telemetry) | Marked offline. Motors stop because `finally` runs on normal exceptions | Immediate |
| SSH to the robot closes | SIGHUP handler | Clean exit, motors off | Immediate |
| One sensor loses power | Read timeout | Motors off, sensor restarted | ≤ 0.15 s per read |
| Phantom close reading | Filter | Ignored unless 3 in a row and the object was already close | — |
| Object very close in front | Robot safety rule | Forward blocked | Next tick (≤ 50 ms) |
| Broken model file copied to server | `Brain.reload` | Rejected, old model keeps running | — |
| Gyro missing | `CarHardware` startup | Warning, robot drives without gyro | — |
| Robot's IP changes | Server shows offline | Update `fleet.json` (manual) | — |

What the system **doesn't** handle: a dead motor battery (the robot gets slower and the model adapts only within the speed range it was trained on), driving off a field without walls, and obstacles below the sensors' height.

---

## 8. Network

```
         School Wi-Fi access point   (or the server Pi's own HisarField hotspot)
          ┌──────────┼─────────────┐
          │          │             │
     Server Pi    Robot(s)      Laptop
     UDP: sends   UDP 5005      SSH into both,
     from a       (listens)     training, nmap
     random port
```

- **Transport:** UDP, one JSON object per datagram. UDP was chosen over TCP or MQTT because only the newest message matters: a late command is worse than a lost one, and UDP never blocks waiting for a retransmission.
- **Ports:** every robot listens on UDP 5005 (configurable in `fleet.json`). The server sends from a random port, and the robot replies to whichever address last sent it a command.
- **Message sizes:** about 120 bytes of telemetry and 40 bytes per command, 20 times a second in each direction: under 4 KB/s per robot.
- **No security:** any device on the network could send commands to the robots. This is acceptable on a closed school network for a class project, but it's the first thing to fix before any wider use.

---

## 9. Configuration

| What | Where | Example |
|---|---|---|
| Which robots exist, their IPs and roles | `server/fleet.json` | `{"name": "...", "role": "learner", "host": "10.0.104.29"}` |
| Which model drives | `--policy` argument | `--policy policy_final.json` |
| Rule mode instead of model | `--mode rule` | |
| Only some robots | `--only <name> ...` | |
| Control loop rate | `--hz` (default 20, the rate the model was trained at) | |
| Motor balance and power | top of `robot/hardware.py` | `SOL_BAS`, `SOL_GUC`, `SAG_GUC`, `MAX_DUTY` |
| Sensor filter | top of `robot/hardware.py` | `MIN_MM`, `YAKIN_MM`, `TOF_LIMIT`, `PENCERE` |
| Safety distance and watchdog | top of `robot/car_client.py` | `SAFETY_STOP = 0.07`, `WATCHDOG_S = 0.5` |
| Pins and I2C addresses | top of `robot/hardware.py` | `LEFT_MOTOR`, `XSHUT_PINS`, `TOF_ADDRESSES` |

---

## 10. From simulation to the real robot

```mermaid
flowchart LR
    A["env.c<br/>(copies hardware.py's<br/>motor + filter code)"] --> B["train.py<br/>PPO, 11M steps,<br/>domain randomization"]
    B --> C["policy_new.json"]
    C --> D["Test in simulation with<br/>real hardware.py, brain_server.py<br/>and car_client.py in the loop"]
    D --> E["Copy to server as<br/>policy_final.json"]
    E --> F["Hot reload<br/>(within 2 s)"]
    F --> G["Wheels in the air →<br/>on the ground"]
```

The model never sees raw sensor values: both in simulation and on the robot it gets readings that went through the **same filter**. Its commands go through the **same motor math**. Everything we couldn't measure exactly (motor speed, dead zone, sensor angle, latency, noise) was randomized during training, so the real robot is just one more variation the model has already seen.

---

## 11. Design decisions

| Decision | Alternatives we considered | Why we chose this |
|---|---|---|
| ToF distance sensors | IR line sensors (original plan) | The IR module never produced readings, and IR reflectance can't tell a yellow line from a white one |
| No camera | Camera + vision (original Duckietown) | Course requirement: cheap, camera-less robots |
| Decisions on the server | Each robot runs its own model | Course requirement, one place to update the model and collect data |
| UDP + JSON | MQTT broker, TCP | Lowest latency, only the newest message matters, same protocol as the course framework |
| Python + numpy for the model | PyTorch on the server | The network is tiny, numpy is enough and installs easily on a Pi |
| PPO in simulation | Rule-based avoider, behavior cloning from hand driving | Rules aren't AI. Behavior cloning was limited by our own driving and the first real dataset was unusable |
| Own fast simulator for the final model | The course's `pai_gym` simulator | `pai_gym` doesn't model this robot's motor ramp, filter and dead zone, and the earlier model crashed at higher speeds because of it |
| Motor balancing in software | Replacing motors | Faster, and the values can be re-tuned in seconds |
| Safety on the robot | Safety on the server | Must keep working when the network fails |
| Separate batteries for motors and Pi | One shared battery | Motor current spikes rebooted the Pi |

---

## 12. Extending the system

- **Add a robot:** build it with the same pins, copy the repository, set its name in `fleet.json`, re-tune the four motor values at the top of `hardware.py`.
- **Add a moving obstacle:** run a robot with `role: "npc"` in `fleet.json`. The server will wander it around randomly.
- **New model:** copy it over `server/policy_final.json` while the server is running. It's picked up within 2 seconds.
- **Mapping and goals (next step):** the gyro's yaw is already sent with every message and logged. Combined with the commanded speed, the server can estimate each robot's position (dead reckoning) and build a map of where obstacles were seen. Because all robots report to one server, a shared map is a natural next step.
