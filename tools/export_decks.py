import os, sys; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
"""Export every fighter's deck from smash_sim.py to a readable Markdown file."""
import smash_sim as S
from tiers import TIERS

KW = [("aerial", "Aerial"), ("smash", "Smash"), ("uncounterable", "Can't be Countered"),
      ("shield_break", "Ignores Shields")]

def describe(c):
    kind = {"melee": "Attack", "proj": "Projectile", "grab": "Grab", "react": "Reaction",
            "util": "Utility", "fs": "Final Smash"}[c["kind"]]
    parts = ([] if c["kind"] == "react" else [kind]) + [label for key, label in KW if c.get(key)]
    if c.get("combo"): parts.append(f"Combo +{c['combo']}")
    if c.get("finisher"): parts.append(f"Finisher +{c['finisher']}")
    if c.get("tipper"): parts.append(f"Tipper +{c['tipper']}")
    if c.get("next_bonus"): parts.append(f"next attack +{c['next_bonus']} if it hits")
    if c.get("charge_step"): parts.append(f"+{c['charge_step']} per turn held (max +{c['charge_max']})")
    if c.get("misfire"): parts.append(f"{int(c['misfire'][0]*100)}% Misfire: +{c['misfire'][1]}")
    eff = {"aerial_discount": "next Aerial costs 1 less", "next_discount": "next attack costs 1 less",
           "fludd": "opponent loses 2 Energy", "pluck": "pluck 2 Pikmin",
           "pikmin_throw": "throw Lead Pikmin (damage by color)", "order": "reorder Squad",
           "taunt": "gain 2 Revenge", "copy": "copy opponent's ability",
           "dancing_blade": "+3 after another Dancing Blade",
           "critical_hit": "KO at 15 HP or less, else 14", "end_of_day": "refill Squad",
           }.get(c.get("eff"))
    if eff: parts.append(eff)
    react = {"shield": "block 4 (not Grabs)", "dodge": "negate any card", "counter": "negate melee, deal half back",
             "revenge": "halve melee, store Revenge", "cape": "reflect a Projectile",
             "grab_escape": "escape a Grab", "winged": "negate an Aerial or Grab",
             "order": "block 4 melee, lose Lead", "stone": "block 6 (not Grabs)"}.get(c.get("react"))
    if react:
        rc = S.react_cost(c)
        parts.append(f"Reaction{'' if c['kind']=='react' else f' (cost {rc})'}: {react}")
    return ", ".join(parts)

lines = ["# Smash Deckbuilder — Fighter Decks\n",
         "Generated from smash_sim.py. Every deck is 20 cards; the Final Smash starts outside the deck.\n"]
for name, f in S.FIGHTERS.items():
    lines.append(f"## {name} — {TIERS.get(name, '?')} tier, {f['cls'].title()}, {f['hp']} HP")
    lines.append(f"**Passive:** {S.PASSIVES[f['passive']]}\n")
    lines.append("| Card | Qty | Cost | Dmg | Notes |\n|---|---|---|---|---|")
    for c in f["deck"]:
        cost = c["cost"]
        lines.append(f"| {c['name']} | {c['qty']} | {cost} | {c['dmg'] or '—'} | {describe(c)} |")
    fs = f["fs"]
    lines.append(f"| **{fs['name']}** (Final Smash) | — | {fs['cost']} | {fs['dmg']} | {describe(fs)} |")
    if f.get("copy"):
        cp = f["copy"]
        lines.append(f"\n*Kirby's copy:* {cp['name']} — cost {cp['cost']}, {cp['dmg']} dmg, {describe(cp)}\n")
    lines.append("")
lines.append("## Peach & Daisy Turnip deck (pulled by Vegetable)")
lines.append("Each pull adds a 0-cost Projectile to your hand. It vanishes after use. Daisy's Turnips deal +1.\n")
lines.append("| Turnip | Copies | Dmg |\n|---|---|---|")
from collections import Counter as _C
for (n, d), q in _C((t["name"], t["dmg"]) for t in S.TURNIPS).items():
    lines.append(f"| {n} | {q} | {d} |")
open("decks.md", "w").write("\n".join(lines))
print("ok", len(S.FIGHTERS))
