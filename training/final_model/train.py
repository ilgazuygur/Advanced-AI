"""Final modeli (policy_final.json) egiten script: PPO, hizli C simulatoru (env.c).

Kullanim (physical-ai deposunun .venv'i aktifken):
    gcc -O3 -march=native -shared -fPIC env.c -o env.so -lm
    python train.py 22          # 22 x 500 bin = 11 milyon adim (2 cekirdekte ~10-20 dk)
SCALE=0.1 python train.py 1   -> hizli deneme (50 bin adim)
Cikti: policy_new.json  (server/ klasorune kopyalayip --policy ile kullan)

Not: Egitim verisi diye ayri bir dosya yok. PPO veriyi simulasyonda anlik uretir ve kullanip atar.
"""
import ctypes
import sys
import time
from pathlib import Path

import gymnasium as gym
import numpy as np
import torch
from stable_baselines3 import PPO
from stable_baselines3.common.vec_env.base_vec_env import VecEnv

SCALE = float(__import__("os").environ.get("SCALE", "1"))
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / 'pai_gym'))

L = ctypes.CDLL(str(HERE / 'env.so'))


class V(VecEnv):
    """64 robotu ayni anda simule eden ortam (C kodu)."""

    def __init__(s, n, seed=0):
        s.b = ctypes.create_string_buffer(L.esize() * n)
        s.o = np.zeros((n, 9), np.float32)
        s.seedv = seed
        super().__init__(n, gym.spaces.Box(0, 1, (9,), np.float32), gym.spaces.Discrete(5))

    def reset(s):
        L.init(s.b, s.num_envs, s.seedv, s.o.ctypes.data_as(ctypes.c_void_p))
        return s.o.copy()

    def step_async(s, a):
        s.a = np.ascontiguousarray(a, np.int32)

    def step_wait(s):
        n = s.num_envs
        r = np.zeros(n, np.float32)
        d = np.zeros(n, np.int32)
        t = np.zeros(n, np.int32)
        tb = np.zeros((n, 9), np.float32)
        L.stepn(s.b, n, *[x.ctypes.data_as(ctypes.c_void_p) for x in (s.a, s.o, r, d, t, tb)])
        inf = [{} for _ in range(n)]
        for i in np.nonzero(d)[0]:
            inf[i] = {'terminal_observation': tb[i], 'TimeLimit.truncated': bool(t[i])}
        s.cr = getattr(s, 'cr', 0) + int((d & ~t & 1).sum())     # carpma sayisi
        s.st = getattr(s, 'st', 0) + n                            # adim sayisi
        return s.o.copy(), r, d.astype(bool), inf

    def close(s):
        pass

    def get_attr(s, a, indices=None):
        return [None] * s.num_envs

    def set_attr(s, *a, **k):
        pass

    def env_method(s, *a, **k):
        return [None] * s.num_envs

    def env_is_wrapped(s, w, indices=None):
        return [False] * s.num_envs

    def seed(s, seed=None):
        return [None] * s.num_envs


if __name__ == '__main__':
    tur = int(sys.argv[1]) if len(sys.argv) > 1 else 22
    torch.set_num_threads(2)
    e = V(64, 1)
    m = PPO('MlpPolicy', e, n_steps=256, batch_size=2048, n_epochs=8, learning_rate=1e-3,
            gamma=.99, ent_coef=.005, device='cpu',
            policy_kwargs=dict(net_arch=dict(pi=[24, 24], vf=[64, 64])))
    t0 = time.time()
    for k in range(tur):
        m.learning_rate = 1e-3 * (1 - k / tur) + 5e-5      # ogrenme hizi giderek azalir
        m._setup_lr_schedule()
        e.cr = e.st = 0
        m.learn(int(500_000 * SCALE), reset_num_timesteps=False)
        print(f"{(k + 1) * .5 * SCALE:g}M adim  {time.time() - t0:.0f} sn  carpma/dk {e.cr / (e.st * .05 / 60):.2f}", flush=True)
        m.save(str(HERE / 'checkpoint'))
    from evaluate import export_policy
    export_policy(m, {'frames': 3}, 'front3', 'final PPO', 'final-ppo', HERE / 'policy_new.json')
    print('Model:', HERE / 'policy_new.json')
