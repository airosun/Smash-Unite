"""Interactive match on top of the smash_sim engine.

Turn flow for a human: Charge phase (discard cards for +1 Energy each) ->
Play phase (play cards) -> End Turn. When a card is played against a human
who has a legal Reaction, the match pauses until they pick one or take the hit.
CPU seats use the simulator's AI for planning and Reactions.
"""
import random

import smash_sim as S
from card_text import card_static


class Seat:
    def __init__(self, name, fighter, cpu=False):
        self.name, self.fighter, self.cpu = name, fighter, cpu


class ActionError(Exception):
    pass


class Match:
    def __init__(self, seats, seed=None):
        self.rng = random.Random(seed)
        self.seats = list(seats)
        if self.rng.random() < 0.5:           # random first player
            self.seats.reverse()
        self.g = S.Game(self.seats[0].fighter, self.seats[1].fighter, self.rng, capture=True)
        self.g.p[1].energy = S.CONFIG["p2_start_energy"]
        self.phase = "charge"
        self.ctx = None
        self.pending = None          # {"gen", "info", "dmg", "opts"} awaiting a human Reaction
        self.cpu_queue = []
        self.first = True
        self.log = []                 # list of {"turn", "text"}
        self.fx = []                  # animation events: {"id", "kind", ...}
        self.fx_seq = 0
        self.stats = [dict(damage=0, taken=0, cards=0, attacks=0, biggest=0, biggest_card="",
                           reactions=0, prevented=0, discards=0, charges=0, fs=False)
                      for _ in range(2)]
        self.result = None
        self.start_next_turn()

    # ------------------------------------------------------------ helpers
    @property
    def active(self):
        return (self.g.turn - 1) % 2

    def me(self):
        return self.g.p[self.active]

    def opp(self):
        return self.g.p[1 - self.active]

    def flush(self):
        for e in self.g.events:
            if e:
                self.log.append({"turn": self.g.turn, "text": e})
        self.g.events.clear()
        for f in self.g.fx_events:
            self.fx_seq += 1
            self.fx.append(dict(f, id=self.fx_seq))
            self._tally(f)
        self.g.fx_events.clear()
        self.fx = self.fx[-60:]

    def _tally(self, f):
        k = f["kind"]
        if k == "play":
            st = self.stats[f["actor"]]
            st["cards"] += 1
            if f.get("dmg") is not None:
                st["attacks"] += 1
            if f.get("ckind") == "fs":
                st["fs"] = True
            self._last_card = (f["actor"], f["card"])
        elif k == "dmg":
            t = f["target"]
            self.stats[t]["taken"] += f["amt"]
            dealer = self.stats[1 - t]
            dealer["damage"] += f["amt"]
            if f["amt"] > dealer["biggest"]:
                dealer["biggest"] = f["amt"]
                last = getattr(self, "_last_card", None)
                dealer["biggest_card"] = last[1] if last and last[0] == 1 - t else ""
        elif k == "react":
            st = self.stats[f["actor"]]
            st["reactions"] += 1
            st["prevented"] += f.get("prevented", 0) or 0
        elif k == "charge":
            self.stats[f["actor"]]["charges"] += 1

    def check_over(self):
        if self.g.over and self.phase != "over":
            self.phase = "over"
            w = self.g.p.index(self.g.winner)
            self.result = {"winner": w, "method": self.g.method}
            self.log.append({"turn": self.g.turn, "text": f"{self.g.winner.name} wins by {self.g.method}!"})
            return True
        return self.phase == "over"

    # ------------------------------------------------------------ turn flow
    def start_next_turn(self):
        self.flush()
        if self.check_over():
            return
        if self.g.turn >= S.CONFIG["max_turns"]:
            self.phase = "over"
            self.result = {"winner": None, "method": "Time out"}
            return
        self.g.turn += 1
        me, opp = self.me(), self.opp()
        self.ctx = S.begin_turn(self.g, me, opp, first_turn_p1=self.first)
        self.first = False
        self.flush()
        if self.ctx is None or self.check_over():
            return
        self.phase = "charge"
        self.cpu_planned = False
        self.cpu_queue = []

    # ------------------------------------------------------------ CPU turns
    # The server calls cpu_step() repeatedly with a pause in between, so each
    # CPU card is shown on its own and the human can react to it.
    def cpu_busy(self):
        return (self.phase != "over" and not self.pending
                and self.seats[self.active].cpu)

    def cpu_step(self):
        """Do one visible CPU action. Returns how long to pause afterwards (s)."""
        me, opp = self.me(), self.opp()
        if not self.cpu_planned:
            self.cpu_planned = True
            seq, discards = S.plan(me, opp)
            for c in discards:
                S.discard_for_energy(self.g, me, c)
            self.stats[self.active]["discards"] += len(discards)
            if discards:
                self.g.log(f"{me.name} discards {len(discards)} card(s) for Energy ({me.energy})")
            self.ctx["energy"] = me.energy
            self.phase = "play"
            self.cpu_queue = list(seq)
            self.flush()
            return 0.9 if discards else 0.4
        if self.cpu_queue and not self.g.over:
            card = self.cpu_queue.pop(0)
            done, played = self.start_play(card)
            if done and played is False:
                return 0.05     # no longer affordable; skip quietly
            return 1.5
        self.flush()
        if self.check_over():
            return 0
        S.end_turn(me, self.g)
        self.start_next_turn()
        return 0.9

    def run_cpu(self):
        """Run CPU actions with no pauses (tests / headless)."""
        while self.cpu_busy():
            self.cpu_step()

    def start_play(self, card):
        gen = S.play_card(self.g, self.me(), self.opp(), card, self.ctx)
        return self.step(gen, None, first=True)

    def step(self, gen, value, first=False):
        """Advance a play. Returns (finished, played_flag)."""
        try:
            req = next(gen) if first else gen.send(value)
            while True:
                if self.seats[1 - self.active].cpu:
                    req = gen.send(S.ai_pick_reaction(req[3]))
                else:
                    self.pending = {"gen": gen, "info": req[1], "dmg": req[2], "opts": req[3]}
                    self.flush()
                    return False, None
        except StopIteration as e:
            self.pending = None
            self.flush()
            self.check_over()
            return True, e.value

    # ------------------------------------------------------------ human actions
    def _require_turn(self, seat):
        if self.phase == "over":
            raise ActionError("The game is over.")
        if self.pending:
            raise ActionError("Waiting for a Reaction.")
        if seat != self.active:
            raise ActionError("It's not your turn.")

    def discard(self, seat, idx):
        self._require_turn(seat)
        if self.phase != "charge":
            raise ActionError("You can only discard for Energy in the Charge phase.")
        me = self.me()
        card = self._card(me, idx)
        if card["kind"] == "fs":
            raise ActionError("You can't discard your Final Smash.")
        S.discard_for_energy(self.g, me, card)
        self.stats[self.active]["discards"] += 1
        self.ctx["energy"] = me.energy
        self.g.log(f"{me.name} discards {card['name']} for Energy ({me.energy})")
        self.flush()

    def to_play(self, seat):
        self._require_turn(seat)
        self.phase = "play"

    def play(self, seat, idx):
        self._require_turn(seat)
        if self.phase == "charge":
            self.phase = "play"
        me = self.me()
        card = self._card(me, idx)
        if card["kind"] == "react" or not self.preview(me, self.opp(), card):
            raise ActionError("You can't play that card right now.")
        done, played = self.start_play(card)
        if done and played is False:
            raise ActionError("You can't play that card right now.")

    def end_turn(self, seat):
        self._require_turn(seat)
        S.end_turn(self.me(), self.g)
        self.start_next_turn()

    def charge(self, seat, idx):
        self._require_turn(seat)
        if self.phase == "charge":
            self.phase = "play"
        me = self.me()
        card = self._card(me, idx)
        if me.charging is not None:
            raise ActionError("You're already charging a card.")
        if not S.can_charge(me, card):
            raise ActionError("Only Smash attacks and charging cards can be charged, and it costs 1 Energy.")
        S.charge_card(self.g, me, card)
        self.ctx["energy"] = me.energy
        self.flush()

    def release(self, seat):
        self._require_turn(seat)
        if self.phase == "charge":
            self.phase = "play"
        me = self.me()
        card = me.charging
        if card is None:
            raise ActionError("Nothing is charging.")
        if card.get("charging_turns", 0) < 1:
            raise ActionError("It needs to charge until your next turn.")
        me.charging = None
        me.hand.append(card)
        if not self.preview(me, self.opp(), card):
            me.hand.remove(card)
            me.charging = card
            raise ActionError("You can't afford to release it right now.")
        done, played = self.start_play(card)
        if done and played is False:
            if card in me.hand:
                me.hand.remove(card)
                me.charging = card
            raise ActionError("You can't release it right now.")

    def react(self, seat, choice):
        if not self.pending or seat != 1 - self.active:
            raise ActionError("Nothing to react to.")
        opts = self.pending["opts"]
        value = None
        if choice is not None:
            if not (0 <= choice < len(opts)):
                raise ActionError("Invalid Reaction.")
            value = opts[choice]
        self.step(self.pending["gen"], value)

    def _card(self, p, idx):
        if not isinstance(idx, int) or not (0 <= idx < len(p.hand)):
            raise ActionError("No such card.")
        return p.hand[idx]

    # ------------------------------------------------------------ previews / views
    def preview(self, me, opp, card):
        """Dry-run a card in the current context: effective cost/damage or None."""
        if self.ctx is None or card["kind"] == "react":
            return None
        ctx = dict(self.ctx)
        ctx.update(squad=list(me.squad), opp_hp=opp.hp, opp_energy=opp.energy,
                   energy=me.energy, active=me.active, real=False)
        info = S.compute(card, ctx, me)
        if info is None:
            return None
        return {"cost": info["cost"], "dmg": round(info["dmg"], 1)}

    def player_view(self, p, full):
        status = []
        if p.poison: status.append(f"Burn x{len(p.poison)}")
        if p.ink: status.append(f"Ink {p.ink}")
        if p.passive == "pikmin": status.append("Squad: " + (", ".join(p.squad) or "empty"))
        if p.passive in ("trainer", "aegis"): status.append(f"Active: {p.active}")
        if p.art: status.append(f"Monado {p.art}")
        if p.passive in ("nana", "luma"):
            status.append(("Nana" if p.passive == "nana" else "Luma") + (" ready" if p.nana else " away"))
        if p.revenge: status.append(f"Revenge {p.revenge}")
        if p.oil: status.append(f"Oil {p.oil}")
        if p.passive == "craft": status.append(f"Materials {p.materials}")
        if p.passive == "golden_feathers": status.append(f"Feathers {p.feathers}")
        if p.passive == "limit": status.append("LIMIT READY" if p.limit_ready else f"Limit {p.limit_acc}/35")
        if p.passive == "ko_meter": status.append("KO PUNCH" if p.ko_given else f"KO {p.ko_acc}/45")
        if p.passive == "arsene": status.append(f"Arsene ({p.arsene})" if p.arsene else f"Rebellion {p.rebellion}/35")
        if p.trap: status.append("Lloid Trap set")
        if p.tree: status.append("Sapling planted")
        if p.c4: status.append("C4 planted")
        if p.asleep: status.append("Asleep")
        if p.passive == "keyblade": status.append("Next spell: " + ("Firaga", "Thundaga", "Blizzaga")[p.magic_idx])
        if p.charging and not full:
            status.append("Charging a card" + (" (ready)" if p.charging.get("charging_turns", 0) >= 1 else ""))
        need = S.CONFIG["meter_needed"]
        return {
            "name": p.name, "hp": p.hp, "max_hp": p.max_hp, "energy": p.energy, "cap": p.cap,
            "meter": min(p.meter, need), "meter_needed": need, "fs_given": p.fs_given,
            "meter_frac": 0 if p.meter >= need else p.meter_acc / S.CONFIG["meter_per_damage"],
            "deck": len(p.deck), "discard": len(p.disc), "hand_count": len(p.hand),
            "status": status, "passive": S.PASSIVES[p.passive], "cls": p.spec["cls"],
        }

    def view(self, seat):
        me_p, opp_p = self.g.p[seat], self.g.p[1 - seat]
        your_turn = self.phase != "over" and seat == self.active
        hand = []
        for i, c in enumerate(me_p.hand):
            v = card_static(c)
            v["idx"] = i
            v["playable"] = False
            if your_turn and not self.pending and c["kind"] != "react":
                pv = self.preview(me_p, opp_p, c)
                if pv:
                    v.update(playable=True, eff_cost=pv["cost"], eff_dmg=pv["dmg"])
            v["discardable"] = your_turn and not self.pending and self.phase == "charge" and c["kind"] != "fs"
            v["chargeable"] = bool(your_turn and not self.pending and S.can_charge(me_p, c))
            hand.append(v)
        react = None
        if self.pending and seat == 1 - self.active:
            info = self.pending["info"]
            react = {
                "attack": info["card"]["name"], "dmg": self.pending["dmg"],
                "kind": info["kind"],
                "options": [{"idx": i, "name": o["card"]["name"], "cost": o["cost"],
                             "prevented": o["prevented"], "react": o["react"]}
                            for i, o in enumerate(self.pending["opts"])],
            }
        waiting = None
        if self.pending and seat == self.active:
            waiting = "Waiting for your opponent to react..."
        elif self.phase != "over" and seat != self.active:
            waiting = "Opponent's turn"
        res = None
        if self.result:
            def row(i):
                p = self.g.p[i]
                return dict(self.stats[i], fighter=p.name, name=self.seats[i].name,
                            hp=max(0, p.hp), max_hp=p.max_hp)
            res = {"method": self.result["method"],
                   "you_won": self.result["winner"] == seat,
                   "draw": self.result["winner"] is None,
                   "rounds": (self.g.turn + 1) // 2,
                   "stats": [row(seat), row(1 - seat)]}
        charging = None
        if me_p.charging:
            c = me_p.charging
            charging = card_static(c)
            charging["ready"] = c.get("charging_turns", 0) >= 1
            charging["smash_charge"] = c.get("smash_charge", 0)
            charging["builds"] = bool(c.get("charge_step"))
            charging["releasable"] = False
            if your_turn and not self.pending and charging["ready"]:
                pv = self.preview(me_p, opp_p, c)
                if pv:
                    charging.update(releasable=True, eff_cost=pv["cost"], eff_dmg=pv["dmg"])
        fx = [dict(f, mine=(f.get("actor", f.get("target")) == seat)) for f in self.fx[-40:]]
        return {
            "t": "state", "turn": self.g.turn, "phase": self.phase, "your_turn": your_turn,
            "charging": charging, "fx": fx,
            "me": self.player_view(me_p, True), "opp": self.player_view(opp_p, False),
            "you_name": self.seats[seat].name, "opp_name": self.seats[1 - seat].name,
            "opp_cpu": self.seats[1 - seat].cpu,
            "hand": hand, "react": react, "waiting": waiting, "result": res,
            "log": self.log[-120:],
        }
