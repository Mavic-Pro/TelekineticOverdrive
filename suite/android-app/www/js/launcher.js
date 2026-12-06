// Pagina di scelta del gioco (Telekinetic Ollie o Telekinetic Overdrive).
import { onBackButton } from './app/native.js';
import { openTour, closeTour, tourOpen, tourOff } from './app/tour.js';
import { t, addDict, translateDOM, lang, setLang } from './i18n.js';

addDict({
  'Guida un robot con la mente, con la fascia Muse. Scegli il gioco:': 'Drive a robot with your mind, wearing a Muse headband. Pick a game:',
  'Sphero Ollie sul pavimento: la testa sterza, la mente accelera.': 'Sphero Ollie on the floor: your head steers, your mind accelerates.',
  'Macchinine Anki Overdrive in pista: la mente accelera, la testa cambia corsia.': 'Anki Overdrive cars on the track: your mind accelerates, your head changes lanes.',
  'Uno o due giocatori · Libera, Gara, Zen, Resistenza del focus': 'One or two players · Free, Race, Zen, Focus endurance',
  'Guida ai comandi': 'Controls guide',
});
translateDOM();
const btn = document.getElementById('lang');
btn.textContent = lang === 'it' ? 'English' : 'Italiano';
btn.onclick = () => { setLang(lang === 'it' ? 'en' : 'it'); location.reload(); };
// il gioco sostituisce questa pagina (così Indietro dalla home del gioco torna qui, e da qui chiude l'app)
for (const a of document.querySelectorAll('a.game')) a.addEventListener('click', (e) => { e.preventDefault(); location.replace(a.getAttribute('href')); });
// guida ai comandi: all'avvio (se non disattivata) e dal pulsante "Guida ai comandi"
const showTour = () => {
  openTour();
  // nel browser il tasto Indietro chiude la guida
  if (!window.Capacitor?.isNativePlatform?.() && history.state?.tour !== 1) history.pushState({ tour: 1 }, '');
};
document.getElementById('guide').onclick = showTour;
addEventListener('popstate', () => { if (tourOpen()) closeTour(); });
if (!tourOff()) showTour();
onBackButton(() => (tourOpen() ? closeTour() : window.NativeBle?.App?.exitApp?.()));
void t;
