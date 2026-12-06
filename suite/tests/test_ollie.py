"""Prove senza hardware: protocollo Sphero, decodifica del Muse, "no" senza giroscopio, guida col simulatore."""

import asyncio

import numpy as np

from telekinetic_suite.ollie.app import FakeOllie, Station, loop, start_calibration
from telekinetic_suite.ollie.config import Config, PlayerConfig
from telekinetic_suite.ollie.driver import Pilot
from telekinetic_suite.ollie.muse import SimulatedMuse
from telekinetic_suite.ollie.muse.ble_source import BleMuse, command, decode_eeg, decode_imu
from telekinetic_suite.ollie.signal import FeatureExtractor, Features
from telekinetic_suite.ollie.sphero import packet


def test_packet_checksum():
    assert packet(0x00, 0x01, [], 0) == bytes([0xFF, 0xFF, 0x00, 0x01, 0x00, 0x01, 0xFD])   # ping
    assert packet(0x02, 0x20, [255, 0, 0, 0], 1) == bytes.fromhex("ffff0220010 5ff000000d8".replace(" ", ""))
    roll = packet(0x02, 0x30, [128, 0x01, 0x0E, 1], 7, answer=False)
    assert roll[:2] == b"\xff\xfe" and roll[5] == 5 and roll[-1] == (~sum(roll[2:-1])) & 0xFF


def test_muse_commands_and_decoding():
    assert command("p21") == b"\x04p21\n"
    assert command("h") == b"\x02h\n"
    # 12 campioni tutti a 0x800 = 0 µV
    data = bytes([0, 1]) + bytes([0x80, 0x08, 0x00] * 6)
    assert decode_eeg(data) == [0.0] * 12
    imu = bytes([0, 1]) + np.array([16384, 0, 0] * 3, dtype=">i2").tobytes()
    x = decode_imu(imu, 0.0000610352)
    assert abs(x[0][0] - 1.0) < 1e-3 and x[2][1] == 0


def test_eeg_channels_aligned_by_sequence():
    m = BleMuse("00:00")
    pkt = lambda seq: seq.to_bytes(2, "big") + bytes([0x80, 0x08, 0x00] * 6)
    m._eeg(0, pkt(5)); m._eeg(1, pkt(5)); m._eeg(2, pkt(5))
    assert len(m.buffers.eeg.last(100)[0]) == 0           # manca ancora un canale
    m._eeg(3, pkt(4))                                        # pacchetto vecchio: scartato
    m._eeg(3, pkt(5))
    assert len(m.buffers.eeg.last(100)[0]) == 12


def test_shake_without_gyroscope():
    """Muse 2016: niente giroscopio, il "no" si riconosce dall'oscillazione destra-sinistra."""
    ext = FeatureExtractor(Config())
    seen = []
    for k, roll in enumerate([0, 15, 18, 0, -17, -16, 0, 16, 0]):
        f = Features(t=10 + k * 0.1)
        f.roll_deg = roll
        ext._detect_shake_from_roll(f, 10 + k * 0.1)
        seen += f.events
    assert seen == ["shake"]
    # una sola inclinazione non basta
    ext = FeatureExtractor(Config())
    f = Features(t=20); f.roll_deg = 20
    ext._detect_shake_from_roll(f, 20)
    assert f.events == []


def _station(cfg):
    p = PlayerConfig(name="Prova", muse="sim", ollie="fake")
    src = SimulatedMuse(seed=1)
    src.start()
    ollie = FakeOllie()
    return Station(0, p, src, FeatureExtractor(cfg), Pilot(player=p, cfg=cfg, ollie=ollie))


