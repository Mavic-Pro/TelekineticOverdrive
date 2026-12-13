from telekinetic_suite.overdrive.config import Config
from telekinetic_suite.overdrive.game.controller import MindController
from telekinetic_suite.overdrive.signal.features import Features


def feat(**kw):
    base = dict(focus=0.5, relax=0.5, bad_channels=0, quality=[1, 1, 1, 1])
    base.update(kw)
    return Features(**base)


def run(ctrl, n, t, **kw):
    out = None
    for i in range(n):
        out = ctrl.update(feat(**kw), t + i * 0.25)
    return out, t + n * 0.25


def make():
    cfg = Config()
    return cfg, MindController(cfg)


def test_focus_accelerates_relax_slows():
    cfg, c = make()
    fast, t = run(c, 20, 0, focus=1.0, relax=0.0)
    slow, _ = run(c, 20, t, focus=0.0, relax=1.0)
    assert fast.speed >= cfg.control.max_speed - 10
    assert slow.speed <= cfg.control.min_speed + 10


def test_double_blink_turbo_uses_energy():
    cfg, c = make()
    _, t = run(c, 4, 0, focus=0.6, relax=0.3)
    e0 = c.status.energy
    out = c.update(feat(focus=0.6, relax=0.3, events=["double_blink"]), t)
    assert "turbo" in out.events and c.status.turbo
    assert c.status.energy == e0 - cfg.control.turbo_energy_cost
    again = c.update(feat(focus=0.6, relax=0.3, events=["double_blink"]), t + 0.5)
    assert "turbo_denied" in again.events  # ricarica in corso


def test_jaw_brakes_and_long_clench_uturns():
    cfg, c = make()
    _, t = run(c, 4, 0, focus=0.9, relax=0.1)
    out = c.update(feat(events=["jaw_start"], jaw_clench=True, jaw_for=0.0), t)
    assert out.speed == 0 and "brake" in out.events
    out = c.update(feat(jaw_clench=True, jaw_for=1.3), t + 1.3)
    assert out.uturn
    out = c.update(feat(jaw_clench=True, jaw_for=1.6), t + 1.6)
    assert not out.uturn  # una sola inversione per pressione


def test_tilt_changes_lane_once_until_head_returns():
    cfg, c = make()
    out = c.update(feat(roll_deg=25), 0)
    assert out.lane_delta == 1
    out = c.update(feat(roll_deg=25), 2)
    assert out.lane_delta == 0
    c.update(feat(roll_deg=0), 2.5)
    out = c.update(feat(roll_deg=-25), 3.5)
    assert out.lane_delta == -1


def test_signal_loss_slows_then_stops():
    cfg, c = make()
    _, t = run(c, 4, 0, focus=0.9, relax=0.1)
    out = c.update(None, t, muse_stale=True)
    out = c.update(None, t + cfg.control.signal_loss_grace_s + 0.1, muse_stale=True)
    assert out.speed == cfg.control.min_speed and "signal_lost" in out.events
    out = c.update(None, t + cfg.control.signal_loss_grace_s + cfg.control.signal_loss_stop_s + 0.2,
                   muse_stale=True)
    assert out.speed == 0


def test_eyes_closed_cruise_holds_speed_with_timeout():
    cfg, c = make()
    held, t = run(c, 8, 0, focus=0.9, relax=0.1)
    out = c.update(feat(focus=0.0, relax=1.0, eyes_closed=True, eyes_closed_for=1.2), t)
    assert c.status.cruise and out.speed == held.speed
    out = c.update(feat(focus=0.0, relax=1.0, eyes_closed=True, eyes_closed_for=10), t + cfg.control.cruise_max_s + 1)
    assert "cruise_timeout" in out.events and not c.status.cruise


def test_speed_never_exceeds_cap():
    cfg, c = make()
    cfg.control.max_speed = 5000
    out, _ = run(c, 20, 0, focus=1.0, relax=0.0)
    assert out.speed <= cfg.control.hard_speed_cap


# ------------------------------------------------------------------ difficoltà
def make_diff(level):
    cfg = Config()
    cfg.control.difficulty = level
    return cfg, MindController(cfg)


def test_easy_starts_immediately():
    cfg, c = make_diff("facile")
    out, _ = run(c, 4, 0, focus=0.5, relax=0.5)
    assert out.speed > 0 and c.status.moving


def test_medium_and_hard_do_not_start_with_average_focus():
    # senza sforzo (focus e relax nella media, come appena indossato il Muse) resta ferma
    for level in ("media", "difficile"):
        cfg, c = make_diff(level)
        out, _ = run(c, 60, 0, focus=0.5, relax=0.5)
        assert out.speed == 0 and not c.status.moving, level


def test_medium_starts_after_holding_focus_and_stalls_when_it_drops():
    cfg, c = make_diff("media")
    out, t = run(c, 4, 0, focus=0.9, relax=0.2)       # 1 s: non basta
    assert out.speed == 0 and 0 < c.status.start_progress < 1
    events = []
    for i in range(12):                               # altri 3 s
        o = c.update(feat(focus=0.9, relax=0.2), t + i * 0.25)
        events += o.events
    t += 12 * 0.25
    assert "go" in events and o.speed > 0
    events = []
    for i in range(20):                               # crolla la concentrazione
        o = c.update(feat(focus=0.1, relax=0.9), t + i * 0.25)
        events += o.events
    assert "stall" in events and o.speed == 0 and not c.status.moving


def test_hard_needs_more_focus_than_medium():
    # una concentrazione buona ma non altissima accende la Media e non la Difficile
    for level, should_go in (("media", True), ("difficile", False)):
        cfg, c = make_diff(level)
        run(c, 40, 0, focus=0.75, relax=0.4)
        assert c.status.moving is should_go, level


def test_hard_is_slower_for_same_focus():
    speeds = {}
    for level in ("facile", "media", "difficile"):
        cfg, c = make_diff(level)
        out, _ = run(c, 60, 0, focus=0.9, relax=0.2)   # parte in tutti i livelli
        out, _ = run(c, 30, 60 * 0.25, focus=0.8, relax=0.35)
        speeds[level] = out.speed
    assert speeds["facile"] > speeds["media"] > speeds["difficile"] > 0


def test_no_lane_change_while_stopped_and_bigger_tilt_on_hard():
    cfg, c = make_diff("difficile")
    out = c.update(feat(roll_deg=30.0), 0.0)
    assert out.lane_delta == 0                         # ferma: niente cambi di corsia
    run(c, 30, 0.25, focus=1.0, relax=0.0)             # parte
    out = c.update(feat(focus=1.0, relax=0.0, roll_deg=20.0), 10.0)
    assert out.lane_delta == 0                         # 20° non bastano in Difficile
    out = c.update(feat(focus=1.0, relax=0.0, roll_deg=28.0), 10.25)
    assert out.lane_delta != 0


def test_unknown_difficulty_falls_back_to_easy():
    cfg, c = make_diff("boh")
    assert c.diff.key == "facile"
