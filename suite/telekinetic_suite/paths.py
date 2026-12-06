"""Dove l'interfaccia grafica salva profili, calibrazioni, sessioni e report."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def data_home() -> Path:
    """``%TELEKINETIC_HOME%`` se impostata, altrimenti ``Documenti/Telekinetic``."""
    env = os.environ.get("TELEKINETIC_HOME")
    if env:
        p = Path(env).expanduser()
    else:
        docs = Path.home() / "Documents"
        p = (docs if docs.is_dir() else Path.home()) / "Telekinetic"
    p.mkdir(parents=True, exist_ok=True)
    return p


def resource(name: str) -> Path:
    """File distribuito col pacchetto (funziona anche dentro l'exe di PyInstaller)."""
    base = Path(getattr(sys, "_MEIPASS", "")) / "telekinetic_suite" if hasattr(sys, "_MEIPASS") else Path(__file__).parent
    return base / name


def open_path(path: str | Path) -> None:
    """Apre un file o una cartella con il programma predefinito del sistema."""
    path = str(path)
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        import subprocess
        subprocess.Popen(["open", path])
    else:
        import subprocess
        subprocess.Popen(["xdg-open", path])


def _app_browsers() -> list[str]:
    import shutil
    if not sys.platform.startswith("win"):
        return [p for p in (shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("microsoft-edge")) if p]
    roots = [os.environ.get(k, "") for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
    out = []
    for r in roots:
        for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            p = Path(r) / rel
            if r and p.exists():
                out.append(str(p))
    return out


def open_app_window(url: str, size: tuple[int, int] = (1400, 900)) -> None:
    """Apre una pagina in una finestra a sé, senza barra degli indirizzi (Edge o Chrome in modalità app).

    Se non c'è né Edge né Chrome usa il browser predefinito: in ogni caso nessuno deve digitare l'indirizzo."""
    import subprocess
    import webbrowser
    for exe in _app_browsers():
        try:
            profile = data_home() / ".finestra-dashboard"
            subprocess.Popen([exe, f"--app={url}", f"--window-size={size[0]},{size[1]}", "--no-first-run",
                              "--no-default-browser-check", f"--user-data-dir={profile}"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            continue
    webbrowser.open(url)


def lan_ip() -> str:
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"
