"""Robot donanimi: L298N motorlar, 3x VL53L0X ToF, MPU-6050.

Ilk hardware.py dosyasinin gercek robota uyarlanmis hali:
  - motor gucleri ileri_geri2.py ile bulunan ayar (0.5 -> 0.35 / 0.30)
  - sensor donarsa program takilmiyor
  - sensor susarsa araba duruyor, sensor yeniden baslatiliyor
  - bosken gelen hayalet okumalar eleniyor
Karar vermez, kararlari server verir.
"""
import math
import signal
import statistics
import time
from collections import deque

# ---------------- Motor ayarlari ----------------
SOL_BAS = 0.50            # sol motorun kalkis gucu
SOL_GUC = 0.35            # sol motorun normal gucu
SAG_GUC = 0.30            # sag motorun normal gucu
RAMPA = 0.3               # sn, sol bu surede SOL_BAS'tan SOL_GUC'a iner
MAX_DUTY = 0.75           # hicbir motor bunun ustune cikmaz
WHEEL_SEPARATION = 0.13   # m, iki tekerin arasi
NORMAL_HIZ = 0.20         # m/s, server'in "ileri" komutu = normal guc
MIN_HIZ = 0.05            # m/s, bundan yavas istenen teker durur
DURMA_SURESI = 0.15       # sn, sol bu kadar durduysa yeniden kalkis gucu verilir
MAX_WHEEL_SPEED = 0.45    # sadece car_client.py icin duruyor
MIN_DUTY = 0.30           # sadece car_client.py --calibrate icin duruyor

LEFT_MOTOR = dict(forward=19, backward=13, enable=18)
RIGHT_MOTOR = dict(forward=5, backward=6, enable=12)

# ---------------- Sensor ayarlari ----------------
ISIM = ("sol", "orta", "sag")
XSHUT_PINS = (4, 17, 27)
TOF_ADDRESSES = (0x30, 0x31, 0x32)
MPU_ADDRESS = 0x68
TOF_MAX = 4.0             # m, "hicbir sey gorunmuyor"
TOF_LIMIT = 2.0           # m, bundan uzagi bos say
TOF_TIMEOUT = 0.15        # sn, sensor bu surede cevap vermezse hata say
MIN_MM = 50               # bunun alti supheli okuma
YAKIN_MM = 120            # onceki deger bundan kucukse cisim gercekten yakin
PENCERE = 3               # median penceresi ve hata siniri
TEKRAR_SURE = 1.0         # sn, susan sensoru bu aralikla yeniden dene


def teker_orani(hiz):
    """Teker hizi (m/s) -> normal gucun kac kati (isaretli)."""
    if abs(hiz) < MIN_HIZ:
        return 0.0
    oran = max(1.0, abs(hiz) / NORMAL_HIZ)
    return oran if hiz > 0 else -oran


def sinirla(guc):
    return max(-MAX_DUTY, min(MAX_DUTY, guc))


class Motors:
    def __init__(self):
        from gpiozero import Motor
        self.left = Motor(**LEFT_MOTOR, pwm=True)
        self.right = Motor(**RIGHT_MOTOR, pwm=True)
        self.sol_yon = 0                  # sol motorun su anki yonu: -1, 0, 1
        self.son_yon = 0                  # durmadan onceki yon
        self.kalkis = 0.0                 # son kalkisin zamani
        self.durus = -DURMA_SURESI        # sol en son ne zaman durdu

    def _sol_guc(self, yon, simdi):
        """Kalkista SOL_BAS, RAMPA saniye icinde SOL_GUC."""
        if yon == 0:
            if self.sol_yon != 0:
                self.durus = simdi
                self.son_yon = self.sol_yon
            self.sol_yon = 0
            return 0.0
        if self.sol_yon == 0:
            ters = yon != self.son_yon
            if ters or simdi - self.durus >= DURMA_SURESI:
                self.kalkis = simdi
        elif yon != self.sol_yon:
            self.kalkis = simdi
        self.sol_yon = yon
        oran = min(1.0, (simdi - self.kalkis) / RAMPA)
        return SOL_BAS + (SOL_GUC - SOL_BAS) * oran

    def drive(self, v, w):
        """v m/s, w rad/s. w > 0 sola donus."""
        sol = teker_orani(v - w * WHEEL_SEPARATION / 2)
        sag = teker_orani(v + w * WHEEL_SEPARATION / 2)
        yon = (sol > 0) - (sol < 0)
        guc = self._sol_guc(yon, time.monotonic())
        self.left.value = sinirla(sol * guc)
        self.right.value = sinirla(sag * SAG_GUC)

    def raw(self, left, right):
        """Dogrudan guc. Sag, sola gore kisilir."""
        self.left.value = sinirla(left)
        self.right.value = sinirla(right * SAG_GUC / SOL_GUC)

    def stop(self):
        self.drive(0.0, 0.0)

    def close(self):
        self.stop()
        self.left.close()
        self.right.close()