def test_calibration_then_drive(tmp_path):
    """Calibrazione recitata dal simulatore, poi guida: concentrazione = movimento, mascella = freno, doppio blink = giravolta."""
    async def go():
        cfg = Config()
        cfg.profiles_file = str(tmp_path / "profili.json")
        st = _station(cfg)
        await st.pilot.ollie.connect()
        start_calibration(st, cfg)
        await loop([st], seconds=19, ui=False, cfg=cfg)
        assert st.calib is None, "la calibrazione deve finire"
        assert "Prova" in (tmp_path / "profili.json").read_text()
        assert not st.pilot.paused
        st.pilot.ollie.sent.clear()
        phases = {}

        def script(t, stations):
            s = stations[0]
            if t < 5:
                s.sim_mode["focus"] = True
                phases["focus"] = s.pilot.speed
            elif t < 7:
                s.sim_until["y"] = 1e18           # mascella stretta: freno
            elif t < 7.2:
                s.sim_until.clear(); s.sim_mode["focus"] = False
                s.source.blink(double=True)

        await loop([st], seconds=9.5, ui=False, script=script, cfg=cfg)
        sent = st.pilot.ollie.sent
        rolls = [p for p in sent if p[3] == 0x30]
        speeds = [p[6] for p in rolls]
        assert max(speeds) > 40, speeds                        # concentrato: si muove
        assert phases["focus"] > 0.15                          # ancora veloce dopo 5 secondi di concentrazione
        assert any(p[6] == 0 for p in rolls), "la mascella frena"
        assert any(p[3] == 0x33 for p in sent), "il doppio blink fa la giravolta"
    asyncio.run(go())


def test_tilt_steers():
    async def go():
        cfg = Config()
        st = _station(cfg)
        await st.pilot.ollie.connect()

        def script(t, stations):
            stations[0].sim_until["h"] = 1e18      # testa a destra

        await loop([st], seconds=4, ui=False, script=script)
        assert 60 < st.pilot.heading < 330, st.pilot.heading
    asyncio.run(go())


def test_report_and_history(tmp_path):
    """Due partite con gara: report JSON/HTML, riepilogo, storico per persona e comandi da terminale."""
    from telekinetic_suite.ollie import report
    from telekinetic_suite.ollie.app import handle_key, save_reports
    from telekinetic_suite.ollie.cli import main

    async def game(focus_until):
        cfg = Config()
        cfg.sessions_dir = str(tmp_path / "sessioni")
        st = _station(cfg)
        st.log = report.SessionLog("Prova", {"mode": "focus"})
        await st.pilot.ollie.connect()
        race = {}

        def script(t, stations):
            s = stations[0]
            s.sim_mode["focus"] = t < focus_until
            if 2 < t < 2.2:
                s.source.nod()
        await loop([st], seconds=12, ui=False, script=script, cfg=cfg)
        # gara finta: partenza e arrivo
        handle_key("c", [st], race, cfg)
        race["t0"] -= 10
        handle_key("z", [st], race, cfg)
        return save_reports([st], cfg, out=lambda *a: None), cfg

    asyncio.run(game(8))
    saved, cfg = asyncio.run(game(11))
    d = saved[0]
    assert (d / "report.html").exists() and (d / "campioni.csv").exists()
    rep = __import__("json").loads((d / "report.json").read_text())
    s = rep["summary"]
    assert s["duration"] >= 10 and s["focus_mean"] is not None and s["focus_high_pct"] is not None
    assert rep["events"].get("boost") and rep["result"]["time"] > 6
    assert any("media su" in x or "storico" in x for x in rep["insights"])
    reps = report.person_reports(cfg.sessions_dir, "Prova")
    assert len(reps) == 2 and report.stats(reps)["best_race"]
    assert "<svg" in report.history_html("Prova", reps)
    main(["storico", "Prova", "--cartella", cfg.sessions_dir])
    assert (tmp_path / "sessioni" / "storico_prova.html").exists()
    main(["report", "ultimo", "--cartella", cfg.sessions_dir])


def test_sphero_responses_locator_and_power():
    """Risposte spezzate in più notifiche: posizione dal localizzatore e batteria."""
    from telekinetic_suite.ollie.sphero import Ollie

    class Client:
        def __init__(self):
            self.o = None

        async def write_gatt_char(self, uuid, data, response=False):
            seq, cid = data[4], data[3]
            if cid == 0x15:
                body = bytes([0x00, 0x96, 0xFF, 0x9C, 0, 10, 0, 20, 0, 25])     # x=150 cm, y=-100 cm
            elif cid == 0x20:
                body = bytes([1, 3, 0x01, 0x5E, 0, 5, 0, 60])                    # batteria scarica, 3,50 V
            else:
                return
            pkt = bytes([0xFF, 0xFF, 0x00, seq, len(body) + 1]) + body + bytes([0])
            asyncio.get_running_loop().call_soon(self.o.on_data, pkt[:4])          # spezzata in due
            asyncio.get_running_loop().call_soon(self.o.on_data, pkt[4:])

    async def go():
        c = Client()
        o = Ollie("x", client=c)
        c.o = o
        o.connected = True
        loc = await o.read_locator()
        assert loc["x"] == 150 and loc["y"] == -100 and loc["sog"] == 25
        b = await o.read_power()
        assert b == {"state": "low", "volts": 3.5}
    asyncio.run(go())


