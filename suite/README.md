# Telekinetic

**Telekinetic Ollie** e **Telekinetic Overdrive** in un unico pacchetto Python, con interfaccia grafica ed eseguibili per Windows.

- **Ollie**: guida uno Sphero Ollie (anche BB-8 e SPRK+) con una fascia Muse 2 o Muse 2016, in uno o due giocatori.
- **Overdrive**: guida una macchinina Anki Overdrive con il Muse 2, con dashboard web, modalità di gioco e report delle onde cerebrali.

Entrambi funzionano anche **senza hardware**, con il simulatore.

**Stato:** ✅ **Overdrive** funziona senza problemi con l'hardware vero. 🚧 **Ollie** è *work in progress* e può avere problemi.

## Eseguibili

Si scaricano dalla pagina *Releases* di [TelekineticOllie](https://github.com/Mavic-Pro/TelekineticOllie/releases/latest) o di [TelekineticOverdrive](https://github.com/Mavic-Pro/TelekineticOverdrive/releases/latest): i file sono gli stessi.

| File | Cosa fa |
|---|---|
| [`Telekinetic.exe`](https://github.com/Mavic-Pro/TelekineticOverdrive/releases/latest/download/Telekinetic.exe) | Windows, interfaccia grafica: doppio clic e parti |
| [`telekinetic-cli.exe`](https://github.com/Mavic-Pro/TelekineticOverdrive/releases/latest/download/telekinetic-cli.exe) | Windows, gli stessi comandi da riga di comando |
| [`Telekinetic.apk`](https://github.com/Mavic-Pro/TelekineticOverdrive/releases/latest/download/Telekinetic.apk) | Android 7 o successivo: i due giochi in un'unica app (vedi `android-app/README.md`) |

Per ricrearli dai sorgenti, i comandi sono più sotto: finiscono in `dist/`.

Non serve Python. Al primo avvio Windows SmartScreen può avvisare che l'app non è firmata: *Ulteriori informazioni → Esegui comunque*. Su Android l'APK va installato consentendo le *origini sconosciute*: è firmato con la chiave di debug.

Profili, calibrazioni, sessioni e report dell'interfaccia grafica vanno in **`Documenti\Telekinetic`**. Per cambiare cartella imposta la variabile d'ambiente `TELEKINETIC_HOME`. Il pulsante *Apri la cartella dei dati* sta in *📊 Storico e report*.

## Interfaccia grafica

Al primo avvio si apre la guida a slide **Come si gioca**:
- spiega cosa serve, la calibrazione, i comandi con la mente di Ollie e di Overdrive, la mira dell'Ollie, i tasti, il cruscotto, le modalità e la sicurezza;
- si scorre con *Avanti* / *Indietro* o con le frecce;
- togliendo la spunta *Mostra all'avvio* non compare più, ma si riapre sempre da *❓ Come si gioca*.

La finestra principale ha solo l'essenziale:
1. il gioco, **Telekinetic Ollie** o **Telekinetic Overdrive**;
2. **1 giocatore** o **2 giocatori**, con i nomi;
3. la **modalità**, la stessa nei due giochi: *Libera*, *Gara*, *Zen*, *Resistenza del focus*. Con Overdrive e un giocatore c'è anche il *Duello contro l'IA*;
   con Overdrive c'è anche la **difficoltà**: *Facile* (parte subito), *Media* (per partire tieni alta la concentrazione per 2 s, se cali troppo si spegne) e *Difficile* (molta concentrazione per 4 s, si spegne appena cali, testa inclinata di più per cambiare corsia);
4. **▶ GIOCA**: cerca da solo via Bluetooth le fasce Muse e i robot o le macchinine, dà a ogni giocatore il primo dispositivo libero e parte. Se manca qualcosa chiede se usare il simulatore al suo posto o se cercare di nuovo. *Senza hardware* usa subito fascia e robot simulati.

Poi il gioco si apre da solo, senza scrivere indirizzi:
- **Ollie**: si apre la finestra della partita, con concentrazione, calma, velocità, bussola, percorso, istruzioni di calibrazione, risultato della modalità e pulsanti del simulatore.
- **Overdrive**: il cruscotto si apre in una finestra a sé (Edge o Chrome in modalità app, altrimenti il browser predefinito), già impostato con nomi, modalità e giri. Con due giocatori si apre la pagina comune della gara a due.
- In entrambi i casi un **codice QR** porta il cruscotto sul telefono o sul tablet (stessa rete Wi-Fi).
- *Fine partita* ferma tutto e salva i report; *STOP* ferma subito i robot.

Con due giocatori ogni modalità è una sfida e alla fine si sa chi ha vinto:
- *Gara*: vince il tempo migliore. Con Ollie ognuno preme *Arrivato* al traguardo; con Overdrive vince chi completa per primo i giri.
- *Zen*: vince chi resta di più nella fascia di velocità.
- *Resistenza del focus*: il serbatoio si svuota col tempo, e più in fretta se ti distrai; vince chi fa più strada.
- *Libera*: con Overdrive vince chi fa più giri.

**⚙ Opzioni avanzate…** apre una finestra a parte con tutto il resto. Ogni etichetta sta a sinistra del suo comando:
- accelera con la concentrazione o con la calma; velocità massima; rete elettrica 50/60 Hz;
- rifai la calibrazione, calibrazione rapida, telecronaca vocale, allenamento progressivo, cruscotto sul telefono;
- dispositivi di ogni giocatore (*automatico*, simulatore o uno preciso trovato con *Cerca*);
- solo Ollie: distanza massima;
- solo Overdrive: giri, avversaria IA per il duello, modello del Muse, porta del dongle BLED112, porta del cruscotto;
- file di configurazione.

**📊 Storico e report**: storico di un giocatore, ultimo report e classifiche (Ollie), backup, ripristino e cartella dei dati. Il *Registro dei messaggi*, chiuso all'apertura, mostra i dettagli tecnici.

Note per la gara a due con Overdrive:
- ognuno ha anche la sua dashboard completa, su `/g1/` e `/g2/` (link dalla pagina comune): calibrazione, simulatore, report e storico;
- il programma controlla che fasce e macchinine non siano condivise. LSL non va bene per due giocatori: serve BrainFlow;
- nel simulatore le due macchinine corrono sulla stessa pista, in corsie diverse.

## Riga di comando

```text
telekinetic                         # interfaccia grafica
telekinetic ollie scan
telekinetic ollie play -p "Mattia,auto,auto" -p "Giulia,auto,auto"
telekinetic ollie play -p "Prova,sim,fake"
telekinetic ollie play -p "Anna,sim,fake" -p "Bruno,sim,fake" --modalita zen
telekinetic ollie storico Mattia --apri
telekinetic overdrive run --sim
telekinetic overdrive run --muse brainflow --car ble
telekinetic overdrive storico Mattia
telekinetic overdrive run --sim --giocatori 2      # gara a due simulata
telekinetic overdrive run --giocatori 2 --muse brainflow --mac AA:.. --mac2 BB:.. --car ble:11:.. --car2 ble:22:..
```

Nel file di configurazione la gara a due si imposta con `"players": 2` e con `"player2"`, che contiene solo ciò che cambia per il secondo giocatore. Per esempio: `{"players": 2, "player2": {"muse": {"mac_address": "BB:.."}, "car": {"address": "22:.."}}}`.

Con l'exe al posto di `telekinetic` si scrive `telekinetic-cli.exe`. Da riga di comando i dati restano nella cartella corrente, come nei progetti originali.

## Da sorgente

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[all,dev]"
telekinetic            # oppure: python -m telekinetic_suite
pytest                 # 39 test, senza hardware
```

## Ricostruire gli exe

```bash
pip install -e ".[all,build]"
pyinstaller packaging/telekinetic.spec --noconfirm
```

Il file `packaging/telekinetic.spec` crea i due eseguibili a file singolo in `dist/`. Dentro ci sono BrainFlow (con le sue DLL), bleak/WinRT, pylsl, pyttsx3 e qrcode/Pillow.

L'APK si ricostruisce da `android-app/` (Node, JDK e Android SDK): le istruzioni sono in `android-app/README.md`.

FastAPI è fissata sotto la 0.129: le versioni più recenti, con opentelemetry 1.46, rompono la dashboard Overdrive.

## Struttura

```text
telekinetic_suite/
  cli.py          punto d'ingresso unico (gui | ollie | overdrive)
  gui.py          interfaccia grafica (Tkinter)
  devices.py      ricerca Bluetooth unica e assegnazione dei dispositivi ai giocatori
  paths.py        cartella dei dati, risorse, finestra del cruscotto
  ollie/          Telekinetic Ollie   (era il pacchetto telekinetic_ollie)
    gui_runner.py la partita pilotata dalla finestra invece che dal terminale
    modes.py      modalità Gara, Zen e Resistenza del focus, con vincitore
  overdrive/      Telekinetic Overdrive (era il pacchetto telekinetic)
    game/duo.py   la gara a due: due motori, partenza insieme, vincitore
packaging/        spec di PyInstaller, icona, script d'ingresso
tests/            i test dei due progetti
android-app/      l'app Android unica (Capacitor) con i due giochi
```

Non è un dispositivo medico. Licenza MIT.
