# PyInstaller: due eseguibili a file singolo.
#   Telekinetic.exe      interfaccia grafica (senza console)
#   telekinetic-cli.exe  riga di comando:  telekinetic-cli ollie play ... / telekinetic-cli overdrive run ...
# Uso:  pyinstaller packaging/telekinetic.spec --noconfirm
import os
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
ICON = os.path.join(SPECPATH, "telekinetic.ico")

datas = collect_data_files("telekinetic_suite")
binaries = []
hidden = (collect_submodules("telekinetic_suite") + collect_submodules("uvicorn") + collect_submodules("websockets")
          + collect_submodules("bleak") + ["pyttsx3.drivers", "pyttsx3.drivers.sapi5", "comtypes.client",
                                                        "qrcode", "qrcode.image.pil", "PIL.ImageTk", "PIL._tkinter_finder"])
for pkg in ("brainflow", "pylsl", "winrt"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass
for mod in ("winrt.windows.devices.bluetooth", "winrt.windows.devices.bluetooth.advertisement",
            "winrt.windows.devices.bluetooth.genericattributeprofile", "winrt.windows.devices.enumeration",
            "winrt.windows.devices.radios", "winrt.windows.foundation", "winrt.windows.foundation.collections",
            "winrt.windows.storage.streams"):
    try:
        hidden += collect_submodules(mod)
    except Exception:
        pass

EXCLUDES = ["matplotlib", "pandas", "IPython", "pytest", "PyQt5", "PySide6", "tensorflow", "torch", "opentelemetry"]


def build(script, name, console):
    a = Analysis([os.path.join(SPECPATH, script)], pathex=[ROOT], binaries=binaries, datas=datas,
                 hiddenimports=hidden, excludes=EXCLUDES, noarchive=False)
    pyz = PYZ(a.pure)
    return EXE(pyz, a.scripts, a.binaries, a.datas, [], name=name, console=console, icon=ICON,
               upx=False, runtime_tmpdir=None, version=None)


gui = build("gui_entry.py", "Telekinetic", console=False)
cli = build("cli_entry.py", "telekinetic-cli", console=True)
