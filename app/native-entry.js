// Pacchetto dei pezzi nativi usati dalla pagina (npm run native-bundle): plugin Bluetooth LE, schermo acceso,
// file e condivisione (export dello storico e del report), sintesi vocale (telecronaca), Capacitor
import { BleClient, numberToUUID } from '@capacitor-community/bluetooth-le';
import { KeepAwake } from '@capacitor-community/keep-awake';
import { TextToSpeech } from '@capacitor-community/text-to-speech';
import { Filesystem, Directory, Encoding } from '@capacitor/filesystem';
import { Share } from '@capacitor/share';
import { Capacitor } from '@capacitor/core';
window.NativeBle = { BleClient, numberToUUID, KeepAwake, TextToSpeech, Filesystem, Directory, Encoding, Share, Capacitor };
