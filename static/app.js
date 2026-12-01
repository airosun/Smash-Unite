// Smash Unite client
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const App = {
  ws: null,
  mode: null,          // cpu | online | join
  fighters: [],
  cache: {},
  pick: null,          // your fighter
  cpuPick: null,       // CPU fighter (null = random)
  pickingCpu: false,
  cls: "",
  sort: "name",
  state: null,
  lastLogLen: 0,
  lastFx: 0,
  fxQueue: [],
  fxBusy: false,
  lastTurnSeen: null,
  shownHp: { me: null, opp: null },

  async init() {
    $("name").value = localStorage.getItem("su_name") || "";
    this.fighters = await (await fetch("/api/fighters")).json();
  },

  show(id) {
    for (const s of document.querySelectorAll(".screen")) s.classList.add("hidden");
    $(id).classList.remove("hidden");
  },

  home() {
    if (this.ws) { this.ws.onclose = null; this.ws.close(); this.ws = null; }
    this.state = null;
    $("topinfo").textContent = "";
    $("modal").classList.add("hidden");
    this.show("screen-home");
  },

  toast(msg, kind) {
    const t = $("toast");
    t.textContent = msg;
    t.classList.toggle("info", kind === "info");
    t.classList.remove("hidden");
    clearTimeout(this._t);
    this._t = setTimeout(() => t.classList.add("hidden"), 2600);
  },

  choose(mode) {
    localStorage.setItem("su_name", $("name").value.trim());
    if (mode === "join" && $("joincode").value.trim().length !== 4) return this.toast("Enter a 4-letter room code.");
    this.mode = mode;
    this.pickingCpu = false;
    this.cpuPick = null;
    $("select-title").textContent = "Choose your fighter";
    this.show("screen-select");
    this.renderGrid();
    if (this.pick) this.showDetail(this.pick);
  },

  toggleSort(btn) {
    this.sort = this.sort === "name" ? "tier" : "name";
    btn.textContent = this.sort === "name" ? "Sort: A–Z" : "Sort: Tier";
    this.renderGrid();
  },

  filter(btn) {
    for (const b of document.querySelectorAll(".filters button")) b.classList.toggle("on", b === btn);
    this.cls = btn.dataset.cls;
    this.renderGrid();
  },

  renderGrid() {
    const q = $("search").value.toLowerCase();
    const sel = this.pickingCpu ? this.cpuPick : this.pick;
    const list = [...this.fighters].sort((a, b) => this.sort === "tier" ? a.rank - b.rank || a.name.localeCompare(b.name) : a.name.localeCompare(b.name));
    $("grid").innerHTML = list
      .filter((f) => (!this.cls || f.cls === this.cls) && f.name.toLowerCase().includes(q))
      .map((f) => `<div class="tile ${f.name === sel ? "sel" : ""}" onclick="App.showDetail(${esc(JSON.stringify(f.name))})">
          <div class="nm">${esc(f.name)}</div>
          <div class="meta"><span class="badge ${f.cls}">${f.cls}</span><span class="tier t-${f.tier[0]}">${esc(f.tier)}</span><span>${f.hp} HP</span></div>
        </div>`).join("");
  },

  async fighterData(name) {
    if (!this.cache[name]) this.cache[name] = await (await fetch("/api/fighter/" + encodeURIComponent(name))).json();
    return this.cache[name];
  },

  async showDetail(name) {
    if (this.pickingCpu) this.cpuPick = name; else this.pick = name;
    this.renderGrid();
    const f = await this.fighterData(name);
    const rows = f.deck.map((c) => `<tr><td class="n">${esc(c.name)}</td><td>x${c.qty}</td><td>${c.cost}⚡</td>
        <td>${c.dmg || "—"}</td><td class="kw">${esc([c.kind_label, ...c.keywords].join(", "))}${c.text ? "<br>" + esc(c.text) : ""}</td></tr>`).join("");
    const confirmLabel = this.pickingCpu ? "Start vs " + name
      : this.mode === "cpu" ? "Next: pick CPU" : this.mode === "online" ? "Create room" : "Join room";
    $("detail").innerHTML = `
      <h3>${esc(f.name)}</h3>
      <div><span class="badge ${f.cls}">${f.cls}</span> &nbsp; <span class="tier t-${f.tier[0]}">${esc(f.tier)} tier</span> &nbsp; ${f.hp} HP</div>
      <div class="passive"><b>Passive:</b> ${esc(f.passive)}</div>
      <table class="decklist">${rows}</table>
      <p class="muted"><b>Final Smash:</b> ${esc(f.fs.name)} — ${f.fs.cost}⚡, ${f.fs.dmg} dmg ${esc(f.fs.text)}</p>
      <div class="actions">
        ${this.pickingCpu ? `<button onclick="App.cpuRandom()">Random CPU</button>` : ""}
        <button class="primary" onclick="App.confirm()">${esc(confirmLabel)}</button>
      </div>`;
  },

  cpuRandom() { this.cpuPick = null; this.confirm(); },

  confirm() {
    if (this.mode === "cpu" && !this.pickingCpu) {
      this.pickingCpu = true;
      $("select-title").textContent = "Choose the CPU's fighter";
      this.renderGrid();
      $("detail").innerHTML = `<div class="muted">Pick the CPU's fighter, or</div><div class="actions"><button class="primary" onclick="App.cpuRandom()">Random CPU</button></div>`;
      return;
    }
    if (!this.pick) return this.toast("Pick a fighter first.");
    this.connect();
  },

  connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    this.ws = new WebSocket(`${proto}://${location.host}/ws`);
    this.ws.onopen = () => {
      const name = $("name").value.trim() || "Player";
      if (this.mode === "join") this.send({ t: "join", code: $("joincode").value.trim(), fighter: this.pick, name });
      else this.send({ t: "create", mode: this.mode, fighter: this.pick, cpu_fighter: this.cpuPick, name });
    };
    this.ws.onmessage = (e) => this.onMsg(JSON.parse(e.data));
    this.ws.onclose = () => { if (this.state && !this.state.result) this.toast("Disconnected from server."); };
  },

  send(m) { if (this.ws && this.ws.readyState === 1) this.ws.send(JSON.stringify(m)); },

  onMsg(m) {
    if (m.t === "error") return this.toast(m.msg);
    if (m.t === "room") { $("roomcode").textContent = m.code; $("topinfo").textContent = "Room " + m.code; return this.show("screen-wait"); }
    if (m.t === "opponent_left") return this.toast("Your opponent left the game.");
    if (m.t === "state") {
      const first = !this.state;
      const prevTurn = this.state ? this.state.turn : null;
      this.state = m;
      if (first || m.turn < (this.lastTurnSeen || 0)) {   // new game or rematch
        this.lastLogLen = 0;
        this.show("screen-game");
        this.lastFx = m.fx.length ? m.fx[m.fx.length - 1].id : 0;
        this.fxQueue = [];
        this.shownHp = { me: m.me.hp, opp: m.opp.hp };
      }
      this.lastTurnSeen = m.turn;
      $("topinfo").textContent = m.mode === "online" ? "Room " + m.room : "vs CPU";
      this.dealAnim = m.your_turn && m.turn !== prevTurn;
      this.render();
      const fresh = m.fx.filter((f) => f.id > this.lastFx);
      if (!fresh.length && !this.fxBusy) this.syncHp();
      if (fresh.length) {
        this.lastFx = fresh[fresh.length - 1].id;
        this.fxQueue.push(...fresh);
        this.runFx();
      }
    }
  },

  // ---------------------------------------------------------------- game
  hpColor(frac) {
    // green (healthy) -> yellow (half) -> red (low)
    const f = Math.max(0, Math.min(1, frac));
    const hue = f > 0.5 ? 60 + (f - 0.5) * 2 * 60 : Math.max(0, (f - 0.15) / 0.35) * 60;
    return `hsl(${hue.toFixed(0)}, 80%, 48%)`;
  },

  hpBar(side, hp, max) {
    const pct = Math.max(0, (hp / max) * 100);
    return `<div class="hpbar" id="hp-${side}">
      <div class="ghost" style="width:${pct}%"></div>
      <div class="fill" style="width:${pct}%;background:${this.hpColor(hp / max)}"></div>
      <div class="lbl">${Math.max(0, hp)} / ${max} HP</div></div>`;
  },

  setHp(side, hp) {
    const s = this.state, p = side === "me" ? s.me : s.opp;
    this.shownHp[side] = hp;
    const bar = $("hp-" + side);
    if (!bar) return;
    const pct = Math.max(0, (hp / p.max_hp) * 100);
    bar.querySelector(".fill").style.width = pct + "%";
    bar.querySelector(".fill").style.background = this.hpColor(hp / p.max_hp);
    bar.querySelector(".ghost").style.width = pct + "%";
    bar.querySelector(".lbl").textContent = `${Math.max(0, hp)} / ${p.max_hp} HP`;
  },

  syncHp() {
    if (!this.state) return;
    for (const side of ["me", "opp"]) {
      const real = this.state[side].hp;
      if (this.shownHp[side] !== real) this.setHp(side, real);
    }
  },

  smashMeter(p) {
    const n = p.meter_needed;
    const fill = p.fs_given ? 100 : Math.min(100, ((p.meter + p.meter_frac) / n) * 100);
    const segs = Array.from({ length: n }, () => "<i></i>").join("");
    return `<div class="smeter ${p.fs_given ? "full" : ""}">
      <div class="rainbow" style="clip-path: inset(0 ${(100 - fill).toFixed(1)}% 0 0)"></div>
      <div class="segs">${segs}</div>
      <div class="lbl">${p.fs_given ? "FINAL SMASH READY" : `Smash Meter ${p.meter}/${n}`}</div></div>`;
  },

  panel(p, label, isMe) {
    const side = isMe ? "me" : "opp";
    const shown = this.shownHp[side] ?? p.hp;
    const pips = Array.from({ length: p.cap }, (_, i) => `<div class="pip ${i < p.energy ? "on" : ""}"></div>`).join("")
      + (p.energy > p.cap ? `<span class="muted">+${p.energy - p.cap}</span>` : "");
    return `
      <div class="who">${esc(label)}</div>
      <div class="fname">${esc(p.name)} <span class="badge ${p.cls}">${p.cls}</span></div>
      ${this.hpBar(side, shown, p.max_hp)}
      <div><div class="muted" style="font-size:12px;margin-bottom:4px">Energy ${p.energy}</div><div class="pips">${pips}</div></div>
      ${this.smashMeter(p)}
      <div class="stats"><span>Hand: ${p.hand_count}</span><span>Deck: ${p.deck}</span><span>Discard: ${p.discard}</span></div>
      <div class="status">${p.status.map((s) => `<span>${esc(s)}</span>`).join("")}</div>
      <div class="passive"><b>Passive:</b> ${esc(p.passive)}</div>`;
  },

  card(c, s) {
    const canPlay = s.your_turn && c.playable && !s.react;
    const costMod = c.playable && c.eff_cost !== undefined && c.eff_cost !== c.cost;
    const dmgShown = c.playable && c.eff_dmg !== undefined && c.kind !== "util" ? c.eff_dmg : c.dmg;
    const dmgMod = c.playable && c.eff_dmg !== undefined && c.eff_dmg !== c.dmg && c.kind !== "util";
    const btns = [];
    if (c.discardable) btns.push(`<button title="Discard for +1 Energy" onclick="App.act('discard',${c.idx})">+1⚡</button>`);
    if (c.chargeable && !s.react) btns.push(`<button class="chg" title="Pay 1 Energy and set it aside to charge" onclick="App.act('charge',${c.idx})">Charge</button>`);
    if (c.kind !== "react") btns.push(`<button class="primary" ${canPlay ? "" : "disabled"} onclick="App.act('play',${c.idx})">Play</button>`);
    return `<div class="card ${c.kind} ${c.temp ? "temp" : ""} ${canPlay ? "playable" : ""} ${this.dealAnim ? "deal" : ""}" style="--i:${c.idx}">
      <div class="top"><div class="cost ${costMod ? "mod" : ""}">${costMod ? c.eff_cost : c.cost}</div>
        <div class="dmg">${c.kind === "react" || c.kind === "util" ? "" : dmgShown}${dmgMod ? ` <small>(${c.dmg})</small>` : ""}${c.charge ? ` <small>+${c.charge} charge</small>` : ""}</div></div>
      <div class="nm">${esc(c.name)}</div>
      <div class="kind">${esc(c.kind_label)}${c.temp ? " · temporary" : ""}</div>
      ${c.keywords.length ? `<div class="kw">${esc(c.keywords.join(" · "))}</div>` : ""}
      <div class="tx">${esc(c.text)}</div>
      <div class="btns">${btns.join("")}</div>
    </div>`;
  },

  chargeSlot(s) {
    const c = s.charging;
    if (!c) return `<div class="charge-slot empty" id="charge-slot"><span>Charge slot</span><small>Smash attacks and charging cards can be set here for 1⚡. Smash attacks gain +3 if released next turn.</small></div>`;
    const dmg = c.releasable ? c.eff_dmg : c.dmg + (c.smash_charge || 0) + (c.charge || 0);
    return `<div class="charge-slot ${c.ready ? "ready" : ""}" id="charge-slot">
      <div class="cs-top"><b>${esc(c.name)}</b><span class="dmg">${dmg}</span></div>
      <small>${c.ready ? (c.builds ? "Building charge every turn. Release whenever you like." : "Fully charged (+3)! Release this turn or it fizzles.") : "Charging... ready on your next turn."}</small>
      <button class="primary" ${c.releasable ? "" : "disabled"} onclick="App.act('release')">Release${c.releasable ? ` (${c.eff_cost}⚡)` : ""}</button>
    </div>`;
  },

  // ---------------------------------------------------------------- animations
  async runFx() {
    if (this.fxBusy) return;
    this.fxBusy = true;
    while (this.fxQueue.length) {
      const f = this.fxQueue.shift();
      try { await this.playFx(f); } catch (e) { /* ignore */ }
    }
    this.fxBusy = false;
    this.syncHp();
    if (this.state && this.state.result) this.render();
    if (this.state && this.state.react) this.render();
  },

  sleep(ms) { return new Promise((r) => setTimeout(r, ms)); },

  rectOf(id) { const el = $(id); return el ? el.getBoundingClientRect() : { left: innerWidth / 2, top: innerHeight / 2, width: 0, height: 0 }; },

  async playFx(f) {
    const layer = $("fx-layer");
    if (f.kind === "play") {
      const from = f.mine ? this.rectOf("hand") : this.rectOf("opp-panel");
      const to = this.rectOf("log");
      const el = document.createElement("div");
      el.className = `fly-card ${f.ckind}`;
      el.innerHTML = `<div class="fc-name">${esc(f.card)}</div>
        ${f.dmg !== null && f.dmg !== undefined ? `<div class="fc-dmg">${f.dmg}</div>` : ""}
        <div class="fc-who">${f.mine ? "You" : esc(this.state.opp.name)}${f.misfire ? " · MISFIRE!" : ""}</div>`;
      layer.appendChild(el);
      const sx = from.left + from.width / 2 - 90, sy = from.top + from.height / 2 - 60;
      const ex = to.left + to.width / 2 - 90, ey = to.top + to.height / 2 - 60;
      const a = el.animate([
        { transform: `translate(${sx}px, ${sy}px) scale(.6) rotate(${f.mine ? -8 : 8}deg)`, opacity: 0 },
        { transform: `translate(${ex}px, ${ey}px) scale(1.15) rotate(0deg)`, opacity: 1, offset: .45 },
        { transform: `translate(${ex}px, ${ey}px) scale(1)`, opacity: 1, offset: .8 },
        { transform: `translate(${ex}px, ${ey - 20}px) scale(.95)`, opacity: 0 },
      ], { duration: 1100, easing: "cubic-bezier(.2,.8,.2,1)" });
      await this.sleep(620);
      a.finished.then(() => el.remove());
    } else if (f.kind === "dmg") {
      this.setHp(f.mine ? "me" : "opp", f.hp);
      const panelId = f.mine ? "me-panel" : "opp-panel";
      const r = this.rectOf(panelId);
      const el = document.createElement("div");
      el.className = "float-dmg";
      el.textContent = "-" + f.amt;
      el.style.left = r.left + r.width / 2 - 30 + "px";
      el.style.top = r.top + 90 + "px";
      layer.appendChild(el);
      el.animate([{ transform: "translateY(0) scale(.6)", opacity: 0 }, { transform: "translateY(-20px) scale(1.25)", opacity: 1, offset: .25 },
        { transform: "translateY(-60px) scale(1)", opacity: 0 }], { duration: 1000, easing: "ease-out" }).finished.then(() => el.remove());
      const p = $(panelId);
      if (p) p.animate([{ transform: "translateX(0)" }, { transform: "translateX(-8px)" }, { transform: "translateX(8px)" },
        { transform: "translateX(-4px)" }, { transform: "translateX(0)" }], { duration: 320 });
      if (p) p.animate([{ boxShadow: "0 0 0 2px rgba(255,93,93,.9)" }, { boxShadow: "0 0 0 0 rgba(255,93,93,0)" }], { duration: 600 });
      await this.sleep(260);
    } else if (f.kind === "react") {
      const panelId = f.mine ? "me-panel" : "opp-panel";
      const r = this.rectOf(panelId);
      const el = document.createElement("div");
      el.className = "react-burst";
      el.textContent = f.card + "!";
      el.style.left = r.left + r.width / 2 + "px";
      el.style.top = r.top + 60 + "px";
      layer.appendChild(el);
      el.animate([{ transform: "translate(-50%, 0) scale(.4)", opacity: 0 }, { transform: "translate(-50%, 0) scale(1.15)", opacity: 1, offset: .3 },
        { transform: "translate(-50%, -10px) scale(1)", opacity: 1, offset: .75 }, { transform: "translate(-50%, -20px) scale(1)", opacity: 0 }],
        { duration: 900, easing: "ease-out" }).finished.then(() => el.remove());
      const p = $(panelId);
      if (p) p.animate([{ boxShadow: "0 0 0 3px rgba(76,211,138,.9)" }, { boxShadow: "0 0 0 0 rgba(76,211,138,0)" }], { duration: 700 });
      await this.sleep(420);
    } else if (f.kind === "noreact") {
      if (f.mine) this.toast(`No usable Reaction against ${f.card}: ${f.reason}.`, "info");
      await this.sleep(150);
    } else if (f.kind === "charge") {
      const from = f.mine ? this.rectOf("hand") : this.rectOf("opp-panel");
      const to = f.mine ? this.rectOf("charge-slot") : this.rectOf("opp-panel");
      const el = document.createElement("div");
      el.className = "fly-card back";
      el.innerHTML = `<div class="fc-name">Charging...</div>`;
      layer.appendChild(el);
      el.animate([
        { transform: `translate(${from.left + from.width / 2 - 90}px, ${from.top + from.height / 2 - 60}px) scale(.7)`, opacity: 0 },
        { transform: `translate(${to.left + to.width / 2 - 90}px, ${to.top + to.height / 2 - 60}px) scale(.8)`, opacity: 1, offset: .7 },
        { transform: `translate(${to.left + to.width / 2 - 90}px, ${to.top + to.height / 2 - 60}px) scale(.6)`, opacity: 0 },
      ], { duration: 800, easing: "ease-out" }).finished.then(() => el.remove());
      await this.sleep(500);
    }
  },

  render() {
    const s = this.state;
    $("opp-panel").innerHTML = this.panel(s.opp, (s.opp_cpu ? "CPU" : esc(s.opp_name)), false);
    $("me-panel").innerHTML = this.panel(s.me, "You", true) + this.chargeSlot(s);

    const phases = ["charge", "play"].map((p) => `<span class="ph ${s.your_turn && s.phase === p ? "on" : ""}">${p === "charge" ? "Charge" : "Play"}</span>`).join("");
    const msg = s.result ? (s.result.draw ? "Draw" : s.result.you_won ? "You win!" : "You lose") : s.react ? "Choose a Reaction!" : s.waiting || (s.your_turn ? "Your turn" : "");
    $("phasebar").innerHTML = `<span class="turn">Turn ${s.turn}</span>${phases}<span class="msg">${esc(msg)}</span>`;

    // log
    const log = $("log");
    let lastTurn = null;
    log.innerHTML = s.log.map((l) => {
      let out = "";
      if (l.turn !== lastTurn) { lastTurn = l.turn; out += `<div class="ln turn">Turn ${l.turn}</div>`; }
      if (l.text.startsWith("-- Turn")) return out;
      return out + `<div class="ln ${l.text.includes(" wins by ") ? "win" : ""}">${esc(l.text)}</div>`;
    }).join("");
    log.scrollTop = log.scrollHeight;

    // controls
    let ctl = "";
    if (s.result) {
      ctl = `<span class="hint">${s.result.draw ? "Draw." : s.result.you_won ? "Victory by " + esc(s.result.method) + "!" : "Defeated by " + esc(s.result.method) + "."}</span>
        <button class="primary" onclick="App.rematch()">${s.rematch_waiting ? "Waiting for opponent..." : "Rematch"}</button>
        <button onclick="App.showStats()">Stats</button>
        <button onclick="App.home()">Main menu</button>`;
    } else if (s.your_turn && !s.react) {
      if (s.phase === "charge") ctl = `<span class="hint">Charge phase: discard cards for +1 Energy each, then move to Play.</span>
        <button class="primary" onclick="App.act('to_play')">Go to Play phase</button>`;
      else ctl = `<span class="hint">Play phase: play cards you can afford, or Charge a Smash attack for next turn. Unspent Energy carries over (up to your cap) for Reactions.</span>
        <button class="primary" onclick="App.act('end_turn')">End turn</button>`;
    } else {
      ctl = `<span class="hint">${s.opp_cpu && !s.your_turn && !s.react ? "The CPU is taking its turn. You'll be asked to react if you can." : esc(s.waiting || "")}</span>`;
    }
    $("controls").innerHTML = ctl;
    $("hand").innerHTML = s.hand.map((c) => this.card(c, s)).join("") || `<span class="muted">No cards in hand.</span>`;

    // reaction prompt
    if (s.result && !this.fxBusy && this.statsShownFor !== s.turn + ":" + s.result.method) {
      this.statsShownFor = s.turn + ":" + s.result.method;
      setTimeout(() => this.showStats(), 500);
    }
    if (s.react && this.fxBusy) {
      // wait for the incoming card's animation before asking
    } else if (s.react) {
      const r = s.react;
      $("modal-box").innerHTML = `<h2>Incoming: ${esc(r.attack)}</h2>
        <p>${esc(s.opp.name)}'s ${esc(r.kind === "proj" ? "Projectile" : r.kind === "grab" ? "Grab" : "attack")} will deal <b>${r.dmg}</b> damage.</p>
        <div class="react-opts">${r.options.map((o) => `<button onclick="App.react(${o.idx})"><span><b>${esc(o.name)}</b> (${o.cost}⚡)</span><span>prevents ${o.prevented}</span></button>`).join("")}</div>
        <button onclick="App.react(null)">Take the hit</button>`;
      $("modal").classList.remove("hidden");
    } else if (!$("modal-box").dataset.rules) {
      $("modal").classList.add("hidden");
    }
  },

  showStats() {
    const s = this.state, r = s.result;
    if (!r || !r.stats) return;
    const [me, op] = r.stats;
    const rows = [
      ["Fighter", (x) => esc(x.fighter)],
      ["HP left", (x) => `${x.hp} / ${x.max_hp}`],
      ["Damage dealt", (x) => x.damage],
      ["Damage taken", (x) => x.taken],
      ["Biggest hit", (x) => x.biggest ? `${x.biggest}${x.biggest_card ? ` <small>(${esc(x.biggest_card)})</small>` : ""}` : "—"],
      ["Cards played", (x) => x.cards],
      ["Attacks", (x) => x.attacks],
      ["Reactions used", (x) => x.reactions],
      ["Damage prevented", (x) => x.prevented],
      ["Discarded for Energy", (x) => x.discards],
      ["Charges", (x) => x.charges],
      ["Final Smash", (x) => (x.fs ? "Used" : "—")],
    ];
    const better = (label, a, b) => {
      const hi = ["HP left", "Damage dealt", "Biggest hit", "Reactions used", "Damage prevented"];
      const lo = ["Damage taken"];
      const n = (v) => parseFloat(String(v)) || 0;
      if (hi.includes(label)) return n(a) > n(b) ? 1 : n(a) < n(b) ? -1 : 0;
      if (lo.includes(label)) return n(a) < n(b) ? 1 : n(a) > n(b) ? -1 : 0;
      return 0;
    };
    const body = rows.map(([label, f]) => {
      const a = f(me), b = f(op), w = better(label, a, b);
      return `<tr><td class="${w > 0 ? "win" : ""}">${a}</td><th>${label}</th><td class="${w < 0 ? "win" : ""}">${b}</td></tr>`;
    }).join("");
    const title = r.draw ? "Draw" : r.you_won ? "Victory!" : "Defeat";
    const box = $("modal-box");
    box.dataset.rules = "1";
    box.innerHTML = `<div class="stats-head ${r.draw ? "" : r.you_won ? "won" : "lost"}">
        <h2>${title}</h2><div class="muted">${r.draw ? "" : (r.you_won ? "You won" : esc(op.name) + " won")} by ${esc(r.method)} in ${r.rounds} rounds</div></div>
      <table class="stats-table"><thead><tr><th>${esc(me.name)} (You)</th><th></th><th>${esc(op.name)}</th></tr></thead><tbody>${body}</tbody></table>
      <div class="stats-actions"><button class="primary" onclick="App.closeRules(); App.rematch()">Rematch</button>
        <button onclick="App.closeRules()">View board</button><button onclick="App.closeRules(); App.home()">Main menu</button></div>`;
    $("modal").classList.remove("hidden");
  },

  act(t, idx) { this.send({ t, idx }); },
  react(idx) { $("modal").classList.add("hidden"); this.send({ t: "react", idx }); },
  rematch() { this.send({ t: "rematch" }); },

  showRules() {
    const box = $("modal-box");
    box.dataset.rules = "1";
    box.innerHTML = `<h2>How to play</h2>
      <p><b>Goal:</b> bring your opponent to 0 HP. Each fighter has a 20-card deck, HP based on their weight, and a passive ability.</p>
      <p><b>Each turn:</b> draw back up to 5 cards and gain 1 Energy. In the <b>Charge phase</b> you can discard cards for +1 Energy each.
         In the <b>Play phase</b> play any cards you can afford. Unspent Energy carries over (up to 6) so you can pay for Reactions on your opponent's turn.</p>
      <p><b>The triangle:</b> Shields block attacks but not Grabs. Grabs ignore Shields. Dodges negate anything but cost more. Counters punish melee attacks. Reflectors bounce Projectiles.</p>
      <p><b>Keywords:</b> Combo (bonus after another attack this turn), Finisher (bonus when the opponent is at 12 HP or less), Tipper (bonus if Energy is left over), Hilt (bonus if you spend your last Energy), Smash, Aerial.</p>
      <p><b>Charging:</b> pay 1⚡ to set a Smash attack (or a card that builds charge, like Giant Punch) aside face-down. Release a Smash attack on your next turn for its normal cost and +3 damage, or it fizzles. Charging cards keep building every turn until you release them. Charging also frees a hand slot, so you draw an extra card.</p>
      <p><b>Final Smash:</b> taking damage fills your Smash Meter. When it's full, your Final Smash joins your hand. It can't be reacted to.</p>
      <p>Player 2 starts with 2 Energy to make up for going second.</p>
      <button class="primary" onclick="App.closeRules()">Got it</button>`;
    $("modal").classList.remove("hidden");
  },
  closeRules() { delete $("modal-box").dataset.rules; $("modal").classList.add("hidden"); if (this.state) this.render(); },
};

App.init();
