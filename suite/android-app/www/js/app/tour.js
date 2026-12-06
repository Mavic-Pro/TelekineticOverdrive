// Guida ai comandi a slide, mostrata all'avvio (disattivabile con "Non mostrare all'avvio") e riaperta da "Guida ai comandi".
// Testi in italiano e inglese; scorrimento col dito, pulsanti Indietro/Avanti, pallini, "Salta" e "Inizia a giocare".
import { lang, tr } from '../i18n.js';

export const TOUR_OFF_KEY = 'tk_tour_off';

const L = (it, en) => ({ it, en });
const SLIDES = [
  {
    ico: '🧠', title: L('Benvenuto', 'Welcome'),
    body: [
      L('Cosa serve: una fascia Muse (Muse 2 o Muse 2016) e un robot Sphero Ollie / BB-8 / SPRK+ oppure una macchinina Anki Overdrive.', 'What you need: a Muse headband (Muse 2 or Muse 2016) and a Sphero Ollie / BB-8 / SPRK+ robot or an Anki Overdrive car.'),
      L('Non li hai? Puoi giocare col simulatore.', "Don't have them? You can play with the simulator."),
      L('Per iniziare: scegli il gioco, 1 o 2 giocatori e la modalità, poi tocca "Cerca e collega" e "Gioca".', 'To start: pick the game, 1 or 2 players and the mode, then tap "Find and connect" and "Play".'),
    ],
  },
  {
    ico: '🎧', title: L('Calibrazione', 'Calibration'),
    body: [
      L('Si fa la prima volta e viene salvata col nome del giocatore. La "Calibrazione rapida" dura 20 secondi.', 'Do it the first time; it is saved under the player\'s name. "Quick calibration" takes 20 seconds.'),
    ],
    list: [
      L('relax a occhi aperti', 'relax with eyes open'),
      L('occhi chiusi', 'eyes closed'),
      L('concentrazione: conta all\'indietro da 1000 togliendo 7', 'focus: count back from 1000 in sevens'),
      L('doppio battito di ciglia ogni 2 secondi', 'double blink every 2 seconds'),
      L('stringi i denti', 'clench your teeth'),
      L('inclina la testa a sinistra e a destra', 'tilt your head left and right'),
    ],
  },
  {
    ico: '🤖', title: L('Ollie: guida con la mente', 'Ollie: drive with your mind'), game: 'ollie',
    list: [
      L('Concentrazione (o calma, se l\'hai scelta) = velocità', 'Focus (or calm, if chosen) = speed'),
      L('Testa inclinata a destra / sinistra = sterza', 'Head tilted right / left = steer'),
      L('Denti stretti = freno', 'Clenched teeth = brake'),
      L('Sì col capo = scatto', 'Nod "yes" = sprint'),
      L('Doppio blink = giravolta', 'Double blink = spin'),
      L('Il colore dell\'Ollie va dal verde (calmo) al rosso (agitato)', "The Ollie's colour goes from green (calm) to red (agitated)"),
    ],
  },
  {
    ico: '🎯', title: L('Ollie: la mira', 'Ollie: aiming'), game: 'ollie',
    body: [
      L('Prima di partire premi "Mira": il robot si ferma e accende la luce di coda.', 'Before starting press "Aim": the robot stops and turns on its tail light.'),
      L('Inclina la testa finché la luce di coda guarda verso di te, poi premi di nuovo il pulsante (durante la mira si chiama "Fatto").', 'Tilt your head until the tail light points at you, then press the button again (while aiming it reads "Done").'),
      L('Da quel momento "avanti" vuol dire lontano da te.', 'From then on "forward" means away from you.'),
    ],
  },
  {
    ico: '🏎', title: L('Overdrive: guida con la mente', 'Overdrive: drive with your mind'), game: 'overdrive',
    list: [
      L('Concentrazione su = accelera, calma su = rallenta (al contrario se scegli "accelera con la calma")', 'Focus up = accelerate, calm up = slow down (swapped if you pick "accelerate with calm")'),
      L('Testa inclinata a sinistra / destra = cambio di corsia', 'Head tilted left / right = change lane'),
      L('Doppio blink = turbo, che consuma l\'energia accumulata restando calmi', 'Double blink = turbo, which spends the energy you build up by staying calm'),
      L('Denti stretti = frenata d\'emergenza; tenuti a lungo = inversione a U', 'Clenched jaw = emergency brake; held long = U-turn'),
      L('Occhi chiusi = cruise control, per un tempo limitato', 'Eyes closed = cruise control, for a limited time'),
      L('Battito sopra la tua base per qualche secondo = penalità "slittamento"', 'Heart rate above your baseline for a few seconds = "skid" penalty'),
      L('Segnale perso o elettrodi staccati = l\'auto rallenta e si ferma da sola', 'Lost signal or detached electrodes = the car slows down and stops by itself'),
    ],
  },
  {
    ico: '🏁', title: L('Modalità', 'Modes'),
    body: [L('Uguali nei due giochi:', 'The same in both games:')],
    list: [
      L('Libera: guidi quanto vuoi', 'Free: drive as long as you like'),
      L('Gara: vince il tempo più basso; con l\'Ollie tocca "arrivato" al traguardo', 'Race: lowest time wins; with the Ollie tap "finished" at the line'),
      L('Zen: tieni la velocità dentro la fascia', 'Zen: keep your speed inside the band'),
      L('Resistenza del focus: il serbatoio si svuota più in fretta se ti distrai; vince chi fa più strada', 'Focus endurance: the tank drains faster if you get distracted; the furthest distance wins'),
      L('Duello contro l\'IA: solo Overdrive con un giocatore', 'Duel against the AI: Overdrive only, with one player'),
    ],
    foot: L('Con 2 giocatori ogni modalità finisce dicendo chi ha vinto.', 'With 2 players every mode ends by announcing the winner.'),
  },
  {
    ico: '⛑', title: L('Sicurezza', 'Safety'),
    body: [
      L('Il pulsante rosso "Ferma tutti" (STOP), sempre in basso durante il gioco, ferma subito robot e macchinine.', 'The red "Stop everyone" (STOP) button, always at the bottom while playing, stops robots and cars at once.'),
      L('Gioca sul pavimento, lontano da scale e animali.', 'Play on the floor, away from stairs and pets.'),
      L('Non è un dispositivo medico.', 'It is not a medical device.'),
    ],
  },
];

