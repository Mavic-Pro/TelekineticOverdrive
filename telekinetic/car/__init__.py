from .base import Car, CarState, LapRecord, TrackTracker
from .sim_car import DEFAULT_LAYOUT, SimCar, SimTrack


def create_car(spec: str, cfg, role: str = "player", name: str = "", track: SimTrack | None = None,
               start_mm: float = 0.0, start_lane: int | None = None) -> Car:
    """``spec``: "sim", "ble" (prima trovata) oppure "ble:<indirizzo>"."""
    c = cfg.control
    lane = c.start_lane if start_lane is None else start_lane
    if spec == "sim":
        return SimCar(name or ("IA" if role == "ai" else "Tu"), role, track, c.lanes_mm, lane, start_mm)
    if spec.startswith("ble"):
        from .ble_car import BleCar
        address = spec.split(":", 1)[1] if ":" in spec else cfg.car.address
        return BleCar(address, name or ("IA" if role == "ai" else "Overdrive"), role, c.lanes_mm, lane,
                      cfg.car.connect_timeout_s)
    raise ValueError(f"Macchinina sconosciuta: {spec}")


__all__ = ["Car", "CarState", "DEFAULT_LAYOUT", "LapRecord", "SimCar", "SimTrack", "TrackTracker",
           "create_car"]
