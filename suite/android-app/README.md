# App Android · Telekinetic

Un'unica app Android (`it.mattiavicenzi.telekinetic`, nome "Telekinetic") con i due giochi guidati dalla fascia **Muse**:

- **Telekinetic Ollie**: uno Sphero Ollie sul pavimento. La testa sterza, la concentrazione (o la calma) accelera.
- **Telekinetic Overdrive**: le macchinine Anki Overdrive in pista. La concentrazione (o la calma) accelera, la testa cambia corsia.

Tutto è dentro l'APK, senza server. Fascia e robot si collegano col Bluetooth del telefono. L'interfaccia è in italiano, con il pulsante "English" in "Opzioni avanzate" (e nella pagina di scelta del gioco).

## Cosa c'è nell'app

**Guida ai comandi** (`www/js/app/tour.js`): all'avvio compare una guida a 7 slide a tutto schermo: Benvenuto, Calibrazione, Ollie (guida con la mente), Ollie (la mira), Overdrive (guida con la mente), Modalità, Sicurezza. Si scorre col dito o con "Indietro"/"Avanti", i pallini mostrano la slide corrente, "Salta" la chiude subito e l'ultima slide ha "Inizia a giocare". La casella "Non mostrare all'avvio" la disattiva (chiave `tk_tour_off`); il pulsante "Guida ai comandi" in fondo alla pagina iniziale la riapre sempre, e lì si può anche togliere la spunta. Il tasto Indietro di Android chiude la guida.

**Pagina iniziale** (`www/index.html`): due riquadri grandi con le icone, uno per gioco. Tocca quello che vuoi.

**Home di ogni gioco** (`www/ollie.html`, `www/overdrive.html`), in tre passi:

