"""Configurazione centralizzata.

Tutti i parametri hanno un default sensato; si possono sovrascrivere con un file
JSON (``--config mio.json``) che contiene solo le chiavi da cambiare, ad esempio::

    {"control": {"max_speed": 1100}, "muse": {"source": "brainflow"}}
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any


@dataclass
class MuseConfig:
    source: str = "sim"            # "sim" | "brainflow" | "lsl"
    board: str = "muse2"           # "muse2" | "muse2_bled" | "muse_s"
    mac_address: str = ""          # vuoto = primo Muse trovato
    serial_port: str = ""          # solo per il dongle BLED112
    notch_hz: float = 50.0         # rete elettrica italiana
    enable_ppg: bool = True
    tilt_invert: bool = False      # inverti se inclinando a destra la macchinina va a sinistra


@dataclass
class CarConfig:
    source: str = "sim"            # "sim" | "ble"
    address: str = ""              # vuoto = prima macchinina Anki trovata
    ai_car: str = ""               # "" | "sim" | "ble:<indirizzo>" (avversaria per il duello)
    connect_timeout_s: float = 15.0


@dataclass
class ControlConfig:
    # velocità in mm/s (le Overdrive vanno bene tra ~250 e ~1200)
    min_speed: int = 250
    max_speed: int = 900
    hard_speed_cap: int = 1200     # mai oltre, qualunque cosa succeda
    accel: int = 1200              # mm/s^2, accelerazione inviata alla macchinina
    drive_with: str = "focus"      # "focus": la concentrazione accelera; "calm": la calma accelera
    difficulty: str = "facile"     # "facile" | "media" | "difficile" (vedi game/controller.py)
    focus_weight: float = 1.0
    relax_weight: float = 0.8
    drive_smoothing: float = 0.35  # EMA sul comando (0 = nessuno, 1 = congelato)
    speed_send_threshold: int = 25  # invia una nuova velocità solo se cambia di almeno tanto
    speed_resend_s: float = 1.0
    # corsie: offset dal centro strada in mm (4 corsie Overdrive)
    lanes_mm: list[float] = field(default_factory=lambda: [-67.5, -22.5, 22.5, 67.5])
    start_lane: int = 1
    lane_invert: bool = False      # inverti se la macchinina cambia corsia dal lato sbagliato
    lane_change_speed: int = 400
    lane_change_accel: int = 2000
    tilt_threshold_deg: float = 15.0
    tilt_release_deg: float = 7.0
    lane_cooldown_s: float = 0.8
    # turbo con doppio blink
    turbo_boost: int = 250
    turbo_duration_s: float = 2.0
    turbo_cooldown_s: float = 5.0
    energy_enabled: bool = True
    turbo_energy_cost: float = 35.0
    calm_energy_rate: float = 8.0  # energia/secondo quando sei molto rilassato
    calm_energy_threshold: float = 0.65
    # mascella serrata
    brake_hold_s: float = 1.5      # dopo la frenata resta fermo almeno tanto
    uturn_enabled: bool = True     # sperimentale: dipende dal firmware della macchinina
    uturn_clench_s: float = 1.2    # mascella serrata così a lungo = inversione a U
    uturn_cooldown_s: float = 6.0
    # occhi chiusi = cruise control
    cruise_min_closed_s: float = 1.0
    cruise_max_s: float = 8.0
    # stress = battito sopra la tua baseline
    stress_hr_rise_bpm: float = 12.0
    stress_sustain_s: float = 3.0
    stress_penalty: float = 0.4    # frazione di velocità persa
    stress_penalty_s: float = 2.0
    stress_cooldown_s: float = 8.0
    # sicurezza segnale
    bad_channels_limit: int = 3
    signal_loss_grace_s: float = 1.0
    signal_loss_stop_s: float = 3.0
    leds_enabled: bool = True


@dataclass
class FeatureConfig:
    window_s: float = 2.0
    step_s: float = 0.25
    hrv_window_s: float = 30.0
    blink_threshold_uv: float = 110.0   # sostituito dalla calibrazione se disponibile
    jaw_threshold: float = 4.0          # multipli della baseline EMG
    double_blink_min_s: float = 0.12
    double_blink_max_s: float = 0.75
    eyes_closed_alpha_ratio: float = 1.6


@dataclass
class CalibrationConfig:
    relax_s: float = 45.0        # rilassato a occhi aperti
    eyes_closed_s: float = 20.0  # occhi chiusi (per il cruise control)
    focus_s: float = 60.0        # calcoli a mente
    gesture_s: float = 10.0      # doppi blink, mascella, testa a sx/dx
    sim_scale: float = 0.15   # nel simulatore la calibrazione dura il 15%


@dataclass
class GameConfig:
    mode: str = "free"        # free | time_trial | zen | duel | endurance
    laps: int = 5
    zen_target_speed: int = 550
    zen_tolerance: int = 90
    endurance_decay: float = 0.04   # quanto il focus "si consuma" al secondo
    ai_difficulty: float = 0.6      # 0 = lenta, 1 = velocissima
    max_duration_s: float = 600.0
    progressive: bool = False       # allenamento progressivo: la velocità massima cresce col livello del giocatore
    low_battery_mv: int = 3550      # sotto questa tensione avvisa che la macchinina va messa in carica


@dataclass
class WebConfig:
    host: str = "0.0.0.0"     # 0.0.0.0 = visibile anche dal telefono in rete locale
    port: int = 8000
    broadcast_hz: float = 10.0


@dataclass
class Config:
    muse: MuseConfig = field(default_factory=MuseConfig)
    car: CarConfig = field(default_factory=CarConfig)
    control: ControlConfig = field(default_factory=ControlConfig)
    features: FeatureConfig = field(default_factory=FeatureConfig)
    calibration: CalibrationConfig = field(default_factory=CalibrationConfig)
    game: GameConfig = field(default_factory=GameConfig)
    web: WebConfig = field(default_factory=WebConfig)
    data_dir: str = "data"
    # gara a due: le impostazioni del secondo giocatore che cambiano rispetto al primo, per esempio
    # {"muse": {"mac_address": "00:55:DA:..."}, "car": {"address": "..."}}
    players: int = 1
    player2: dict = field(default_factory=dict)

    def for_player2(self) -> "Config":
        """Configurazione del secondo giocatore: la stessa del primo, con le chiavi di ``player2`` sopra."""
        import copy
        cfg = copy.deepcopy(self)
        cfg.player2 = {}
        cfg.players = 1
        cfg.car.ai_car = ""
        _merge(cfg, copy.deepcopy(self.player2))
        return cfg

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        cfg = cls()
        if path:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            _merge(cfg, data)
        return cfg


def _merge(obj: Any, data: dict[str, Any]) -> None:
    names = {f.name for f in fields(obj)}
    for key, value in data.items():
        if key not in names:
            raise KeyError(f"Chiave di configurazione sconosciuta: {key}")
        current = getattr(obj, key)
        if is_dataclass(current) and isinstance(value, dict):
            _merge(current, value)
        else:
            setattr(obj, key, value)