class Filtre:
    """Tek sensorun mm okumalarini temizler. Bilinmiyorsa None verir."""

    def __init__(self):
        self.gecmis = deque(maxlen=PENCERE)
        self.dusuk = 0
        self.hata = 0
        self.son = TOF_MAX * 1000

    def guncelle(self, mm):
        if mm is None:
            self.hata += 1
            self.dusuk = 0
            if self.hata >= PENCERE:
                self.gecmis.clear()
                self.son = TOF_MAX * 1000
        elif mm < MIN_MM:
            self.hata = 0
            self.dusuk += 1
            if self.dusuk >= PENCERE:
                yakin = self.son <= YAKIN_MM
                self.gecmis.clear()
                self.gecmis.append(MIN_MM if yakin else TOF_MAX * 1000)
        else:
            self.hata = 0
            self.dusuk = 0
            self.gecmis.append(mm if mm <= TOF_LIMIT * 1000 else TOF_MAX * 1000)
        if not self.gecmis:
            return None
        self.son = statistics.median(self.gecmis)
        return self.son


class ToFArray:
    def __init__(self, motor_durdur):
        import board
        import busio
        from gpiozero import DigitalOutputDevice
        self.motor_durdur = motor_durdur
        self.i2c = busio.I2C(board.SCL, board.SDA)
        self.xshut = [DigitalOutputDevice(p, initial_value=False) for p in XSHUT_PINS]
        time.sleep(0.2)
        self.sensors = [None, None, None]
        self.filtre = [Filtre() for _ in ISIM]
        self.son_deneme = [0.0, 0.0, 0.0]
        self.saglam = False
        for i in range(3):
            for deneme in range(3):
                if self._baslat(i):
                    break

    def _baslat(self, i):
        import adafruit_vl53l0x
        self.sensors[i] = None
        self.xshut[i].off()
        time.sleep(0.05)
        self.xshut[i].on()
        time.sleep(0.1)
        try:
            s = adafruit_vl53l0x.VL53L0X(self.i2c, io_timeout_s=TOF_TIMEOUT)
            s.set_address(TOF_ADDRESSES[i])
            s.start_continuous()
            self.sensors[i] = s
            print(f"ToF {ISIM[i]}: hazir", flush=True)
            return True
        except (OSError, RuntimeError, ValueError) as e:
            self.xshut[i].off()
            print(f"ToF {ISIM[i]}: BASLAMADI -> {e}", flush=True)
            return False
        finally:
            self.son_deneme[i] = time.monotonic()

    def read(self):
        """[sol, orta, sag] metre. Bilinmeyen sensor 0.0 doner ve saglam = False olur."""
        sonuc = []
        for i in range(3):
            s = self.sensors[i]
            mm = None
            if s is not None:
                try:
                    mm = s.range
                except (OSError, RuntimeError, ValueError):
                    mm = None
            sonuc.append(self.filtre[i].guncelle(mm))
        self.saglam = None not in sonuc
        if not self.saglam:
            self.motor_durdur()
            for i in range(3):
                bekledi = time.monotonic() - self.son_deneme[i] >= TEKRAR_SURE
                if self.filtre[i].hata >= PENCERE and bekledi:
                    print(f"{ISIM[i]} sensoru sustu, araba durdu, yeniden deniyorum", flush=True)
                    self._baslat(i)
                    break
        return [0.0 if mm is None else mm / 1000.0 for mm in sonuc]

    def close(self):
        for p in self.xshut:
            p.off()


