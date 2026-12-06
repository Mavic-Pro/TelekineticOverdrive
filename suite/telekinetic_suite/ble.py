"""Aiuti comuni per il Bluetooth LE (bleak): collegamento con più tentativi e scrittura col tipo giusto.

Su Windows (e su molti telefoni) il primo collegamento a una fascia Muse o a un Ollie spesso scade:
la pila Bluetooth deve ancora trovare il dispositivo, o il dispositivo ha appena smesso di farsi
vedere. Riprovare dopo un attimo, con un tempo più lungo, di solito basta.
"""

from __future__ import annotations

import asyncio

CONNECT_TIMEOUT = 20.0
TRIES = 3


async def connect_client(address: str, lost=None, what: str = "dispositivo", log=None,
                         tries: int = TRIES, timeout: float = CONNECT_TIMEOUT):
    """Restituisce un ``BleakClient`` collegato; prova ``tries`` volte prima di arrendersi."""
    from bleak import BleakClient
    last: Exception | None = None
    for attempt in range(1, tries + 1):
        client = BleakClient(address, disconnected_callback=lost, timeout=timeout)
        try:
            await client.connect()
            return client
        except Exception as e:          # timeout, dispositivo non trovato, errore GATT
            last = e
            try:
                await client.disconnect()
            except Exception:
                pass
            if attempt < tries:
                if log:
                    log(f"{what} {address}: collegamento non riuscito ({_why(e)}), riprovo ({attempt + 1}/{tries})...")
                await asyncio.sleep(1.5)
    raise ConnectionError(f"{what} {address}: non risponde dopo {tries} tentativi ({_why(last)}). "
                          "È acceso, vicino e non collegato a un'altra app o al telefono?")


def _why(e: Exception | None) -> str:
    if e is None:
        return "timeout"
    return str(e) or type(e).__name__


def _props(client, uuid: str) -> list[str] | None:
    try:
        return list(client.services.get_characteristic(uuid).properties)
    except Exception:
        return None


async def write(client, uuid: str, data: bytes, prefer_response: bool = True) -> None:
    """Scrive con o senza risposta a seconda di quello che la caratteristica accetta davvero.

    Se si chiede una risposta a una caratteristica che non la prevede, su alcune pile Bluetooth
    la scrittura resta appesa fino al timeout."""
    props = _props(client, uuid)
    if props is None:
        response = prefer_response
    elif prefer_response:
        response = "write" in props or "write-without-response" not in props
    else:
        response = "write-without-response" not in props
    await client.write_gatt_char(uuid, data, response=response)