const UI = {
  skip: L('Salta', 'Skip'), prev: L('Indietro', 'Back'), next: L('Avanti', 'Next'), start: L('Inizia a giocare', 'Start playing'),
  off: L('Non mostrare all\'avvio', "Don't show at start-up"), of: L('{a} di {b}', '{a} of {b}'), label: L('Guida ai comandi', 'Controls guide'),
};
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

export const tourOff = () => { try { return localStorage.getItem(TOUR_OFF_KEY) === '1'; } catch { return false; } };
function setOff(v) { try { if (v) localStorage.setItem(TOUR_OFF_KEY, '1'); else localStorage.removeItem(TOUR_OFF_KEY); } catch { /* */ } }

let el = null, idx = 0;
export const tourOpen = () => !!el && !el.hidden;

/** apre la guida (dalla prima slide) */
export function openTour() {
  if (!el) build();
  idx = 0; show();
  el.hidden = false;
  document.body.classList.add('touring');
  el.querySelector('.tour-off').checked = tourOff();
  el.querySelector('.tour-next').focus({ preventScroll: true });
}
export function closeTour() {
  if (!el || el.hidden) return;
  el.hidden = true;
  document.body.classList.remove('touring');
}

function build() {
  el = document.createElement('section');
  el.className = 'tour'; el.hidden = true;
  el.setAttribute('role', 'dialog'); el.setAttribute('aria-modal', 'true'); el.setAttribute('aria-label', tr(UI.label));
  el.innerHTML = `
    <div class="tour-top"><span class="tour-n"></span><button class="btn link tour-skip">${esc(tr(UI.skip))}</button></div>
    <div class="tour-track">${SLIDES.map((s) => `
      <article class="tour-slide ${s.game ? 'g-' + s.game : ''}">
        <div class="tour-ico">${s.game ? `<img src="img/icona-${s.game}.png" alt="">` : s.ico}</div>
        <h2>${esc(tr(s.title))}</h2>
        ${(s.body || []).map((p) => `<p>${esc(tr(p))}</p>`).join('')}
        ${s.list ? `<ul>${s.list.map((x) => `<li>${esc(tr(x))}</li>`).join('')}</ul>` : ''}
        ${s.foot ? `<p class="tour-foot">${esc(tr(s.foot))}</p>` : ''}
      </article>`).join('')}
    </div>
    <div class="tour-dots">${SLIDES.map((_, i) => `<button class="tour-dot" data-i="${i}" aria-label="${i + 1}"></button>`).join('')}</div>
    <div class="tour-nav"><button class="btn ghost tour-prev">${esc(tr(UI.prev))}</button><button class="btn tour-next">${esc(tr(UI.next))}</button></div>
    <label class="tour-chk"><input type="checkbox" class="tour-off"> <span>${esc(tr(UI.off))}</span></label>`;
  document.body.appendChild(el);
  el.querySelector('.tour-skip').onclick = closeTour;
  el.querySelector('.tour-prev').onclick = () => go(idx - 1);
  el.querySelector('.tour-next').onclick = () => (idx === SLIDES.length - 1 ? closeTour() : go(idx + 1));
  el.querySelectorAll('.tour-dot').forEach((d) => { d.onclick = () => go(+d.dataset.i); });
  el.querySelector('.tour-off').onchange = (e) => setOff(e.target.checked);
  // scorrimento col dito (o col mouse)
  const track = el.querySelector('.tour-track');
  let x0 = null, y0 = 0, dx = 0;
  track.addEventListener('pointerdown', (e) => { x0 = e.clientX; y0 = e.clientY; dx = 0; });
  track.addEventListener('pointermove', (e) => {
    if (x0 == null) return;
    dx = e.clientX - x0;
    if (Math.abs(dx) > Math.abs(e.clientY - y0)) track.style.transform = `translateX(calc(${-idx * 100}% + ${dx}px))`;
  });
  const end = () => {
    if (x0 == null) return;
    x0 = null;
    if (Math.abs(dx) > Math.min(80, track.clientWidth * 0.18)) go(idx + (dx < 0 ? 1 : -1)); else show();
  };
  track.addEventListener('pointerup', end); track.addEventListener('pointercancel', end); track.addEventListener('pointerleave', end);
  el.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowRight') go(idx + 1);
    else if (e.key === 'ArrowLeft') go(idx - 1);
    else if (e.key === 'Escape') closeTour();
  });
}
function go(i) { idx = Math.max(0, Math.min(SLIDES.length - 1, i)); show(); }
function show() {
  el.querySelector('.tour-track').style.transform = `translateX(${-idx * 100}%)`;
  el.querySelectorAll('.tour-slide').forEach((s, k) => { s.setAttribute('aria-hidden', String(k !== idx)); s.scrollTop = 0; });
  el.querySelectorAll('.tour-dot').forEach((d, k) => d.classList.toggle('on', k === idx));
  el.querySelector('.tour-n').textContent = tr(UI.of).replace('{a}', idx + 1).replace('{b}', SLIDES.length);
  el.querySelector('.tour-prev').disabled = idx === 0;
  const last = idx === SLIDES.length - 1;
  const nx = el.querySelector('.tour-next');
  nx.textContent = tr(last ? UI.start : UI.next);
  nx.classList.toggle('big-start', last);
}
export const TOUR_SLIDES = SLIDES.length;
void lang;
