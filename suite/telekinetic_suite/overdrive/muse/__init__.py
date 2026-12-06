from .base import EEG_CHANNELS, EEG_FS, IMU_FS, PPG_FS, MuseSource, RingBuffer, SignalBuffers
from .sim_source import MentalState, SimulatedMuse


def create_source(cfg) -> MuseSource:
    """Crea la sorgente indicata in ``cfg.muse.source``."""
    src = cfg.muse.source
    if src == "sim":
        return SimulatedMuse(autopilot=False)
    if src == "brainflow":
        from .brainflow_source import BrainFlowMuse
        return BrainFlowMuse(board=cfg.muse.board, mac_address=cfg.muse.mac_address,
                             serial_port=cfg.muse.serial_port, enable_ppg=cfg.muse.enable_ppg)
    if src == "lsl":
        from .lsl_source import LSLMuse
        return LSLMuse()
    raise ValueError(f"Sorgente Muse sconosciuta: {src}")


__all__ = ["EEG_CHANNELS", "EEG_FS", "IMU_FS", "PPG_FS", "MentalState", "MuseSource",
           "RingBuffer", "SignalBuffers", "SimulatedMuse", "create_source"]
