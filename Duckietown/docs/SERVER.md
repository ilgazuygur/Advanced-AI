# Server, Protocol and Safety

The server is a Raspberry Pi 4 that runs [`server/brain_server.py`](../server/brain_server.py). It is the only place where driving decisions are made. Robots are "bodies": they send what they sense and do what they're told.

---

## 1. Network

- The server Pi can broadcast its own **HisarField** Wi-Fi hotspot. On the school Wi-Fi, the server and the robots connect through the school's access point instead.
- On the school Wi-Fi, distance between server and robot doesn't matter much. What matters is each device's distance to the access point.
- On the HisarField hotspot, the robot connects straight to the server Pi, whose built-in Wi-Fi is weak: up to ~5 m is comfortable, 5–10 m usually works, and above 10 m commands start arriving late. Place the server high up at the edge of the field, not inside a metal case.
- The school's DHCP changes IP addresses from time to time. Find the new ones from a laptop on the same network with `sudo nmap -sn 10.0.104.0/24`, then update `server/fleet.json`.

---

## 2. `fleet.json`

Lists every robot the server drives:

```json
{"robots": [
  {"name": "<robot_name>", "role": "learner", "host": "<robot_ip>", "port": 5005}
]}
```

| Field | Meaning |
|---|---|
| `name` | Must match `--name` on the robot |
| `role` | `learner`: driven by the model. `npc`: wanders randomly and turns away from obstacles (a moving obstacle for the others) |
| `host`, `port` | Robot's IP and UDP port |
| `speed` | Optional, NPC only: speed multiplier |

`fleet_sim.json` is the same for laptop tests with simulated robots on `127.0.0.1`.

---

## 3. Protocol

One UDP datagram = one JSON message, port **5005**. This is the same protocol as the course's `pai_robot/udp.py`, with the gyro (`g`) and heading (`yaw`) added.

**Server → robot:**

| Message | Meaning |
|---|---|
| `{"cmd": "drive", "v": 0.2, "w": 0.0}` | Drive: `v` in m/s, `w` in rad/s (positive = left) |
| `{"cmd": "stop"}` | Stop |
| `{"cmd": "mode", "mode": "remote"}` | `remote`: follow the server. `random`: wander on its own |
| `{"cmd": "ping"}` | Introduce the server to the robot |

**Robot → server, 20 times per second:**

```json
{"name": "<robot_name>", "r": [0.78, 0.54, 0.50], "g": [0.1, -0.2, 3.4],
 "yaw": 12.3, "bat": null, "mode": "remote", "t": 123.4}
```

`r` = filtered Left / Center / Right distances in metres (4.0 = nothing seen). `g` = gyro in °/s. `yaw` = heading in degrees.

---

## 4. The control loop

Every 50 ms (20 Hz, the same rate the model was trained at), for each robot:

1. Read the newest telemetry.
2. If nothing has arrived for 0.5 s, the robot is marked **`CEVRIMDISI`** (offline), sent a stop, and its model memory is reset so it starts fresh when it comes back.
3. Pick a command:
   - `learner` with a model → the model's action (`ileri`, `sol-ileri`, `sag-ileri`, `sola-don`, `saga-don`)
   - `learner` without a model (or `--mode rule`) → the rule below
   - `npc` → random wandering
4. Send the command and write a log line.

Once a second, the server prints a status line per robot:

```
--- 8.2 sn  model: robot1 PPO
<name>   learner mesafe(m)=0.78 0.54 0.50  gz=   0.0  -> ileri      v=0.20 w=+0.0
```

**Hot reload:** the server checks the model file every 2 seconds. Copying a new `policy_final.json` over the old one switches every robot to the new model without restarting. A broken file is rejected and the old model keeps running.

---

## 5. Rule mode

Used for safe first tests and as a fallback when no model file exists:

| Condition | Command |
|---|---|
| Center < 25 cm | Turn in place toward the side with more space |
| Left < 20 cm | Curve right |
| Right < 20 cm | Curve left |
| Otherwise | Forward |

---

## 6. Model mode

`--policy policy_final.json` loads the trained network (details in [Training](TRAINING.md)). It runs with plain numpy through the course's `pai_robot/policy.py`, so the server doesn't need PyTorch. Every robot uses the same weights but keeps its own memory of its last 3 readings.

---

## 7. Logs

Every run writes `server/logs/<date-time>.jsonl`. Each line is one decision:

```json
{"t": 12.35, "name": "<robot_name>", "role": "learner", "r": [0.78, 0.54, 0.5],
 "g": [0.1, -0.2, 3.4], "yaw": 12.3, "act": "ileri", "v": 0.2, "w": 0.0}
```

This is the real-world driving record: sensor readings, gyro and the command chosen at each moment. It can be used to compare real driving with simulation, or as data for future training. Logs stay on the server (see the README for how to copy them).

---

## 8. Safety, end to end

| What goes wrong | What happens | Where |
|---|---|---|
| Server stops or crashes | Robot gets no command for 0.5 s and stops | `car_client.py` (watchdog) |
| Ctrl+C on the server | Every robot is sent `stop` 3 times | `brain_server.py` |
| Wi-Fi drops | Same as above (watchdog) | `car_client.py` |
| Object closer than 7 cm in front | Forward blocked, turning allowed | `car_client.py` (`safety`) |
| A sensor stops answering | Motors stop until all sensors answer again, failed sensor is restarted | `hardware.py` |
| SSH to the robot closes | Program exits cleanly and stops the motors | `hardware.py` (SIGHUP) |
| Robot goes offline | Server marks it `CEVRIMDISI` and clears its model memory | `brain_server.py` |
