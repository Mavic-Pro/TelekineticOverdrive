# TelekineticOverdrive

Guida una macchinina **Anki Overdrive** con la mente, usando un **Muse 2**.
Più ti concentri, più la macchinina accelera. Se ti rilassi, rallenta. Inclinando la
testa cambi corsia. A fine partita trovi un report dettagliato di cosa hanno fatto il
tuo cervello e il tuo cuore, pezzo di pista per pezzo di pista. Tutto si controlla da una
dashboard web, che puoi aprire anche dal telefono.

C'è un **simulatore completo** sia del Muse sia della pista, così puoi provare tutto
anche senza hardware.

> **Stato**
> - ✅ **Telekinetic Overdrive** funziona senza problemi con Muse 2 e macchinine Anki Overdrive vere.
> - 🚧 **Telekinetic Ollie** è in sviluppo (*work in progress*) e può avere problemi.

## ⬇️ Scarica e gioca

Non serve installare Python: scarichi un file e giochi. **Telekinetic** contiene **Telekinetic Ollie** e **Telekinetic Overdrive**, con gli stessi comandi con la mente, le stesse modalità e il gioco a uno o due giocatori.

| | Download | Per cosa |
|---|---|---|
| 🪟 **Windows** | [**Telekinetic.exe**](https://github.com/Mavic-Pro/TelekineticOverdrive/releases/latest/download/Telekinetic.exe) (101 MB) | interfaccia grafica: doppio clic e giochi |
| 📱 **Android** | [**Telekinetic.apk**](https://github.com/Mavic-Pro/TelekineticOverdrive/releases/latest/download/Telekinetic.apk) (5 MB) | i due giochi sul telefono, Android 7 o successivo |
| ⌨️ Windows, riga di comando | [telekinetic-cli.exe](https://github.com/Mavic-Pro/TelekineticOverdrive/releases/latest/download/telekinetic-cli.exe) (101 MB) | gli stessi comandi da terminale |

Tutti i file e le note di versione sono nella pagina [**Releases**](https://github.com/Mavic-Pro/TelekineticOverdrive/releases/latest).

- **Windows**: al primo avvio SmartScreen può avvisare che l'app non è firmata. Fai clic su *Ulteriori informazioni → Esegui comunque*.
- **Android**: apri l'APK sul telefono e consenti l'installazione da *origini sconosciute* (l'app è firmata con la chiave di debug). Concedi i permessi Bluetooth e posizione quando li chiede.
- Prima di giocare **scollega la fascia Muse e il robot o la macchinina dalle app del telefono**: un dispositivo Bluetooth LE accetta una sola connessione.

### Come si gioca

1. Scegli il gioco, **1 o 2 giocatori** e la modalità (*Libera*, *Gara*, *Zen*, *Resistenza del focus*, e con Overdrive anche il *Duello contro l'IA*).
2. Premi **▶ GIOCA**: il programma cerca da solo fasce Muse, robot e macchinine e li collega. Senza hardware spunta *Senza hardware* e giochi col simulatore.
3. La partita si apre da sola, senza scrivere indirizzi. Un **codice QR** porta il cruscotto sul telefono.

![La finestra principale di Telekinetic](docs/telekinetic/gui.png)

### I comandi con la mente

Al primo avvio una guida a slide spiega i comandi telecinetici (si può disattivare e riaprire da *❓ Come si gioca*).

| Telekinetic Ollie | Telekinetic Overdrive |
|---|---|
| ![Comandi con la mente di Ollie](docs/telekinetic/guida-ollie.png) | ![Comandi con la mente di Overdrive](docs/telekinetic/guida-overdrive.png) |

Durante la partita vedi in tempo reale concentrazione, calma, velocità, agitazione e battito di ogni giocatore:

| Partita con Ollie | Cruscotto di Overdrive |
|---|---|
| ![Finestra di gioco di Ollie](docs/telekinetic/partita-ollie.png) | ![Cruscotto di gara di Overdrive](docs/telekinetic/cruscotto-overdrive.png) |

Il codice sorgente del pacchetto unico (interfaccia grafica, riga di comando, app Android e script per creare exe e APK) è nella cartella [`suite/`](suite/), con la sua [guida completa](suite/README.md). Le sezioni qui sotto descrivono il programma originale di questa repository.

## Come si guida

| Cosa fai | Cosa misura il Muse | Cosa fa la macchinina |
|---|---|---|
| Ti concentri | rapporto beta/(alpha+theta) sui canali frontali | accelera |
| Ti rilassi | alpha + battito che scende + HRV che sale | rallenta |
| Inclini la testa a sinistra o a destra | accelerometro | cambia corsia |
| Fai un doppio battito di ciglia | picchi sugli elettrodi frontali | turbo, se hai energia |
| Resti molto calmo | relax sopra soglia | ricarica l'energia del turbo |
| Stringi i denti | segnale muscolare (EMG) sui canali temporali | frenata d'emergenza |
| Stringi i denti più a lungo | come sopra, per più di 1,2 s | inversione a U (sperimentale) |
| Chiudi gli occhi | picco di alpha | cruise control (massimo 8 s) |
| Il battito sale sopra la tua baseline | PPG | penalità: la macchinina "slitta" |
| Gli elettrodi perdono contatto | qualità del segnale | rallenta e poi si ferma da sola |

I LED della macchinina mostrano il tuo stato: rosso quando sei concentrato, blu quando sei
rilassato. Lampeggiano in giallo col turbo, diventano rossi fissi in frenata e pulsano in
azzurro col cruise control.

## App Android

L'app Android pronta è [**Telekinetic.apk**](https://github.com/Mavic-Pro/TelekineticOverdrive/releases/latest/download/Telekinetic.apk): contiene Ollie e Overdrive insieme, con la guida ai comandi, due giocatori, tutte le modalità, calibrazione, simulatore, report e storico. Il suo codice è in [`suite/android-app/`](suite/android-app/). Nella cartella [`app/`](app/) resta l'app originale dedicata solo a questo gioco, con le istruzioni in [`app/README.md`](app/README.md).

## Avvio rapido (simulatore)

```bash
git clone <questa repo> && cd TelekineticOverdrive
python -m venv .venv && source .venv/bin/activate   # su Windows: .venv\Scripts\activate
pip install -e ".[all,dev]"
telekinetic run --sim
```

Poi apri <http://localhost:8000>. Nella scheda **Simulatore** muovi i cursori (oppure attiva
l'autopilota), fai una **Calibrazione** e avvia una partita dalla scheda **Gara**.

## Con l'hardware vero

1. **Muse 2**: accendilo e indossalo. Il Bluetooth del PC deve essere attivo.
2. **Anki Overdrive**: monta la pista e accendi la macchinina. Toglila dal caricatore,
   altrimenti non si muove. Per vedere quali macchinine sono raggiungibili:
   ```bash
   telekinetic scan
   ```
3. Avvia:
   ```bash
   telekinetic run --muse brainflow --car ble                     # prima macchinina trovata
   telekinetic run --muse brainflow --car ble:AA:BB:CC:DD:EE:FF   # una macchinina precisa
   telekinetic run --muse brainflow --car sim                     # Muse vero, pista simulata
   ```
4. Calibra ogni giocatore una volta. La calibrazione dura circa 3 minuti e viene salvata nel
   suo profilo.

**Note sul Muse**
- Su Windows 10/11 e su macOS BrainFlow usa il Bluetooth integrato.
- Su Linux potrebbe servire `libdbus-1-dev`. In alternativa puoi usare
  [muse-lsl](https://github.com/alexandrebarachant/muse-lsl): lancia
  `muselsl stream --ppg --acc --gyro`, poi `telekinetic run --muse lsl`.
- Con il dongle BLED112 imposta `{"muse": {"board": "muse2_bled", "serial_port": "COM3"}}`
  in un file di configurazione.

**Duello**: se hai una seconda macchinina, avviala con `--ai-car ble:<indirizzo>` e la guida
l'IA, restando sempre lontana dalla tua corsia. Senza seconda macchinina l'avversaria corre
su una pista virtuale con giri di lunghezza simile.

## Modalità di gioco

- **Libera**: guidi finché non fermi tu la partita.
- **Cronometro**: fai N giri nel minor tempo possibile.
- **Zen**: devi tenere la velocità dentro una fascia. Vince la costanza.
- **Duello**: corri contro una macchinina guidata dall'IA.
- **Resistenza del focus**: il serbatoio si svuota col tempo, e più in fretta se ti
  distrai. Conta fin dove arrivi.

## Difficoltà

Si sceglie nella finestra principale (sotto la modalità), nel cruscotto, nell'app Android o con
`--difficolta` da riga di comando.

| Livello | Per partire | Durante la guida |
|---|---|---|
| **Facile** | parte appena inizia la partita | la velocità segue la concentrazione, minimo 250 mm/s |
| **Media** | concentrazione alta tenuta per 2 s | se cali troppo per 1,5 s si spegne e devi ripartire; serve più focus per andare forte; testa inclinata di almeno 20° |
| **Difficile** | molta concentrazione tenuta per 4 s | si spegne dopo 1 s di calo; andare forte è dura; testa inclinata di almeno 25° |

Con Media e Difficile, finché la macchinina è spenta, le luci si accendono sempre di più man mano che
ti avvicini alla partenza, e il cruscotto mostra «da accendere» con la percentuale.
Per giocare davvero a Media e Difficile fai prima la calibrazione: senza, il focus è misurato
rispetto alla tua media e accendere la macchinina è molto più difficile.

Il tuo giro migliore diventa il **ghost**. Nelle partite successive la dashboard mostra
quanto sei avanti o indietro rispetto al ghost, pezzo per pezzo.

## Dashboard

- **Gara**:
  - registratore a pennino con focus, relax e velocità degli ultimi 60 secondi, e i comandi
    segnati sotto;
  - pista con la tua posizione, colorata in base a quanto eri concentrato su ogni pezzo;
  - oscilloscopio dei 4 elettrodi e potenze di banda;
  - velocità, energia del turbo, corsia, battito, HRV e qualità di ogni elettrodo.
- **Calibrazione**: sei fasi guidate (relax, occhi chiusi, concentrazione, doppio blink,
  mascella, testa).
- **Report**: per ogni sessione mostra:
  - lo spettrogramma 1-45 Hz di ogni elettrodo;
  - le bande nel tempo, in media e per canale;
  - la mappa degli elettrodi;
  - il relax scomposto nei suoi tre ingredienti;
  - battito e HRV, e l'asimmetria alpha frontale;
  - la **mappa mentale della pista** (focus, relax, velocità o battito per pezzo);
  - i giri, il confronto con il ghost e alcune osservazioni scritte;
  - il **confronto con le tue partite precedenti** (concentrazione, controllo, record battuti);
  - il pulsante **Esporta dati per ML**.

  A fine partita il report si apre da solo.
- **Storico**: scegli un giocatore e vedi partite giocate, tempo in pista, giri, record (giro
  migliore, cronometro, zen, duelli vinti, concentrazione continua), l'andamento partita per
  partita di focus, relax, controllo e giro migliore, e la tabella di tutte le partite con
  il link al report e il pulsante per eliminarle, più le **classifiche** di tutti i giocatori e il
  pulsante per scaricare il **backup** di tutti i dati. Da terminale: `telekinetic storico Mattia`,
  `telekinetic backup` e `telekinetic ripristina file.zip`.
- Nella scheda Gara: **calibrazione rapida** di 20 secondi prima di partire (aggiorna concentrazione e
  relax, tiene blink, mascella e testa) e **telecronaca vocale** (via, giri, record, turbo, segnale perso,
  batteria scarica). Il report si stampa o si salva in **PDF** col pulsante apposito.
- **Allenamento progressivo** (`"game": {"progressive": true}`): ogni giocatore ha un livello da 1 a 10 e
  la velocità massima cresce quando la macchinina lo segue bene. **Batteria**: avviso quando la tensione
  scende sotto `game.low_battery_mv`.
- **Simulatore**: cursori e pulsanti per lo stato mentale simulato. Da tastiera: `B` doppio
  blink, `J` mascella, `E` occhi, frecce per la testa.

Il tasto **STOP** (oppure `Esc`) ferma subito tutte le macchinine.

## Dati ed export per il machine learning

Ogni sessione viene salvata in `data/sessions/<id>/` con questi file:
- `raw.npz`: EEG, PPG, accelerometro e giroscopio grezzi;
- `features.csv`: una riga ogni 0,25 s;
- `events.json` e `meta.json`;
- `report.json`;
- `summary.json`: il riassunto usato dallo storico.

L'export ML è uno zip con:
- `features_labeled.csv`;
- `epochs.npz`, con finestre EEG da 2 s (forma `n × 512 × 4`) ed etichette;
- un README che descrive i file.

Nelle sessioni di calibrazione le etichette sono le fasi (relax, focus, occhi chiusi...):
è un dataset supervisionato pronto per allenare un classificatore tuo.

I profili sono in `data/profiles/`. La cartella `data/` è esclusa da git: contiene dati
personali.

## Configurazione

Tutti i parametri hanno un default in `telekinetic/config.py`. Per cambiarne alcuni crea un
JSON con solo le chiavi da modificare e passalo con `--config`:

```json
{
  "control": {"max_speed": 1000, "turbo_boost": 300, "lane_invert": true},
  "muse": {"source": "brainflow", "tilt_invert": false},
  "game": {"laps": 3, "ai_difficulty": 0.7}
}
```

Alcuni parametri utili:
- `control.min_speed`, `control.max_speed`, `control.hard_speed_cap`: le velocità in mm/s.
  Il limite massimo assoluto non viene mai superato.
- `control.lane_invert`: mettilo a `true` se, inclinando la testa a destra, la macchinina va
  a sinistra (dipende dal verso in cui gira sulla pista).
- `muse.tilt_invert`: inverte il segno dell'inclinazione della testa.
- `control.uturn_enabled`: l'inversione a U dipende dal firmware della macchinina.
- `muse.notch_hz`: frequenza della rete elettrica (50 Hz in Italia).

## Cose da sapere

- Il focus misurato dall'EEG arriva con 0,5-1 s di ritardo, quindi l'accelerazione è
  morbida. L'inclinazione della testa invece è immediata.
- Il Muse ha 4 elettrodi: la mappa della testa è un'interpolazione indicativa.
- Gli id dei pezzi di pista (33/34 partenza, 17/18/20/23 curve) vengono dalla community
  Anki. Il giro viene contato quando la macchinina passa sul pezzo 33. Il disegno della
  pista è ricostruito dal primo giro e ipotizza che le curve girino tutte dallo stesso lato:
  se la sequenza non si chiude, viene mostrato un anello schematico.
- Il protocollo Bluetooth delle macchinine segue l'SDK pubblicato da Anki (`drive-sdk`).
- Non è un dispositivo medico: battito, HRV e onde cerebrali servono al gioco e alla
  curiosità, non a fare diagnosi.

## Sviluppo

```bash
pytest           # test unitari + una partita completa simulata
```

```
telekinetic/
  muse/      sorgenti: BrainFlow, LSL, simulatore
  signal/    filtri, bande, battito, rilevatori, calibrazione
  car/       protocollo Anki, macchinina BLE, pista simulata, conteggio giri
  game/      controller mente→comandi, modalità, IA, engine
  storage/   profili, registrazione sessioni, export ML
  report/    report di fine partita
  web/       server FastAPI + dashboard (HTML/CSS/JS senza dipendenze)
```

## Schermate (simulatore)

![Dashboard di gara](docs/dashboard-gara.png)

![Report di fine partita](docs/report.png)
