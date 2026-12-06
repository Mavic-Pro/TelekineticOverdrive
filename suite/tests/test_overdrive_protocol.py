import struct

from telekinetic_suite.overdrive.car import TrackTracker
from telekinetic_suite.overdrive.car import protocol as P


def test_set_speed_layout():
    msg = P.set_speed(600, 1200)
    assert msg[0] == len(msg) - 1 == 6
    assert msg[1] == P.C2V_SET_SPEED
    assert struct.unpack("<hhB", msg[2:]) == (600, 1200, 0)


def test_change_lane_and_offset_sizes():
    assert P.change_lane(-22.5)[0] == 11
    assert P.set_offset_from_road_center(0.0)[0] == 5
    assert P.sdk_mode(True) == bytes([3, 0x90, 1, 1])
    assert P.turn(P.TURN_UTURN) == bytes([3, 0x32, 3, 0])


def test_lights_pattern_is_padded_to_three_channels():
    msg = P.engine_color(14, 0, 7)
    assert msg[0] == 17 and len(msg) == 18 and msg[2] == 3
    assert max(msg[3:]) <= P.MAX_LIGHT_INTENSITY


def test_decode_position_update():
    payload = struct.pack("<BBfHBBBHH", 5, 36, 22.5, 640, 0x40, 0, 0, 0, 640)
    msg = P.decode(bytes([len(payload) + 1, P.V2C_LOCALIZATION_POSITION_UPDATE]) + payload)
    assert isinstance(msg, P.PositionUpdate)
    assert (msg.road_piece_id, msg.speed_mm_s, msg.clockwise) == (36, 640, True)
    assert abs(msg.offset_mm - 22.5) < 1e-6


def test_decode_battery_and_unknown():
    assert P.decode(bytes([3, P.V2C_BATTERY_LEVEL_RESPONSE]) + struct.pack("<H", 3900)).level_mv == 3900
    assert isinstance(P.decode(bytes([1, 0x77])), P.Unknown)


def test_tracker_counts_laps_and_learns_layout():
    tr = TrackTracker()
    seq = [34, 33, 36, 17, 18, 39, 40, 20, 23, 34]
    t = 0.0
    laps = []
    for _ in range(3):
        for pid in seq[1:]:
            t += 0.6
            lap = tr.on_position(pid, t)
            if lap:
                laps.append(lap)
        seq = [34] + seq[1:]
    assert len(laps) == 2
    assert tr.layout == [33, 36, 17, 18, 39, 40, 20, 23, 34]
    assert abs(laps[0].time_s - 9 * 0.6) < 1e-6
