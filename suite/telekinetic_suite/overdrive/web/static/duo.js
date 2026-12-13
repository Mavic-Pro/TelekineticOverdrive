/* Gara a due: due giocatori, due fasce, due macchinine. Stato letto ogni 200 ms da api/duo/status. */
const $ = (id) => document.getElementById(id);
let modes = [];
let cards = [];
let lastRaceDone = null;

async function api(path, body) {
  const res = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch { /* non JSON */ }
    throw new Error(msg);
  }
  return res.json();
}

const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const say = (t) => { $("message").textContent = t; };
const fmtS = (v) => (v == null ? "–" : `${Number(v).toFixed(2)} s`);
const pct = (v) => (v == null ? "–" : Math.round(v * 100));

function buildCards() {
  const tpl = $("cardTpl");
  for (let i = 0; i < 2; i++) {
    const node = tpl.content.firstElementChild.cloneNode(true);
    if (i === 1) node.classList.add("p2");
    const el = {};
    node.querySelectorAll("[data-k]").forEach((n) => { el[n.dataset.k] = n; });
    el.root = node;
    el.link.href = `g${i + 1}/`;
    $("grid").appendChild(node);
    cards.push(el);
  }
}

function chip(p) {
  if (p.signal_lost) return ["segnale perso", "alert"];
  if (p.braking) return ["frenata", "brake"];
  if (p.turbo) return ["TURBO", "turbo"];
  if (p.cruise) return ["cruise", "cruise"];
  const names = { idle: "pronto", ready: "calibrato", calibrating: "calibrazione", countdown: "via tra poco",
                  running: "in gara", finished: "arrivato" };
  if (p.state === "running" && p.moving === false) return [`da accendere ${Math.round((p.start_progress || 0) * 100)}%`, "alert"];
  return [names[p.state] || p.state, ""];
}

function render(s) {
  s.players.forEach((p, i) => {
    const c = cards[i];
    if (!c) return;
    c.label.textContent = p.label;
    c.who.textContent = p.profile ? `${p.profile}${p.calibrated ? " · calibrato" : " · non calibrato"}` : "";
    c.museDot.className = "dot" + (p.muse.connected && !p.muse.stale ? " on" : p.muse.connected ? " warn" : "");
    c.muse.textContent = p.muse.simulated ? "Muse simulato" : `Muse: ${p.muse.status}`;
    c.carDot.className = "dot" + (p.car.connected ? " on" : "");
    c.car.textContent = `${p.car.name}: ${p.car.status}` + (p.car.battery_mv ? ` · ${(p.car.battery_mv / 1000).toFixed(2)} V` : "");
    c.speed.textContent = p.speed;
    const [txt, cls] = chip(p);
    c.chip.textContent = txt;
    c.chip.className = "state-chip " + cls;
    c.focus.textContent = pct(p.focus);
    c.relax.textContent = pct(p.relax);
    c.focusBar.style.width = `${pct(p.focus) === "–" ? 0 : pct(p.focus)}%`;
    c.relaxBar.style.width = `${pct(p.relax) === "–" ? 0 : pct(p.relax)}%`;
    c.hr.textContent = p.hr ? Math.round(p.hr) : "–";
    c.energy.textContent = Math.round(p.energy);
    const target = s.race && !s.race.done ? `/${s.race.laps}` : "";
    c.laps.textContent = `${p.laps}${target}`;
    c.last.textContent = fmtS(p.last_lap);
    c.best.textContent = fmtS(p.best_lap);
    c.msg.textContent = p.message || "";
    c.evs.innerHTML = (p.events || []).slice(-3).reverse()
      .map((e) => `<li>${esc(e.label)}${e.detail ? " · " + esc(e.detail) : ""}</li>`).join("");
    c.root.classList.toggle("win", !!(s.race && s.race.done && s.race.winner === i));
    // posizione nel giro
    const frac = p.pieces ? Math.min(1, p.segment / p.pieces) : 0;
    $(`car${i + 1}`).style.left = `${3 + frac * 94}%`;
  });

  const race = s.race;
  const cd = s.players.map((p) => p.countdown).find((v) => v != null);
  $("count").hidden = cd == null;
  if (cd != null) $("count").textContent = cd > 0 ? Math.ceil(cd) : "VIA!";
  const running = s.players.some((p) => p.state === "running" || p.state === "countdown");
  $("go").disabled = running || s.players.some((p) => p.state === "calibrating");
  $("stop").disabled = !running;
  if (race && race.done) {
    const w = race.winner;
    const sc = race.scores || [];
    let detail = "";
    if (race.mode === "time_trial") detail = sc.map((x, i) => `${race.names[i]}: ${x ? x.laps : 0} giri, ${fmtS(x && x.total_time)}`).join(" · ");
    else if (race.mode === "zen") detail = sc.map((x, i) => `${race.names[i]}: ${x ? x.zen_percent : 0}% nella fascia`).join(" · ");
    else if (race.mode === "endurance") detail = sc.map((x, i) => `${race.names[i]}: ${x ? x.segments : 0} pezzi`).join(" · ");
    else detail = sc.map((x, i) => `${race.names[i]}: ${x ? x.laps : 0} giri, migliore ${fmtS(x && x.best_lap)}`).join(" · ");
    $("result").hidden = false;
    $("result").innerHTML = `${w == null ? "Pareggio!" : "🏆 Vince " + esc(race.names[w]) + "!"}<div style="font-size:16px;font-weight:500">${esc(detail)}</div>`;
    const key = JSON.stringify(race.scores);
    if (lastRaceDone !== key) { lastRaceDone = key; say("Gara finita. Il report di ognuno è nella sua dashboard (scheda Report)."); }
  } else {
    $("result").hidden = true;
  }
}

