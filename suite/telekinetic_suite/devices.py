"""Ricerca Bluetooth unica per i due giochi e assegnazione automatica dei dispositivi ai giocatori."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Found:
    muses: list[tuple[str, str]] = field(default_factory=list)     # (indirizzo, nome)
    spheros: list[tuple[str, str]] = field(default_factory=list)
    cars: list[tuple[str, str]] = field(default_factory=list)


async def scan_all(timeout: float = 6.0) -> Found:
    """Una sola scansione: fasce Muse, robot Sphero (Ollie, BB-8, SPRK+) e macchinine Anki Overdrive."""
    from bleak import BleakScanner

    from .ollie.sphero import NAME_PREFIXES
    from .overdrive.car.protocol import SERVICE_UUID
    seen = await BleakScanner.discover(timeout=timeout, return_adv=True)
    out = Found()
    cars = []
    for address, (device, adv) in seen.items():
        name = device.name or adv.local_name or ""
        uuids = [u.lower() for u in (adv.service_uuids or [])]
        if SERVICE_UUID in uuids:
            cars.append((adv.rssi or -999, address, name or "Anki"))
        elif name.lower().startswith("muse"):
            out.muses.append((address, name))
        elif name.startswith(NAME_PREFIXES):
            out.spheros.append((address, name))
    out.cars = [(a, n) for _, a, n in sorted(cars, reverse=True)]
    return out


AUTO = "automatico"


def label(address: str, name: str) -> str:
    return f"{name}  ({address})"


def address_of(choice: str) -> str:
    """"Muse-1234  (AA:BB:..)" → "AA:BB:.."; un indirizzo scritto a mano resta com'è."""
    c = choice.strip()
    if c.endswith(")") and "(" in c:
        return c[c.rindex("(") + 1:-1].strip()
    return c


def assign(choices: list[str], found: list[tuple[str, str]], fixed: dict[str, str]) -> list[str | None]:
    """Per ogni giocatore restituisce l'indirizzo del dispositivo, oppure None se non ce n'è uno libero.

    ``choices``: la scelta di ogni giocatore (``AUTO``, un'etichetta della ricerca o un indirizzo);
    ``fixed``: le scelte che non sono indirizzi (simulatore e simili) → valore da usare così com'è."""
    out: list[str | None] = []
    used = {address_of(c) for c in choices if c != AUTO and c not in fixed}
    for c in choices:
        if c in fixed:
            out.append(fixed[c])
        elif c != AUTO:
            out.append(address_of(c))
        else:
            free = next((a for a, _ in found if a not in used), None)
            if free:
                used.add(free)
            out.append(free)
    return out