def test_quick_calibration_path_safety_levels_and_more(tmp_path):
    """Calibrazione rapida, percorso stimato, stop per distanza, livelli, classifiche, backup e cruscotto web."""
    import json
    import urllib.request
    from telekinetic_suite.ollie import report
    from telekinetic_suite.ollie.app import handle_key, save_reports, start_calibration, calibration_step
    from telekinetic_suite.ollie.web import WebDashboard

    async def go():
        cfg = Config()
        cfg.profiles_file = str(tmp_path / "profili.json")
        cfg.sessions_dir = str(tmp_path / "sessioni")
        cfg.levels_file = str(tmp_path / "livelli.json")
        cfg.drive.max_distance_m = 1.0
        cfg.drive.progressive = True
        st = _station(cfg)
        await st.pilot.ollie.connect()
        # calibrazione completa, poi rapida: la rapida tiene blink e testa della completa
        start_calibration(st, cfg)
        await loop([st], seconds=19, ui=False, cfg=cfg)
        full = json.loads((tmp_path / "profili.json").read_text())["Prova"]
        start_calibration(st, cfg, quick=True)
        assert st.calib.quick and [p[0] for p in st.calib.phases] == ["relax", "focus"]
        await loop([st], seconds=6, ui=False, cfg=cfg)
        assert st.calib is None
        quick = json.loads((tmp_path / "profili.json").read_text())["Prova"]
        assert quick.get("quick_at") and quick["blink_amp"] == full["blink_amp"] and quick["tilt_left"] == full["tilt_left"]
        # guida concentrata: percorso stimato e stop oltre 1 metro
        st.log = report.SessionLog("Prova", {"mode": "focus"})
        st.pos, st.far = [0.0, 0.0], False
        st.pilot.pause(False)
        web = WebDashboard(cfg, host="127.0.0.1", port=8791)
        await web.start()

        def script(t, stations):
            stations[0].sim_mode["focus"] = True
        await loop([st], seconds=14, ui=False, script=script, cfg=cfg, web=web)
        assert st.far and st.pilot.paused and st.log.events.get("far")
        assert st.log.distance > 0.9 and st.log.path_source == "stima"
        loop_ = asyncio.get_running_loop()
        page = await loop_.run_in_executor(None, lambda: urllib.request.urlopen("http://127.0.0.1:8791/").read().decode())
        assert "EventSource('/stato')" in page
        assert web.state["players"][0]["distance"] > 0.9
        req = urllib.request.Request("http://127.0.0.1:8791/tasto?k=c", method="POST")
        await loop_.run_in_executor(None, lambda: urllib.request.urlopen(req).read())
        assert web.read_keys() == ["c"]
        saved = save_reports([st], cfg, out=lambda *a: None)
        rep = json.loads((saved[0] / "report.json").read_text())
        assert rep["path"]["distance"] > 0.9 and rep["level"]["before"] == 1
        assert any("troppo lontano" in a for a in rep["alerts"])
        assert "<polyline" in (saved[0] / "report.html").read_text() and "Stampa" in (saved[0] / "report.html").read_text()
        board = await loop_.run_in_executor(None, lambda: urllib.request.urlopen("http://127.0.0.1:8791/classifica").read().decode())
        assert "Prova" in board
        await web.stop()
        # backup e ripristino in una cartella vuota
        z = report.backup(cfg, tmp_path / "b.zip")
        cfg2 = Config()
        cfg2.profiles_file, cfg2.levels_file, cfg2.sessions_dir = str(tmp_path / "p2.json"), str(tmp_path / "l2.json"), str(tmp_path / "s2")
        assert report.restore(cfg2, z) >= 3
        assert report.person_reports(cfg2.sessions_dir, "Prova") and "Prova" in json.loads((tmp_path / "p2.json").read_text())
        assert report.leaderboard(cfg.sessions_dir, cfg.levels_file)
    asyncio.run(go())