async function poll() {
  try {
    const s = await api("api/duo/status");
    $("liveDot").className = "dot on";
    render(s);
  } catch {
    $("liveDot").className = "dot";
  }
  setTimeout(poll, 200);
}

async function init() {
  buildCards();
  try {
    modes = await api("api/modes");
    $("mode").innerHTML = modes.map((m) => `<option value="${m.key}"${m.key === "time_trial" ? " selected" : ""}>${m.title}</option>`).join("");
    const desc = () => { const m = modes.find((x) => x.key === $("mode").value); $("modeDesc").textContent = m ? m.description : ""; };
    $("mode").addEventListener("change", desc);
    desc();
    const people = await api("api/profiles");
    $("people").innerHTML = people.map((p) => `<option value="${esc(p.name)}">`).join("");
    const saved = JSON.parse(localStorage.getItem("duoNames") || "null");
    if (saved) { $("name1").value = saved[0]; $("name2").value = saved[1]; }
    // impostazioni passate dall'interfaccia grafica: ?nome1=&nome2=&modalita=&giri=&accelera=&difficolta=&voce=&rapida=
    const q = new URLSearchParams(location.search);
    if (q.get("nome1")) $("name1").value = q.get("nome1");
    if (q.get("nome2")) $("name2").value = q.get("nome2");
    if (q.get("modalita") && modes.some((m) => m.key === q.get("modalita"))) { $("mode").value = q.get("modalita"); desc(); }
    if (q.get("giri")) $("laps").value = q.get("giri");
    if (q.get("accelera")) $("drive").value = q.get("accelera");
    if (q.get("difficolta")) $("difficulty").value = q.get("difficolta");
    cards.forEach((c, i) => {
      const p = new URLSearchParams();
      p.set("nome", $(`name${i + 1}`).value);
      ["modalita", "giri", "accelera", "difficolta", "voce", "rapida", "calibra"].forEach((k) => { if (q.has(k)) p.set(k, q.get(k)); });
      c.link.href = `g${i + 1}/?${p}`;
    });
  } catch (e) { say(e.message); }

  $("go").addEventListener("click", async () => {
    const names = [$("name1").value.trim(), $("name2").value.trim()];
    localStorage.setItem("duoNames", JSON.stringify(names));
    try {
      lastRaceDone = null;
      const r = await api("api/duo/start", { mode: $("mode").value, laps: Number($("laps").value) || null, names, drive_with: $("drive").value, difficulty: $("difficulty").value });
      say(`${names[0]} contro ${names[1]}: ${$("mode").selectedOptions[0].textContent}, ${r.laps} giri. Si parte tra 3 secondi!`);
    } catch (e) { say(e.message); }
  });
  $("stop").addEventListener("click", () => api("api/duo/stop", {}).catch((e) => say(e.message)));
  $("estop").addEventListener("click", () => api("api/estop", {}).catch((e) => say(e.message)));
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") api("api/estop", {}); });
  poll();
}

init();