class MPU6050:
    """Jiroskop (deg/s) + yaw. Acilista uykudadir, 0x6B'ye 0 yazinca uyanir."""
    PWR_MGMT_1, GYRO_CONFIG, GYRO_XOUT_H = 0x6B, 0x1B, 0x43
    LSB_PER_DPS = 131.0

    def __init__(self, bus=1, address=MPU_ADDRESS):
        from smbus2 import SMBus
        self.bus = SMBus(bus)
        self.addr = address
        self.bus.write_byte_data(self.addr, self.PWR_MGMT_1, 0x00)
        time.sleep(0.1)
        self.bus.write_byte_data(self.addr, self.GYRO_CONFIG, 0x00)
        self.bias = [0.0, 0.0, 0.0]
        self.yaw = 0.0
        self.calibrate()
        self._t = time.monotonic()

    def _raw(self):
        d = self.bus.read_i2c_block_data(self.addr, self.GYRO_XOUT_H, 6)
        vals = []
        for i in range(0, 6, 2):
            x = (d[i] << 8) | d[i + 1]
            vals.append(x - 65536 if x > 32767 else x)
        return [v / self.LSB_PER_DPS for v in vals]

    def calibrate(self, seconds=1.0):
        """Araba hareketsizken sifir hatasini olcer."""
        samples = []
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            samples.append(self._raw())
            time.sleep(0.01)
        self.bias = [sum(s[i] for s in samples) / len(samples) for i in range(3)]

    def read(self):
        g = [a - b for a, b in zip(self._raw(), self.bias)]
        now = time.monotonic()
        self.yaw += g[2] * (now - self._t)
        self._t = now
        return g, self.yaw

    def close(self):
        self.bus.close()


def _kapat(signum, frame):
    raise KeyboardInterrupt


class CarHardware:
    def __init__(self):
        # SSH koparsa ya da program kapatilirsa da motorlar dursun
        signal.signal(signal.SIGHUP, _kapat)
        signal.signal(signal.SIGTERM, _kapat)
        self.motors = Motors()
        self.tof = ToFArray(self.motors.stop)
        try:
            self.imu = MPU6050()
        except OSError as e:
            print(f"UYARI: MPU-6050 acilamadi ({e}), jiroskopsuz devam.")
            self.imu = None

    def drive(self, v, w):
        if not self.tof.saglam:
            self.motors.stop()
            return
        self.motors.drive(v, w)

    def read_ranges(self):
        return self.tof.read()

    def read_gyro(self):
        if self.imu is None:
            return None, None
        try:
            return self.imu.read()
        except OSError:
            return None, None

    def tick(self, dt):
        pass

    def close(self):
        self.motors.close()
        self.tof.close()
        if self.imu:
            self.imu.close()


class SimHardware:
    """Donanim yokken (laptopta) deneme: pai_gym'in 2D dunyasi araba gibi davranir.

    physical-ai deposu gerekir (--repo). Boylece sunucuyu robot olmadan test edebilirsin.
    """

    def __init__(self, scenario=None, seed=None):
        import numpy as np
        from pai_gym.world import World, default_obstacles
        from pai_gym.scenarios import load_scenario
        obstacles = default_obstacles() if scenario is None else load_scenario(scenario)[1]
        self.world = World(obstacles=obstacles, rng=np.random.default_rng(seed))
        self.world.place_robot(*self.world.random_free_pose())
        self.v = self.w = 0.0
        self.yaw = 0.0
        self.crashes = 0

    def drive(self, v, w):
        self.v, self.w = v, w

    def read_ranges(self):
        return [float(x) for x in self.world.read_tof()]

    def read_gyro(self):
        return [0.0, 0.0, math.degrees(self.w)], self.yaw

    def tick(self, dt):
        self.world.step(self.v, self.w, dt)
        self.yaw += math.degrees(self.w) * dt
        if self.world.collided():                 # carpti: say ve baska yere koy
            self.crashes += 1
            self.world.place_robot(*self.world.random_free_pose())

    def close(self):
        pass
