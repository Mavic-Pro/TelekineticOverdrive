import numpy as np
import pytest

from telekinetic_suite.overdrive.config import Config
from telekinetic_suite.overdrive.muse import SimulatedMuse
from telekinetic_suite.overdrive.signal import CalibrationSession, FeatureExtractor, dsp


def test_band_powers_find_alpha():
    fs = 256
    t = np.arange(4 * fs) / fs
    x = np.stack([20 * np.sin(2 * np.pi * 10 * t)] * 4, axis=1)
    _, rel = dsp.band_powers(x, fs)
    assert np.argmax(rel[:, 0]) == 2  # alpha


def test_heart_rate_from_synthetic_ppg():
    fs = 64
    t = np.arange(20 * fs) / fs
    beats = np.arange(0, 20, 60 / 72)
    ppg = sum(np.exp(-0.5 * ((t - b) / 0.07) ** 2) for b in beats)
    bpm, _, _ = dsp.heart_from_ppg(ppg, fs)
    assert bpm == pytest.approx(72, abs=2)


def test_quality_detects_flat_and_noisy():
    rng = np.random.default_rng(0)
    raw = np.stack([rng.normal(0, 10, 512), np.zeros(512), rng.normal(0, 600, 512), rng.normal(0, 8, 512)], 1)
    q = dsp.channel_quality(raw)
    assert q[0] > 0.9 and q[1] == 0 and q[2] < 0.2 and q[3] > 0.9


class Rig:
    def __init__(self, seed=3):
        self.cfg = Config()
        self.muse = SimulatedMuse(seed=seed)
        self.muse.start()
        self.fx = FeatureExtractor(self.cfg)
        self.t = 1000.0

    def run(self, seconds, **state):
        self.muse.set_state(**state)
        out = []
        for _ in range(int(seconds / 0.25)):
            self.muse.advance(0.25, wall_end=self.t)
            self.t += 0.25
            f = self.fx.step(self.muse.buffers, self.t)
            if f:
                out.append(f)
        return out


def test_focus_and_relax_move_in_opposite_directions():
    r = Rig()
    r.run(20)
    relaxed = r.run(10, focus=0.1, relax=0.9)[-1]
    focused = r.run(10, focus=0.95, relax=0.1)[-1]
    assert focused.focus > relaxed.focus + 0.3
    assert relaxed.relax > focused.relax + 0.2


def test_gestures_are_detected():
    r = Rig()
    r.run(6)
    r.muse.blink(double=True)
    events = sum((f.events for f in r.run(2)), [])
    assert "double_blink" in events
    jaw = r.run(1.5, jaw_clench=True)
    assert jaw[-1].jaw_clench and jaw[-1].jaw_for >= 1.0
    r.run(1, jaw_clench=False)
    assert r.run(1.5, head_roll_deg=25)[-1].roll_deg > 15
    eyes = r.run(4, head_roll_deg=0, eyes_closed=True, relax=0.8)
    assert eyes[-1].eyes_closed


def test_calibration_produces_profile():
    cfg = Config()
    for k in ("relax_s", "eyes_closed_s", "focus_s"):
        setattr(cfg.calibration, k, 8.0)
    cfg.calibration.gesture_s = 4.0
    r = Rig()
    r.run(10)
    cal = CalibrationSession(cfg, simulated=False)
    script = {"relax": dict(focus=0.1, relax=0.9), "eyes_closed": dict(eyes_closed=True),
              "focus": dict(eyes_closed=False, focus=0.95, relax=0.1), "blink": {}, "jaw": {}, "tilt": {}}
    while not cal.done:
        key = cal.current[0]
        state = dict(script[key])
        if key == "jaw":
            state["jaw_clench"] = int(r.t) % 2 == 0
        if key == "tilt":
            state.update(jaw_clench=False, head_roll_deg=-25 if int(r.t) % 4 < 2 else 25)
        if key == "blink" and int(r.t * 4) % 6 == 0:
            r.muse.blink(double=True)
        for f in r.run(0.25, **state):
            cal.feed(f, r.t)
    prof = cal.compute()
    assert prof.focus_log["focus"][0] > prof.focus_log["relax"][0]
    assert prof.alpha_temporal["closed"] > prof.alpha_temporal["open"]
    assert prof.blink_amp and prof.emg_clench > prof.emg_baseline
    assert prof.tilt_left < -10 and prof.tilt_right > 10
