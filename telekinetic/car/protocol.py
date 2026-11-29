"""Protocollo Bluetooth delle macchinine Anki Drive / Overdrive.

Basato sull'SDK pubblicato da Anki (drive-sdk, ``protocol.h``). Ogni messaggio è
``[lunghezza, id, payload...]``, dove la lunghezza conta i byte dopo il primo.
Tutti i campi multibyte sono little-endian.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

SERVICE_UUID = "be15beef-6186-407e-8381-0bd89c4d8df4"
READ_CHAR_UUID = "be15bee0-6186-407e-8381-0bd89c4d8df4"   # notifiche dalla macchinina
WRITE_CHAR_UUID = "be15bee1-6186-407e-8381-0bd89c4d8df4"  # comandi verso la macchinina

# id dei messaggi
C2V_DISCONNECT = 0x0D
C2V_PING_REQUEST = 0x16
V2C_PING_RESPONSE = 0x17
C2V_VERSION_REQUEST = 0x18
V2C_VERSION_RESPONSE = 0x19
C2V_BATTERY_LEVEL_REQUEST = 0x1A
V2C_BATTERY_LEVEL_RESPONSE = 0x1B
C2V_SET_LIGHTS = 0x1D
C2V_SET_SPEED = 0x24
C2V_CHANGE_LANE = 0x25
C2V_CANCEL_LANE_CHANGE = 0x26
V2C_LOCALIZATION_POSITION_UPDATE = 0x27
V2C_LOCALIZATION_TRANSITION_UPDATE = 0x29
V2C_LOCALIZATION_INTERSECTION_UPDATE = 0x2A
V2C_VEHICLE_DELOCALIZED = 0x2B
C2V_SET_OFFSET_FROM_ROAD_CENTER = 0x2C
V2C_OFFSET_FROM_ROAD_CENTER_UPDATE = 0x2D
C2V_TURN = 0x32
C2V_LIGHTS_PATTERN = 0x33
C2V_SET_CONFIG_PARAMS = 0x45
C2V_SDK_MODE = 0x90

SDK_OPTION_OVERRIDE_LOCALIZATION = 0x01

TURN_NONE, TURN_LEFT, TURN_RIGHT, TURN_UTURN, TURN_UTURN_JUMP = range(5)
TRIGGER_IMMEDIATE, TRIGGER_INTERSECTION = 0, 1

# luci
LIGHT_RED, LIGHT_TAIL, LIGHT_BLUE, LIGHT_GREEN, LIGHT_FRONTL, LIGHT_FRONTR = range(6)
EFFECT_STEADY, EFFECT_FADE, EFFECT_THROB, EFFECT_FLASH, EFFECT_RANDOM = range(5)
MAX_LIGHT_INTENSITY = 14

# id dei pezzi di pista Overdrive più comuni (verificati dalla community; configurabili)
PIECE_START = 33
PIECE_FINISH = 34
CURVE_PIECES = {17, 18, 20, 23}
STRAIGHT_PIECES = {36, 39, 40, 48, 51}


def _msg(msg_id: int, payload: bytes = b"") -> bytes:
    return bytes([len(payload) + 1, msg_id]) + payload


def sdk_mode(on: bool = True, flags: int = SDK_OPTION_OVERRIDE_LOCALIZATION) -> bytes:
    return _msg(C2V_SDK_MODE, struct.pack("<BB", 1 if on else 0, flags))


def set_speed(speed_mm_s: int, accel_mm_s2: int = 1000, respect_limit: bool = False) -> bytes:
    speed_mm_s = int(max(-32768, min(32767, speed_mm_s)))
    accel_mm_s2 = int(max(0, min(32767, accel_mm_s2)))
    return _msg(C2V_SET_SPEED, struct.pack("<hhB", speed_mm_s, accel_mm_s2, 1 if respect_limit else 0))


def set_offset_from_road_center(offset_mm: float = 0.0) -> bytes:
    return _msg(C2V_SET_OFFSET_FROM_ROAD_CENTER, struct.pack("<f", float(offset_mm)))


def change_lane(offset_mm: float, h_speed: int = 400, h_accel: int = 2000,
                hop_intent: int = 0, tag: int = 0) -> bytes:
    return _msg(C2V_CHANGE_LANE, struct.pack("<HHfBB", int(h_speed), int(h_accel),
                                             float(offset_mm), hop_intent, tag & 0xFF))


def cancel_lane_change() -> bytes:
    return _msg(C2V_CANCEL_LANE_CHANGE)


def turn(kind: int = TURN_UTURN, trigger: int = TRIGGER_IMMEDIATE) -> bytes:
    return _msg(C2V_TURN, struct.pack("<BB", kind, trigger))


def battery_request() -> bytes:
    return _msg(C2V_BATTERY_LEVEL_REQUEST)


def ping() -> bytes:
    return _msg(C2V_PING_REQUEST)


def version_request() -> bytes:
    return _msg(C2V_VERSION_REQUEST)


def disconnect() -> bytes:
    return _msg(C2V_DISCONNECT)


def lights_pattern(configs: list[tuple[int, int, int, int, int]]) -> bytes:
    """Fino a 3 canali: (canale, effetto, inizio, fine, cicli_ogni_10_s)."""
    configs = list(configs)[:3]
    payload = bytes([len(configs)])
    for ch, effect, start, end, cycles in configs:
        payload += struct.pack("<BBBBB", ch, effect,
                               min(start, MAX_LIGHT_INTENSITY), min(end, MAX_LIGHT_INTENSITY), cycles)
    payload += b"\x00" * (5 * (3 - len(configs)))
    return _msg(C2V_LIGHTS_PATTERN, payload)


def engine_color(r: int, g: int, b: int, effect: int = EFFECT_STEADY, cycles: int = 0) -> bytes:
    """Colore dei LED del "motore" (0..14 per canale)."""
    if effect == EFFECT_STEADY:
        return lights_pattern([(LIGHT_RED, EFFECT_STEADY, r, r, 0), (LIGHT_GREEN, EFFECT_STEADY, g, g, 0),
                               (LIGHT_BLUE, EFFECT_STEADY, b, b, 0)])
    return lights_pattern([(LIGHT_RED, effect, 0, r, cycles), (LIGHT_GREEN, effect, 0, g, cycles),
                           (LIGHT_BLUE, effect, 0, b, cycles)])


# ---------------------------------------------------------------------- decodifica
@dataclass
class PositionUpdate:
    location_id: int
    road_piece_id: int
    offset_mm: float
    speed_mm_s: int
    parsing_flags: int
    clockwise: bool


@dataclass
class TransitionUpdate:
    road_piece_idx: int
    road_piece_idx_prev: int
    offset_mm: float
    left_wheel_dist_cm: int | None = None
    right_wheel_dist_cm: int | None = None


@dataclass
class Battery:
    level_mv: int


@dataclass
class Delocalized:
    pass


@dataclass
class OffsetUpdate:
    offset_mm: float
    lane_change_id: int


@dataclass
class Unknown:
    msg_id: int
    payload: bytes


def decode(data: bytes):
    """Decodifica una notifica della macchinina; ritorna una dataclass o ``Unknown``."""
    if len(data) < 2:
        return Unknown(-1, bytes(data))
    msg_id, p = data[1], bytes(data[2:])
    try:
        if msg_id == V2C_LOCALIZATION_POSITION_UPDATE and len(p) >= 10:
            loc, piece, off, spd, flags = struct.unpack_from("<BBfHB", p)
            # bit 0x40 dei parsing_flags: verso di percorrenza del pezzo (oraria/antioraria)
            return PositionUpdate(loc, piece, off, spd, flags, bool(flags & 0x40))
        if msg_id == V2C_LOCALIZATION_TRANSITION_UPDATE and len(p) >= 6:
            idx, prev, off = struct.unpack_from("<bbf", p)
            lw = p[16] if len(p) > 16 else None
            rw = p[17] if len(p) > 17 else None
            return TransitionUpdate(idx, prev, off, lw, rw)
        if msg_id == V2C_BATTERY_LEVEL_RESPONSE and len(p) >= 2:
            return Battery(struct.unpack_from("<H", p)[0])
        if msg_id == V2C_VEHICLE_DELOCALIZED:
            return Delocalized()
        if msg_id == V2C_OFFSET_FROM_ROAD_CENTER_UPDATE and len(p) >= 5:
            off, lid = struct.unpack_from("<fB", p)
            return OffsetUpdate(off, lid)
    except struct.error:
        pass
    return Unknown(msg_id, p)


def piece_kind(piece_id: int) -> str:
    if piece_id in (PIECE_START, PIECE_FINISH):
        return "start"
    if piece_id in CURVE_PIECES:
        return "curve"
    return "straight"
