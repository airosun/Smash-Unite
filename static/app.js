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

  toast(msg) {
    const t = $("toast");
    t.textContent = msg;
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
      this.state = m;
      if (first) { this.lastLogLen = 0; this.show("screen-game"); }
      $("topinfo").textContent = m.mode === "online" ? "Room " + m.room : "vs CPU";
      this.render();
    }
  },

  // ---------------------------------------------------------------- game
  panel(p, label, isMe) {
    const hpPct = Math.max(0, (p.hp / p.max_hp) * 100);
    const pips = Array.from({ length: p.cap }, (_, i) => `<div class="pip ${i < p.energy ? "on" : ""}"></div>`).join("")
      + (p.energy > p.cap ? `<span class="muted">+${p.energy - p.cap}</span>` : "");
    return `
      <div class="who">${esc(label)}</div>
      <div class="fname">${esc(p.name)} <span class="badge ${p.cls}">${p.cls}</span></div>
      <div class="bar hp ${hpPct < 35 ? "low" : ""}"><div style="width:${hpPct}%"></div><div class="lbl">${Math.max(0, p.hp)} / ${p.max_hp} HP</div></div>
      <div><div class="muted" style="font-size:12px;margin-bottom:4px">Energy ${p.energy}</div><div class="pips">${pips}</div></div>
      <div class="bar meter"><div style="width:${(p.meter / p.meter_needed) * 100}%"></div><div class="lbl">${p.fs_given ? "FINAL SMASH READY" : `Smash Meter ${p.meter}/${p.meter_needed}`}</div></div>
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
    if (c.discardable) btns.push(`<button onclick="App.act('discard',${c.idx})">+1⚡</button>`);
    if (c.kind !== "react") btns.push(`<button class="primary" ${canPlay ? "" : "disabled"} onclick="App.act('play',${c.idx})">Play</button>`);
    return `<div class="card ${c.kind} ${c.temp ? "temp" : ""} ${canPlay ? "playable" : ""}">
      <div class="top"><div class="cost ${costMod ? "mod" : ""}">${costMod ? c.eff_cost : c.cost}</div>
        <div class="dmg">${c.kind === "react" || c.kind === "util" ? "" : dmgShown}${dmgMod ? ` <small>(${c.dmg})</small>` : ""}${c.charge ? ` <small>+${c.charge} charge</small>` : ""}</div></div>
      <div class="nm">${esc(c.name)}</div>
      <div class="kind">${esc(c.kind_label)}${c.temp ? " · temporary" : ""}</div>
      ${c.keywords.length ? `<div class="kw">${esc(c.keywords.join(" · "))}</div>` : ""}
      <div class="tx">${esc(c.text)}</div>
      <div class="btns">${btns.join("")}</div>
    </div>`;
  },

  render() {
    const s = this.state;
    $("opp-panel").innerHTML = this.panel(s.opp, (s.opp_cpu ? "CPU" : esc(s.opp_name)), false);
    $("me-panel").innerHTML = this.panel(s.me, "You", true);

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
        <button onclick="App.home()">Main menu</button>`;
    } else if (s.your_turn && !s.react) {
      if (s.phase === "charge") ctl = `<span class="hint">Charge phase: discard cards for +1 Energy each, then move to Play.</span>
        <button class="primary" onclick="App.act('to_play')">Go to Play phase</button>`;
      else ctl = `<span class="hint">Play phase: play cards you can afford. Unspent Energy carries over (up to your cap) for Reactions.</span>
        <button class="primary" onclick="App.act('end_turn')">End turn</button>`;
    } else {
      ctl = `<span class="hint">${esc(s.waiting || "")}</span>`;
    }
    $("controls").innerHTML = ctl;
    $("hand").innerHTML = s.hand.map((c) => this.card(c, s)).join("") || `<span class="muted">No cards in hand.</span>`;

    // reaction prompt
    if (s.react) {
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
      <p><b>Final Smash:</b> taking damage fills your Smash Meter. When it's full, your Final Smash joins your hand. It can't be reacted to.</p>
      <p>Player 2 starts with 2 Energy to make up for going second.</p>
      <button class="primary" onclick="App.closeRules()">Got it</button>`;
    $("modal").classList.remove("hidden");
  },
  closeRules() { delete $("modal-box").dataset.rules; $("modal").classList.add("hidden"); if (this.state) this.render(); },
};

App.init();
