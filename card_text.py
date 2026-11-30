"""Human-readable card text for the web client."""
import smash_sim as S
from tiers import TIERS, RANKS

KIND_LABEL = {"melee": "Attack", "proj": "Projectile", "grab": "Grab", "react": "Reaction",
              "util": "Utility", "fs": "Final Smash"}

EFFECT_TEXT = {
    "aerial_discount": "Your next Aerial this turn costs 1 less.",
    "next_discount": "Your next attack this turn costs 1 less.",
    "fludd": "Opponent loses 2 Energy.",
    "pluck": "Pluck 2 Pikmin.",
    "pikmin_throw": "Throw your Lead Pikmin (damage by color).",
    "order": "Reorder your Pikmin Squad.",
    "taunt": "Gain 2 Revenge if you have none.",
    "copy": "If it hits, copy the opponent's signature move.",
    "dancing_blade": "+3 if played right after the same card.",
    "critical_hit": "KO if the opponent is at 15 HP or less, else 14.",
    "end_of_day": "Refill your Pikmin Squad.",
    "vegetable": "Pull a Turnip into your hand.",
    "rest": "You fall asleep: no Reactions on the opponent's next turn.",
    "disable": "Your next attack this turn can't be reacted to.",
    "judge": "Roll 1-9 for damage (9 deals 18).",
    "oil_release": "Release stored oil for 1.5x damage.",
    "stun": "If it hits, your next attack this turn can't be reacted to.",
    "c4": "Plant it: explodes for 6 at the start of your next turn.",
    "free_switch": "Your next switch this turn is free.",
    "banana": "Opponent loses 1 Energy.",
    "chomp": "Heals you for the damage dealt (Wario).",
    "timber": "First play plants a sapling; second play chops for 12.",
    "breath": "Your attacks deal +2 for the rest of the turn.",
    "monado": "Switch Monado Art (Buster, Shield or Smash).",
    "drain": "Heals you for half the damage dealt.",
    "fruit": "Random Bonus Fruit: 2-9 damage.",
    "gunman": "Random gunman: 3-8 damage.",
    "limit_charge": "Add 10 to your Limit gauge.",
    "trap": "Set a Lloid Trap: the next melee hit or Grab on you takes 6.",
    "wonderwing": "Can't be reacted to. Uses a Golden Feather (3 per game).",
    "command": "Cast a random spell.",
    "mine": "Gain 2 materials (max 4).",
    "magic": "Cycles Firaga (burn), Thundaga, Blizzaga (stun).",
}

REACT_TEXT = {
    "shield": "Block 4 (not Grabs).", "dodge": "Negate any card.",
    "counter": "Negate a melee attack and deal half back.",
    "revenge": "Halve a melee hit and store Revenge.", "cape": "Reflect a Projectile.",
    "grab_escape": "Escape a Grab.", "winged": "Negate an Aerial or Grab.",
    "order": "Block 4 melee, lose your Lead Pikmin.", "stone": "Block 6 (not Grabs).",
    "absorb": "Absorb a Projectile.", "oil": "Absorb a Projectile into Oil Panic.",
    "pocket": "Catch a Projectile to throw back later.",
    "barrier": "Counter melee or reflect a Projectile.",
    "focus": "Absorb up to 5; your next attack can't be reacted to.",
    "witch": "Negate a melee attack; your next attack can't be reacted to.",
    "rebel": "Block 6 (not Grabs) and fill your Rebellion gauge.",
    "block": "Block 5 (not Grabs) for 1 material.",
}


def keywords(c):
    k = []
    if c.get("aerial"): k.append("Aerial")
    if c.get("smash"): k.append("Smash")
    if c.get("special"): k.append("Special")
    if c.get("tool"): k.append("Tool")
    if c.get("tome"): k.append("Tome")
    if c.get("electric"): k.append("Electric")
    if c.get("poke"): k.append(c["poke"])
    if c.get("arm"): k.append(f"ARM: {c['arm']}")
    if c.get("combo"): k.append(f"Combo +{c['combo']}")
    if c.get("finisher"): k.append(f"Finisher +{c['finisher']}")
    if c.get("tipper"): k.append(f"Tipper +{c['tipper']}")
    if c.get("hilt"): k.append(f"Hilt +{c['hilt']}")
    if c.get("next_bonus"): k.append(f"Next +{c['next_bonus']}")
    if c.get("charge_step"):
        k.append(f"Charges +{c['charge_step']}/turn (max +{c['charge_max']})")
    if c.get("misfire"): k.append(f"{int(c['misfire'][0] * 100)}%: +{c['misfire'][1]}")
    if c.get("ink"): k.append(f"Ink {c['ink']}")
    if c.get("poison"): k.append("Burn")
    if c.get("uncounterable"): k.append("Can't be Countered")
    if c.get("shield_break"): k.append("Ignores Shields")
    return k


def card_static(c):
    """Card description that doesn't depend on game state (deck viewer)."""
    text = []
    if c.get("eff") in EFFECT_TEXT:
        text.append(EFFECT_TEXT[c["eff"]])
    if c.get("react"):
        rc = S.react_cost(c)
        label = "Reaction" if c["kind"] == "react" else f"Or as a Reaction (cost {rc})"
        text.append(f"{label}: {REACT_TEXT.get(c['react'], '')}")
    return dict(name=c["name"], cost=c["cost"], dmg=c["dmg"], kind=c["kind"],
                kind_label=KIND_LABEL[c["kind"]], keywords=keywords(c), text=" ".join(text),
                qty=c.get("qty", 1), charge=c.get("charge", 0), temp=bool(c.get("temp")))


def fighter_static(name):
    f = S.FIGHTERS[name]
    return dict(name=name, cls=f["cls"], hp=f["hp"], passive=S.PASSIVES[f["passive"]],
                tier=TIERS.get(name, "?"), rank=RANKS.get(name, 99),
                deck=[card_static(c) for c in f["deck"]], fs=card_static(f["fs"]))
