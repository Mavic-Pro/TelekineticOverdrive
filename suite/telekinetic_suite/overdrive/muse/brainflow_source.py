"""Muse 2 reale via BrainFlow (Bluetooth nativo, o dongle BLED112)."""

from __future__ import annotations

import time

import numpy as np

from .base import MuseSource

_BOARDS = {
    "muse2": ("MUSE_2_BOARD", "p51"),          # 4 EEG + IMU + PPG
    "muse2_bled": ("MUSE_2_BLED_BOARD", "p51"),
    "muse_s": ("MUSE_S_BOARD", "p61"),
}


class BrainFlowMuse(MuseSource):
    name = "brainflow"

    def __init__(self, board: str = "muse2", mac_address: str = "", serial_port: str = "",
                 enable_ppg: bool = True, timeout: int = 20):
        super().__init__()
        try:
            from brainflow.board_shim import (BoardIds, BoardShim, BrainFlowInputParams,
                                              BrainFlowPresets)
        except ImportError as exc:  # pragma: no cover - dipende dall'installazione
            raise RuntimeError(
                "BrainFlow non è installato: pip install 'telekinetic-overdrive[muse]'") from exc
        self._BoardShim = BoardShim
        self._presets = BrainFlowPresets
        if board not in _BOARDS:
            raise ValueError(f"Board sconosciuta: {board} (scegli tra {list(_BOARDS)})")
        id_name, ppg_preset = _BOARDS[board]
        self.board_id = getattr(BoardIds, id_name).value
        params = BrainFlowInputParams()
        params.mac_address = mac_address
        params.serial_port = serial_port
        params.timeout = timeout
        if enable_ppg:
            params.other_info = ppg_preset
        self._params = params
        self.enable_ppg = enable_ppg
        self.board = BoardShim(self.board_id, params)
        P = BrainFlowPresets
        d = BoardShim.get_board_descr
        self._eeg_rows = d(self.board_id, P.DEFAULT_PRESET)["eeg_channels"][:4]
        self._eeg_ts = d(self.board_id, P.DEFAULT_PRESET)["timestamp_channel"]
        aux = d(self.board_id, P.AUXILIARY_PRESET)
        self._acc_rows, self._gyro_rows, self._aux_ts = (
            aux["accel_channels"], aux["gyro_channels"], aux["timestamp_channel"])
        anc = d(self.board_id, P.ANCILLARY_PRESET)
        self._ppg_rows, self._anc_ts = anc["ppg_channels"], anc["timestamp_channel"]
        # BrainFlow usa l'ora unix: la convertiamo nel tempo monotono dell'engine
        self._clock_offset = time.time() - time.monotonic()

    def start(self) -> None:
        self.status = "connessione al Muse..."
        self.board.prepare_session()
        if self.enable_ppg:
            try:
                self.board.config_board("p50")
            except Exception:
                pass  # il preset in other_info di solito basta già
        self.board.start_stream(45000)
        self.connected = True
        self.status = "Muse connesso"

    def _pull(self, preset) -> np.ndarray:
        return self.board.get_board_data(preset=preset)

    def poll(self) -> None:
        if not self.connected:
            return
        P = self._presets
        try:
            eeg = self._pull(P.DEFAULT_PRESET)
            aux = self._pull(P.AUXILIARY_PRESET)
            anc = self._pull(P.ANCILLARY_PRESET) if self.enable_ppg else np.zeros((0, 0))
        except Exception as exc:  # disconnessione o errore BLE
            self.connected = False
            self.status = f"errore Muse: {exc}"
            return
        off = self._clock_offset
        if eeg.size:
            self._emit("eeg", eeg[self._eeg_rows].T, eeg[self._eeg_ts] - off)
        if aux.size:
            self._emit("acc", aux[self._acc_rows].T, aux[self._aux_ts] - off)
            self._emit("gyro", aux[self._gyro_rows].T, aux[self._aux_ts] - off)
        if anc.size:
            ppg = anc[self._ppg_rows].T
            if ppg.shape[1] < 3:
                ppg = np.pad(ppg, ((0, 0), (0, 3 - ppg.shape[1])))
            self._emit("ppg", ppg[:, :3], anc[self._anc_ts] - off)

    def stop(self) -> None:
        try:
            if self.board.is_prepared():
                self.board.stop_stream()
                self.board.release_session()
        except Exception:
            pass
        self.connected = False
        self.status = "Muse disconnesso"
