# App Android · Telekinetic Overdrive

L'app Android di Telekinetic Overdrive: tutto è **dentro l'APK**, senza sito web e senza server. Muse e macchinine si collegano col Bluetooth del telefono.

- **Menu grafico**: Guida, Giocatori e macchinine, Gara a giri, Storico e report, Impostazioni, Come si gioca. Italiano e inglese (pulsante in basso).
- **Due giocatori**, ognuno con la sua fascia (Muse 2 o Muse 2016) e la sua macchinina.
- **Calibrazione personale** di un minuto, salvata per nome.
- **Simulatore** con pulsanti sullo schermo, per provare senza fascia.
- **Report a fine partita** per ogni giocatore: durata, posizione e tempi, concentrazione e calma medie, tempo concentrato e serie più lunga, battito e HRV, controllo (quanto il robot ti seguiva), contatto degli elettrodi, grafico nel tempo, comandi dati con la mente, osservazioni e confronto con le partite precedenti. Si apre da solo alla fine della gara o col pulsante "Fine e report".
- **Ghost**: confronto in diretta, pezzo per pezzo, col tuo giro migliore; avviso di **batteria scarica**.
- **Immagine e PDF del report** da condividere (WhatsApp, Drive, email) col menu di Android; export dello storico in JSON e CSV.
- **Classifiche** di tutti i giocatori e **backup completo** (storico, calibrazioni, livelli, impostazioni) da salvare e ripristinare su un altro telefono.
- **Allenamento progressivo**: livelli da 1 a 10, la velocità massima cresce quando il robot ti segue bene.
- **Calibrazione rapida** di 20 secondi prima di ogni partita (facoltativa) e avviso quando il controllo scende.
- **Telecronaca vocale**: conto alla rovescia, arrivi, record e avvisi.
- **Storico e report**: per ogni persona le partite giocate, i record, l'andamento partita per partita e tutti i report passati. Si esporta in JSON o CSV; il riepilogo di una partita si copia per mandarlo in chat.
- Lo schermo resta acceso mentre si guida; il tasto Indietro di Android torna al menu.
- **Sicurezza**: "Ferma tutti" sempre in basso, e stop automatico se la fascia perde il segnale.

Serve Android 7.0 o più recente, con Bluetooth LE. Plugin usati: Bluetooth LE, schermo acceso, file e condivisione, sintesi vocale (dopo `npm install` vengono inclusi da `npx cap sync`).

## Come ottenere l'APK

Qui l'APK non è già compilato: va generato una volta sul tuo PC.

1. Installa **Android Studio** (versione 2025 o più recente: include l'SDK Android e Java 21) e **Node.js** 20 o più recente.
2. In questa cartella:

   ```bash
   npm install
   npx cap sync android
   ```

3. Poi, a scelta:
   - **da Android Studio**: `npx cap open android`, poi menu *Build → Generate App Bundles or APKs → Generate APKs*;
   - **da riga di comando**: `npm run apk`. Il file è in `android/app/build/outputs/apk/debug/app-debug.apk`.

4. Copia l'APK sul telefono e aprilo. Android chiede di permettere l'installazione da quella app: è normale per gli APK fuori dal Play Store. In alternativa, col telefono collegato via USB: `adb install android/app/build/outputs/apk/debug/app-debug.apk`.

Al primo collegamento l'app chiede il permesso "Dispositivi nelle vicinanze": serve per il Bluetooth, non usa la posizione.

**Versione firmata** (per aggiornarla senza disinstallare, o per il Play Store): da Android Studio, *Build → Generate Signed App Bundle or APK*. Crea una tua chiave e conservala: senza quella chiave non potrai più pubblicare aggiornamenti della stessa app.

## Modificare l'app

- Le pagine sono in `www/` (HTML, CSS, JavaScript, senza framework). Dopo ogni modifica: `npx cap sync android`, poi ricompila.
- Si possono provare anche nel browser: `python3 -m http.server -d www 8000`, poi apri Chrome su `http://localhost:8000`. Chrome ha il Web Bluetooth, quindi funziona anche con Muse e macchinine vere.
- `www/js/app/native.js` è lo strato che nell'app sostituisce il Web Bluetooth (che la WebView di Android non ha) con il plugin nativo `@capacitor-community/bluetooth-le`.
- `www/js/vendor/native.js` contiene il plugin già impacchettato. Va rigenerato solo se aggiorni i plugin: `npm run native-bundle`.
- Icone e schermata d'avvio sono in `android/app/src/main/res`.

Stato: provata nel browser col simulatore, con macchinine finte e con un finto plugin Bluetooth (anche nel caso del Muse 2016). Non ancora provata su un telefono vero.

---

**English.** Android app for Telekinetic Overdrive: everything is bundled inside the APK, with no website. To build it: install Android Studio and Node.js, then run `npm install`, `npx cap sync android` and `npm run apk` (or open it with `npx cap open android`). The APK ends up in `android/app/build/outputs/apk/debug/`. Pages live in `www/`; `www/js/app/native.js` bridges Web Bluetooth to the native Capacitor Bluetooth LE plugin.