1. **Quanti giocatori?** "1 giocatore" o "2 giocatori". Ogni giocatore ha la sua fascia e il suo robot.
2. **Collega**: un solo pulsante, "Cerca e collega". Nell'app cerca per 7 secondi le fasce Muse e gli Ollie (o le macchinine) vicini e collega il primo libero a ogni giocatore, uno diverso per ciascuno. Nel riquadro sotto il pulsante si vede cosa ha trovato e a chi l'ha dato. Se manca qualcosa compaiono i pulsanti "usa la fascia simulata" e "usa … simulato", oppure "Cerca di nuovo". Il link "Non hai la fascia…? Usa il simulatore" mette subito il simulatore al posto di quello che manca.
3. **Gioca**: scegli la modalità (Libera, Gara, Zen, Resistenza del focus e, solo in Overdrive con 1 giocatore, Duello contro l'IA) e "Accelera con: concentrazione | calma", poi "Gioca". Il pulsante resta grigio finché ogni giocatore non ha fascia e robot (veri o simulati).

Il resto sta in **"Opzioni avanzate"**, chiuso all'inizio, in fondo alla home: nomi dei giocatori, scelta dei dispositivi per indirizzo Bluetooth, velocità massima, sterzata e limite di distanza (Ollie), velocità minima e massima, corsie, turbo, ghost (Overdrive), calibrazione rapida, allenamento progressivo, telecronaca, lingua, e i pulsanti per "Calibrazione e collegamento manuale" (la calibrazione di un minuto e la scelta da elenco) e "Storico, classifiche e backup". In fondo alla home ci sono sempre "Storico e report" e "Come si gioca".

Il tasto **Indietro** di Android: da una schermata del gioco torna alla home del gioco; dalla home del gioco torna alla scelta del gioco; dalla scelta del gioco chiude l'app (se la guida ai comandi è aperta, prima chiude la guida).

### Modalità (uguali nei due giochi)

| Modalità | Ollie | Overdrive | Con 2 giocatori vince |
|---|---|---|---|
| **Libera** | guida senza traguardo, "Fine e report" chiude | uguale | chi ha la media più alta del segnale con cui accelera (concentrazione o calma) |
| **Gara** | gara a tempo: al via partono i cronometri, si tocca "arrivato" col proprio nome al traguardo | gara a giri (3, 5 o 10, scelti sopra il pulsante del via), contati da soli | Ollie: il tempo più basso; Overdrive: chi finisce prima i giri |
| **Zen** | tieni la velocità tra il 40% e il 70% della tua velocità massima fino alla fine del tempo (1, 1,5, 2 o 3 minuti, scelti sopra il pulsante del via). Punteggio: % di tempo nella fascia | uguale | la % più alta |
| **Resistenza del focus** | serbatoio da 100 che perde 0,6 al secondo col segnale alto (0,8 o più) e fino a 2,2 al secondo col segnale basso (0,3 o meno); la velocità è moltiplicata per un fattore che va dal 100% (pieno) al 30% (quasi vuoto). Quando è vuoto il robot si ferma. Punteggio: metri percorsi | uguale; punteggio: pezzi di pista percorsi (e giri) | il punteggio più alto |

- "Accelera con: concentrazione | calma" c'è in tutti e due i giochi. In Overdrive con "calma" i due segnali si scambiano: la calma accelera, la concentrazione frena, e l'energia del turbo si ricarica restando concentrati.
- Nella Resistenza il "segnale" che conta per il serbatoio è quello con cui acceleri (la concentrazione, o la calma se hai scelto calma).
- Prima del via (Gara, Zen, Resistenza) ci si può muovere liberamente e, con l'Ollie, fare la mira. Al via c'è il conto alla rovescia (con la calibrazione rapida prima, se è attiva).
- A fine partita lo schermo dice chi ha vinto ("Vince …!", "Pareggio!"), la telecronaca lo annuncia e si apre il report, con in cima il vincitore e il confronto tra i due giocatori.
- Zen e Resistenza compaiono nei report, nello storico, nell'export CSV e nelle classifiche come la Libera e la Gara.

### Duello contro l'IA (solo Overdrive, solo con 1 giocatore)

Come nella versione Python (`game/modes.py`, classe `Duel`, e `game/ai_driver.py`). Il pulsante compare solo in Overdrive e solo con "1 giocatore": passando a 2 giocatori sparisce e la modalità torna a Gara.

- "Sfida una macchinina guidata dall'IA: chi finisce prima i giri vince." Si usano gli stessi giri della Gara (3, 5 o 10) e lo stesso conto alla rovescia. La partita finisce appena una delle due macchinine completa i giri: vince "tu" o "IA". Lo schermo e la voce dicono "Hai vinto!" o "Vince l'IA!".
- Pilota dell'IA (`www/js/overdrive/ai-driver.js`): velocità di base = minima + (0,25 + 0,6 × difficoltà) × (massima − minima), con difficoltà 0,6 di partenza. Ogni 3-6 secondi sceglie una variazione a caso tra 0,92 e 1,08 e manda la nuova velocità solo se cambia di almeno 25 mm/s. Per sicurezza non sta mai nella tua corsia: se è a meno di 2 corsie da te va nella corsia più lontana (la 0 se tu sei nella metà destra, l'ultima altrimenti), al massimo una volta ogni 1,5 secondi. Minima e massima sono quelle del giocatore (con l'allenamento progressivo, la massima del suo livello).
- Avversaria: in automatico, se "Cerca e collega" ha trovato una seconda macchinina Anki, la guida l'IA; altrimenti l'IA corre con la macchinina simulata su una pista virtuale. In "Opzioni avanzate" → "Avversaria IA" si può scegliere automatica, simulata o una delle macchinine trovate (la tua non compare mai). Sempre lì c'è il cursore "Difficoltà dell'IA" (0-100%, 60% di partenza).
- Nel cruscotto, sotto la velocità, un riquadro mostra la posizione ("Sei 1°: davanti all'IA" / "Sei 2°: dietro all'IA"), i giri, l'ultimo e il miglior giro e la velocità dell'IA, e la sua corsia (in giallo). "Ferma tutti" ferma anche l'IA, "Riparti" la fa ripartire.
- Risultato salvato (tipo `duel`): `winner` ("tu", "IA" o vuoto se la partita è stata chiusa prima), `laps`, `ai_laps`, `target_laps`, `best_lap`, `ai_best_lap`, `elapsed`, più posizione 1°/2 o 2°/2. Il duello compare nel report (vincitore, giri e giro migliore dell'IA), nello storico, nel CSV (colonne `duel_winner`, `ai_laps`, `ai_best_lap`) e nelle classifiche ("Duelli vinti contro l'IA"; le "Vittorie" restano quelle contro un altro giocatore).

### Dati salvati

- Impostazioni e storici restano separati: `to_…` per Ollie, `tod_…` per Overdrive (anche il backup di un gioco prende solo le sue chiavi).
- La **calibrazione è della persona** e vale per tutti e due i giochi: `na_cal_<nome>`. Se manca, l'app prova anche le chiavi delle app separate di prima (`to0_cal_…`, `tod1_cal_…`), così un backup vecchio ripristinato funziona. Il backup di ogni gioco include anche le calibrazioni.
- La lingua (`na_lang`) è comune.

## Struttura

```
android-app/
  package.json, capacitor.config.json, native-entry.js
  resources/icona-telekinetic.png        icona dell'app (le due icone insieme)
  android/                               progetto Android generato da Capacitor (permessi Bluetooth e icone sistemati)
  www/
    index.html                           scelta del gioco
    ollie.html, overdrive.html           i due giochi
    css/app.css                          stile comune
    img/icona-ollie.png, icona-overdrive.png
    js/launcher.js                       pagina di scelta
    js/app/tour.js                       guida ai comandi a slide (testi IT/EN)
    js/i18n.js                           italiano/inglese
    js/vendor/native.js                  plugin nativi impacchettati (npm run native-bundle)
    js/app/                              comune: native.js (Bluetooth, ricerca automatica, tasto Indietro), ui.js, home.js (1-2-3 e ricerca),
                                         modes.js (Zen, serbatoio, chi vince), report.js, headband.js, lang-common.js
    js/engine/                           comune: dsp, features, calibration, muse-ble, sim, engine, coeffs, sphero.js, anki.js,
                                         sim-robots.js (Ollie e macchinina simulati)
    js/ollie/main.js, lang-en.js
    js/overdrive/main.js, controller.js, ai-driver.js (pilota del Duello contro l'IA), lang-en.js
```

Plugin: gli stessi delle due app originali (Bluetooth LE, schermo acceso, sintesi vocale, file, condivisione) più **`@capacitor/app`**, che serve solo per ricevere il tasto Indietro di Android: senza, Capacitor chiude l'app invece di passare il tasto alla pagina.

## Come ottenere l'APK

Serve: Node.js 20 o più recente, un JDK (21 o 22) e l'SDK Android (piattaforma 36).

```bash
npm install
npx cap sync android
cd android
# Windows: set JAVA_HOME=C:\Program Files\Java\jdk-22   (o il JDK di Android Studio)
gradlew assembleDebug        # su macOS/Linux: ./gradlew assembleDebug
```

`npm install` esegue anche `scripts/jdk-toolchain.js`: `@capacitor/filesystem` chiede a Gradle esattamente un JDK 21 ("jvmToolchain(21)") e Gradle non accetta il 22 al suo posto; lo script lo sostituisce con `jvmTarget = 21` (stesso bytecode), così si compila col JDK 22 senza installarne un secondo. Il wrapper Gradle resta l'8.14.3, che funziona con Java 22.

Se manca `android/local.properties`, crealo con la riga `sdk.dir=C:/Android/Sdk` (il percorso del tuo SDK). L'APK è in `android/app/build/outputs/apk/debug/app-debug.apk`; una copia è in `suite/dist/Telekinetic.apk`.

Sul telefono: copia l'APK e aprilo (Android chiede di permettere l'installazione da quell'app), oppure `adb install -r app-debug.apk`. Al primo "Cerca e collega" l'app chiede il permesso "Dispositivi nelle vicinanze": serve per il Bluetooth. È un APK di debug, firmato con la chiave di debug: per pubblicarlo serve una versione firmata con una tua chiave (Android Studio, *Build → Generate Signed App Bundle or APK*).

Dopo ogni modifica in `www/`: `npx cap sync android` e di nuovo `gradlew assembleDebug`.

## Prove nel browser

```bash
cd <una cartella qualsiasi fuori da www>
python -m http.server 8765 -d <percorso>/android-app/www
```

Poi apri `http://127.0.0.1:8765/`. Nel browser la ricerca automatica non c'è (solo nell'app): con Chrome ogni dispositivo si sceglie da un elenco, con un pulsante per volta; altrimenti si usa il simulatore. In `window.__tk` c'è lo stato della partita, per le prove automatiche.

## Cosa è stato provato e cosa no

Provato (6 dicembre 2026):

- `node --check` su tutti i file JavaScript: nessun errore.
- Nel browser integrato, con fascia e robot **simulati**, entrambi i giochi, con 1 e con 2 giocatori, in tutte e quattro le modalità: la partita parte (conto alla rovescia), finisce da sola (tempo Zen scaduto, serbatoi vuoti, tutti arrivati o tutti i giri fatti) o con "Fine e report", lo schermo dice chi ha vinto e si apre il report con modalità, risultato e posizione. Provata anche la fascia Zen con "Accelera con: calma" (un giocatore dentro la fascia al 100%, l'altro fuori).
- Pagina di scelta, passaggio ai giochi, home 1-2-3, "Opzioni avanzate", traduzioni inglesi (nessuna stringa nuova senza traduzione secondo un controllo automatico).
- Ricerca automatica con un **finto plugin Bluetooth** nel browser (fasce `Muse-…`, Ollie `2B-…`, un altoparlante da ignorare e una macchinina senza nome riconosciuta dall'UUID Anki): ogni giocatore riceve un dispositivo diverso, l'indirizzo scelto in "Opzioni avanzate" per il giocatore 2 viene rispettato e non dato al giocatore 1, quando manca un dispositivo compare il messaggio e l'offerta del simulatore.
- Tasto Indietro (finto evento nativo e cronologia del browser): da una schermata torna alla home del gioco, dalla home torna alla scelta del gioco.
- Compilazione dell'APK di debug da riga di comando (Gradle 8.14.3 con JDK 22); nell'APK ci sono i permessi Bluetooth (`BLUETOOTH_SCAN` "neverForLocation", `BLUETOOTH_CONNECT`) e i 6 plugin.

**Non provato** (nessun hardware disponibile):

- l'APK su un telefono vero: installazione, permessi, tasto Indietro, schermo acceso, sintesi vocale, condivisione dei file;
- la **ricerca automatica** Bluetooth (`requestLEScan` del plugin) e il collegamento per indirizzo con Muse, Ollie o macchinine veri: il riconoscimento usa il nome (`Muse…`, `2B-…`/`Ollie…`/`BB-…`/`SK-…`) e l'UUID di servizio pubblicizzato (Muse `fe8d`, Anki `be15beef…`). Se una macchinina non pubblicizza l'UUID e non ha un nome riconoscibile non viene trovata: in quel caso c'è "Calibrazione e collegamento manuale", che usa l'elenco di sistema come prima;
- la guida vera con Muse, Ollie e Anki Overdrive (comandi, giri contati dalla pista, localizzatore dell'Ollie), e quindi anche Zen e Resistenza su robot veri: le soglie (fascia 40–70%, consumo del serbatoio) sono ragionevoli ma non tarate su persone vere.
