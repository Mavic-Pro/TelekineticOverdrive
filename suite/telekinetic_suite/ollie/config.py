"""Configurazione. Ogni parametro ha un default; un file JSON (``--config mio.json``) sovrascrive solo
le chiavi che servono, per esempio::

    {"drive": {"max_speed": 0.5}, "players": [{"name": "Mattia", "muse": "auto", "ollie": "auto"}]}
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any


@dataclass
class MuseConfig:
    notch_hz: float = 50.0         # rete elettrica italiana (60 negli Stati Uniti)
    tilt_invert: bool = False      # inverti se inclinando a destra l'Ollie gira a sinistra
    pitch_invert: bool = False     # inverti se il "sì" col capo viene letto al contrario
    shake_axis: int = 2            # asse del giroscopio usato per il "no" (Muse 2)


@dataclass
class ControlConfig:
    tilt_threshold_deg: float = 14.0
    tilt_release_deg: float = 7.0
    nod_threshold_deg: float = 9.0
    shake_threshold_dps: float = 55.0
    stress_hr_rise_bpm: float = 10.0
    bad_channels_limit: int = 3


@dataclass
class FeatureConfig:
    window_s: float = 2.0
    step_s: float = 0.1
    hrv_window_s: float = 30.0
    blink_threshold_uv: float = 110.0
    jaw_threshold: float = 4.0
    double_blink_min_s: float = 0.12
    double_blink_max_s: float = 0.75
    eyes_closed_alpha_ratio: float = 1.6


@dataclass
class CalibrationConfig:
    relax_s: float = 20.0
    eyes_closed_s: float = 0.0     # 0 = fase saltata
    focus_s: float = 20.0
    gesture_s: float = 6.0
    sim_scale: float = 0.2         # nel simulatore dura il 20%


@dataclass
class DriveConfig:
    max_speed: float = 0.35        # frazione della velocità massima dell'Ollie (0-1)
    mode: str = "focus"            # "focus": la concentrazione accelera; "calm": la calma accelera
    steer_dps: float = 90.0        # gradi al secondo di sterzata con la testa tutta inclinata
    boost: float = 1.6             # moltiplicatore dello scatto (sì col capo)
    boost_s: float = 1.5
    spin_ms: int = 900             # durata della giravolta (doppio blink)
    color: bool = True             # colore dell'Ollie dal verde (calmo) al rosso (agitato)
    max_distance_m: float = 0.0    # sicurezza: oltre questa distanza dal punto di partenza si ferma (0 = nessun limite)
    progressive: bool = False      # allenamento progressivo: la velocità massima cresce col livello del giocatore
    quick_calibration: bool = False  # 20 secondi di calibrazione rapida a inizio partita (se ce n'è una salvata)
    voice: bool = False            # telecronaca vocale (pyttsx3, espeak, spd-say o say)
    ollie_cm_s: float = 450.0      # velocità dell'Ollie a tutto gas, per stimare il percorso
    game_mode: str = "free"        # free | race | zen | endurance (vedi modes.py)
    zen_target: float = 0.6        # zen: centro della fascia, in frazione della velocità massima
    zen_tolerance: float = 0.12    # zen: mezza larghezza della fascia
    zen_s: float = 120.0           # zen: durata
    endurance_decay: float = 0.04  # resistenza: quanto si svuota il serbatoio al secondo
    endurance_max_s: float = 600.0


@dataclass
class PlayerConfig:
    name: str = "Giocatore"
    muse: str = "auto"             # indirizzo Bluetooth, "auto" (il primo libero) o "sim"
    ollie: str = "auto"            # indirizzo Bluetooth, "auto" o "none"
    mode: str = ""                 # vuoto = quello di drive.mode


@dataclass
class Config:
    muse: MuseConfig = field(default_factory=MuseConfig)
    control: ControlConfig = field(default_factory=ControlConfig)
    features: FeatureConfig = field(default_factory=FeatureConfig)
    calibration: CalibrationConfig = field(default_factory=CalibrationConfig)
    drive: DriveConfig = field(default_factory=DriveConfig)
    profiles_file: str = "profili.json"   # calibrazioni salvate per nome
    sessions_dir: str = "sessioni"        # report di fine partita e storico per persona
    levels_file: str = "livelli.json"     # livello di ogni giocatore (allenamento progressivo)
    players: list = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        cfg = cls()
        if path:
            _merge(cfg, json.loads(Path(path).read_text(encoding="utf-8")))
        cfg.players = [p if isinstance(p, PlayerConfig) else PlayerConfig(**p) for p in cfg.players]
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
