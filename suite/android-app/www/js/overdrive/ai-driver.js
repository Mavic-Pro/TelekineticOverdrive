// Pilota automatico della macchinina avversaria nel "Duello contro l'IA" (come game/ai_driver.py della versione Python):
// va a ritmo costante con piccole variazioni e resta lontano dalla tua corsia.

export const AI_DEFAULT_DIFFICULTY = 0.6;
const SPEED_SEND_THRESHOLD = 25;   // mm/s: manda una nuova velocità solo se cambia almeno di tanto
const LANE_COOLDOWN = 1.5;          // s tra due cambi di corsia

export class AIDriver {
  /** car: AnkiCar o SimCar; c: { minSpeed, maxSpeed, accel, laneSpeed, laneAccel } */
  constructor(car, c, difficulty = AI_DEFAULT_DIFFICULTY, rng = Math.random) {
    this.car = car; this.c = c; this.rng = rng;
    this.difficulty = Math.max(0, Math.min(1, difficulty));
    this.nextChange = 0; this.wobble = 1; this.lastSpeed = -1; this.laneReadyAt = 0;
  }
  get baseSpeed() { const c = this.c; return Math.trunc(c.minSpeed + (0.25 + 0.6 * this.difficulty) * (c.maxSpeed - c.minSpeed)); }
  /** dopo un arresto ("Ferma tutti") la prossima velocità va rimandata */
  stopped() { this.lastSpeed = 0; }
  /** now in secondi; playerLane = corsia del giocatore (0-3) o null */
  update(now, playerLane) {
    const c = this.c, car = this.car;
    if (now >= this.nextChange) {
      this.nextChange = now + 3 + 3 * this.rng();
      this.wobble = 0.92 + 0.16 * this.rng();
    }
    const speed = Math.trunc(Math.min(c.maxSpeed, this.baseSpeed * this.wobble));
    if (Math.abs(speed - this.lastSpeed) >= SPEED_SEND_THRESHOLD) { this.lastSpeed = speed; car.speed(speed, c.accel); }
    // sicurezza: mai nella corsia del giocatore
    if (playerLane != null && now >= this.laneReadyAt) {
      const lanes = car.lanes.length, far = playerLane >= lanes / 2 ? 0 : lanes - 1;
      if (Math.abs(car.lane - playerLane) < 2 && car.lane !== far) {
        this.laneReadyAt = now + LANE_COOLDOWN;
        car.changeLane(far, c.laneSpeed, c.laneAccel);
      }
    }
    return speed;
  }
}
