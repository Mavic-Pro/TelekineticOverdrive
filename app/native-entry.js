// Pacchetto dei pezzi nativi usati dalla pagina (npm run native-bundle): plugin Bluetooth LE, schermo acceso, Capacitor
import { BleClient, numberToUUID } from '@capacitor-community/bluetooth-le';
import { KeepAwake } from '@capacitor-community/keep-awake';
import { Capacitor } from '@capacitor/core';
window.NativeBle = { BleClient, numberToUUID, KeepAwake, Capacitor };
