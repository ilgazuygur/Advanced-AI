# Testing, Problems and Fixes

---

## 1. Test procedure

Run these in order whenever the robot has been rebuilt, rewired or hasn't been used for a while. Each step only makes sense once the previous one passes.

### Step 1: Sensor test (motors off)
```bash
cd ~/Advanced-AI/Duckietown/robot && ~/carenv/bin/python car_client.py --test
```
- At startup, all three sensors must print `hazir` (ready).
- With nothing in front, every value should read `4.00`.
- Hold a hand in front of one sensor: only that value should drop.
- Turn the robot by hand: `gz` and `yaw` should change.

### Step 2: Cable test
The cable test (`~/kablo_testi.py` on the robot, add `motor` at the end to spin the motors) reads all three ToF sensors and the gyro continuously and counts dropouts per sensor. Run it twice:

1. **Motors off.** Tap the chassis and the breadboard, then wiggle each sensor's cable one at a time, and finally the shared VIN/GND wires. Note the cable you were touching whenever a dropout appears.
2. **Motors on, wheels in the air**, for at least 60 seconds, tapping the chassis a few times.

Every sensor must finish with **0 dropouts** in both runs before driving.

### Step 3: Rule mode, wheels in the air
Start the robot program, then on the server `--mode rule`. Hold a hand at each position for 3 seconds:

| Hand position | Expected wheels |
|---|---|
| Nothing in front | Both forward |
| 10 cm on the left | Curve right |
| 10 cm on the right | Curve left |
| 10 cm in front | One forward, one backward (turning in place) |

Also watch the robot window: `sensoru sustu` (sensor went silent) must not appear.

### Step 4: Rule mode on the ground
Put the robot down with at least 15 cm of space around it. The field needs walls at sensor height, otherwise the robot can drive off.

### Step 5: Model
```bash
python3 brain_server.py --repo ~/Advanced-AI/Duckietown --only <robot_name> --policy policy_final.json
```

> [Image: Cable test output, before and after the wiring fix]

---

## 2. Problems and how we solved them

### Hardware

**The IR line sensor always read 0.**
The original plan was line following. The 4-channel IR module's power LED was on, but its channel LEDs never lit, whatever the surface or potentiometer setting. We also realised IR reflectance can't tell a yellow line from a white one. We dropped line following and moved to obstacle avoidance with three ToF sensors.

**Motors stuttered, a wheel wouldn't start, the Pi rebooted.**
The cause was a weak battery shared by motors and Pi: motor current spikes pulled the voltage down. After replacing it, the motors and the Pi run on separate batteries.

**The wheels were swapped and one spun backward.**
We fixed the pin assignments in the code (left: 19/13/18, right: 5/6/12) instead of re-soldering.

**ToF sensors kept dropping out.**
The longest-running problem. We worked through it step by step:
1. At first, sensors failed at startup. A loose connection on Left and Center was found and re-done. After that, 282 readings per sensor gave 0 errors, and 60 out of 60 startups succeeded.
2. Dropouts continued **only while the motors were running**: in one test Left dropped out 2 times, Center 7, Right 7, while the gyro on the same I2C bus never did. That pointed to the sensors' **shared VIN/GND wiring**, which vibrates and picks up noise when the motors run, and not to I2C or software.
3. We replaced and reinforced the shared power wiring. The tap-and-wiggle test then came back with 0 dropouts.

**The center sensor read 20–40 mm in open space, the left one sometimes read 8190 or 0.**
We wrote the filter described in [Hardware](HARDWARE.md#42-filter): readings below 50 mm only count if 3 come in a row and the object was already close, plus a median of the last 3 readings.

**One motor was much stronger than the other.**
We balanced them in software with a kick-start ramp on the weaker motor (0.50 → 0.35 over 0.3 s) and a lower power on the stronger one (0.30). See [Hardware](HARDWARE.md#33-balancing-the-two-motors).

### Software and AI

**The first real driving dataset was unusable.**
The behavior-cloning model trained on it stayed at 28% accuracy, because of the false center-sensor readings and commands that didn't line up in time with the sensor values. We generated the training data in simulation instead.

**The earlier shared model crashed at higher speeds.**
With this robot's motor and filter code in the loop, it crashed 2.6 times per minute at 0.3 m/s. We wrote a simulator that copies this robot's code exactly and trained the final model in it.

**A frozen sensor froze the whole program.**
Reading a VL53L0X that has lost power can block forever, and meanwhile the motors keep the last command. We added a 0.15 s timeout per read, stopping the motors when any sensor fails, and automatic restart.

**IP addresses kept changing, SSH dropped.**
The school's DHCP reassigns addresses. We find the new ones with `sudo nmap -sn 10.0.104.0/24` and update `fleet.json`.

**We read an instruction differently.**
We interpreted "the ML will train itself" in two ways: learning inside the robot, or learning on the server. We clarified it with Sedat hoca: the server learns and sends commands, the robots only sense and act.

**The class repository couldn't be published from.**
We had no settings access on the class repository, so we forked it to our own GitHub account and published from there.

---

## 3. Quick troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| Server shows `CEVRIMDISI` | Robot program not running, or its IP changed | Start `car_client.py`, check the IP with `nmap`, update `fleet.json` |
| Robot window shows `sensoru sustu` | Loose sensor wire | Run the cable test, fix the named sensor's wiring |
| `ToF ...: BASLAMADI` at startup | Sensor not powered or address conflict | Check `i2cdetect -y 1`, check XSHUT wires |
| `MPU-6050 acilamadi` | Gyro not connected | Robot still drives, fix the wiring before mapping work |
| Robot curves when it should go straight | Motor balance off (battery level changes it) | Re-tune `SOL_BAS`, `SOL_GUC`, `SAG_GUC` in `hardware.py` |
| Motors hum but don't turn | Power below the motors' dead zone, or weak motor battery | Charge the battery, raise the power values slightly |
| `GPIO busy` error | Another program still holds the pins | Find it with `pgrep -af python` and stop it by its PID |
| Robot drives off the field | No wall at sensor height | Add walls around the field |
