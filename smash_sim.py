#!/usr/bin/env python3
"""
Smash Deckbuilder balance simulator.

Plays AI-vs-AI games between the fighter decks and reports win rates,
game length, win methods, and damage stats.

    python smash_sim.py                      # 300 games per matchup, all fighters
    python smash_sim.py --games 1000 --seed 7
    python smash_sim.py --only Mario Kirby Fox   # subset of fighters
    python smash_sim.py --log Kirby Samus        # print one full game log

Tuning: every number lives in the FIGHTERS dict and the CONFIG block.
"""
import argparse
import multiprocessing as mp
import random
from collections import Counter, defaultdict

# ----------------------------------------------------------------------------
# CONFIG
# ----------------------------------------------------------------------------
CONFIG = dict(
    hand_size=5,
    energy_per_turn=1,
    first_player_opening_draw=4,   # P1 draws 4 on their first turn
    p2_start_energy=1,             # Player 2 starts with this much Energy
    finisher_threshold=12,         # Finisher bonus applies at <= this HP
    meter_per_damage=5,            # +1 Smash Meter per 5 damage taken
    meter_needed=12,               # Final Smash unlocks at 12 Meter
    shield_value=4,
    lead_loss_damage=8,            # Olimar loses Lead Pikmin on 8+ damage
    poison_max=3,
    poison_duration=3,             # each stack lasts this many of the victim's turns
    revenge_max=3,
    max_turns=80,                  # safety cap -> draw
    hp_mult=1.0,                   # scale every fighter's HP
)
DODGE_COST = {"light": 1, "medium": 2, "heavy": 3}

# ----------------------------------------------------------------------------
# CARD HELPERS
# ----------------------------------------------------------------------------
# kind: melee | proj | grab | react | util | fs
# Common optional fields:
#   aerial, combo (+X if not first attack this turn), finisher (+X at low HP),
#   tipper (+X if 1+ Energy left after paying), smash, uncounterable,
#   shield_break (Shields do nothing), react (+react_cost) for cards that can
#   also be played as a Reaction, next_bonus (+X to your next attack this
#   turn if this card hits), charge_step/charge_max (gains damage each turn
#   it waits in hand), misfire (chance, bonus), eff (special effect id)
def C(name, cost, dmg=0, kind="melee", qty=1, **kw):
    d = dict(name=name, cost=cost, dmg=dmg, kind=kind, qty=qty)
    d.update(kw)
    return d


def shield(qty=2):
    return C("Shield", 0, kind="react", react="shield", qty=qty)


def dodge(cls):
    return C("Dodge", DODGE_COST[cls], kind="react", react="dodge")


# ----------------------------------------------------------------------------
# FIGHTERS
#   passive: id of the fighter's passive ability (see PASSIVES)
#   copy:    the card Kirby gets when he Inhales this fighter
# ----------------------------------------------------------------------------
FIGHTERS = {
    # ------------------------------------------------------------ Mario
    "Mario": dict(
        hp=109, cls="medium", cap=6, passive="jack_of_all_trades",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 5, kind="grab", qty=2),
            C("Jab", 0, 2, qty=2),
            C("Up Tilt", 1, 3, qty=2, eff="aerial_discount"),
            C("Up Air", 1, 4, aerial=True, combo=2, qty=2),
            C("Forward Air", 2, 5, aerial=True, finisher=4),
            C("Forward Smash", 3, 11, smash=True, qty=2),
            C("Up Smash", 2, 8),
            C("Fireball", 1, 4, kind="proj", qty=2),
            C("Super Jump Punch", 2, 5, react="grab_escape", react_cost=2),
            C("Cape", 1, kind="react", react="cape"),
            C("F.L.U.D.D.", 1, kind="util", eff="fludd"),
        ],
        fs=C("Mario Finale", 4, 15, kind="fs"),
        copy=C("Fireball (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Donkey Kong
    "Donkey Kong": dict(
        hp=119, cls="heavy", cap=6, passive="cargo",
        deck=[
            shield(2), dodge("heavy"),
            C("Cargo Throw", 1, 4, kind="grab", qty=2),
            C("Headbutt", 2, 5, shield_break=True),
            C("Jab", 0, 2),
            C("Giant Punch", 2, 5, smash=True, charge_step=3, charge_max=9, qty=2),
            C("Spinning Kong", 2, 5, react="grab_escape", react_cost=2),
            C("Hand Slap", 1, 3, combo=1),
            C("Forward Tilt", 1, 4, qty=2),
            C("Down Smash", 2, 7),
            C("Forward Smash", 4, 13, smash=True),
            C("Up Smash", 3, 9),
            C("Back Air", 1, 4, aerial=True, combo=1, qty=2),
            C("Forward Air", 3, 8, aerial=True, finisher=4),
            C("Up Air", 1, 4, aerial=True),
        ],
        fs=C("Jungle Rush", 4, 15, kind="fs"),
        copy=C("Giant Punch (Copy)", 2, 7),
    ),
    # ------------------------------------------------------------ Link
    "Link": dict(
        hp=113, cls="medium", cap=6, passive="hylian_shield",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Bow and Arrows", 1, 4, kind="proj", qty=2),
            C("Boomerang", 1, 3, kind="proj", next_bonus=1),
            C("Remote Bomb", 1, 3, kind="proj", next_bonus=2, qty=2),
            C("Spin Attack", 2, 7, react="grab_escape", react_cost=2),
            C("Forward Smash", 3, 11, smash=True, qty=2),
            C("Up Smash", 2, 7, combo=1),
            C("Up Tilt", 1, 4),
            C("Neutral Air", 1, 3, aerial=True, combo=2, qty=2),
            C("Forward Air", 2, 8, aerial=True),
            C("Down Air", 3, 9, aerial=True, finisher=3),
        ],
        fs=C("Ancient Bow and Arrow", 4, 15, kind="fs"),
        copy=C("Bow (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Samus
    "Samus": dict(
        hp=114, cls="medium", cap=6, passive="power_suit",
        deck=[
            shield(2), dodge("medium"),
            C("Grapple Beam", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Charge Shot", 2, 5, kind="proj", charge_step=2, charge_max=6, qty=2),
            C("Missile", 1, 3, kind="proj", qty=2),
            C("Super Missile", 2, 7, kind="proj"),
            C("Bomb", 0, 2, kind="proj", next_bonus=2),
            C("Screw Attack", 2, 6, react="grab_escape", react_cost=2),
            C("Forward Tilt", 1, 4),
            C("Down Smash", 2, 7),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Neutral Air", 1, 4, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("Zero Laser", 4, 15, kind="fs"),
        copy=C("Charge Shot (Copy)", 2, 7, kind="proj"),
    ),
    # ------------------------------------------------------------ Yoshi
    "Yoshi": dict(
        hp=112, cls="medium", cap=6, passive="flutter",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 4, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Egg Lay", 1, 3, kind="grab", next_bonus=2, qty=2),
            C("Egg Throw", 1, 4, kind="proj", qty=2),
            C("Egg Roll", 2, 7, combo=1),
            C("Yoshi Bomb", 2, 6, finisher=3),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 8),
            C("Neutral Air", 1, 5, aerial=True),
            C("Forward Air", 3, 8, aerial=True, finisher=4),
            C("Back Air", 1, 3, aerial=True, combo=2),
            C("Up Air", 2, 6, aerial=True, finisher=2),
            C("Down Air", 2, 8, aerial=True),
        ],
        fs=C("Stampede!", 4, 15, kind="fs"),
        copy=C("Egg Lay (Copy)", 1, 4, kind="grab"),
    ),
    # ------------------------------------------------------------ Kirby
    "Kirby": dict(
        hp=102, cls="light", cap=6, passive="copy_ability",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Inhale", 1, 3, kind="grab", eff="copy", qty=2),
            C("Hammer Flip", 3, 11, smash=True),
            C("Final Cutter", 2, 5, react="grab_escape", react_cost=2),
            C("Stone", 2, 6, react="stone", react_cost=1),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 6, combo=1),
            C("Up Tilt", 1, 4, eff="aerial_discount", qty=2),
            C("Forward Air", 1, 3, aerial=True, combo=2, qty=2),
            C("Back Air", 1, 5, aerial=True, finisher=3, qty=2),
            C("Up Air", 1, 4, aerial=True),
        ],
        fs=C("Ultra Sword", 4, 15, kind="fs"),
        copy=None,
    ),
    # ------------------------------------------------------------ Fox
    "Fox": dict(
        hp=104, cls="light", cap=6, passive="speed",
        deck=[
            shield(2), dodge("light"),
            C("Back Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Blaster", 0, 1, kind="proj", qty=2),
            C("Fox Illusion", 1, 4),
            C("Fire Fox", 2, 6),
            C("Reflector", 0, 1, react="cape", react_cost=1),
            C("Up Smash", 2, 7, finisher=3),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Tilt", 1, 3, eff="aerial_discount", qty=2),
            C("Up Air", 1, 4, aerial=True, finisher=2, qty=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 1, 3, aerial=True, combo=2),
            C("Back Air", 2, 6, aerial=True, finisher=3),
        ],
        fs=C("Team Star Fox", 4, 15, kind="fs"),
        copy=C("Blaster (Copy)", 1, 2, kind="proj"),
    ),
    # ------------------------------------------------------------ Pikachu
    "Pikachu": dict(
        hp=106, cls="light", cap=6, passive="static",
        deck=[
            shield(2), dodge("light"),
            C("Down Throw", 1, 3, kind="grab", next_bonus=2, qty=2),
            C("Jab", 0, 2),
            C("Thunder Jolt", 1, 4, kind="proj", qty=2),
            C("Skull Bash", 2, 5, smash=True, charge_step=2, charge_max=4),
            C("Quick Attack", 0, 2, eff="next_discount", qty=2),
            C("Thunder", 3, 9, kind="proj", finisher=4),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 7, combo=1),
            C("Up Tilt", 1, 4, eff="aerial_discount"),
            C("Neutral Air", 1, 5, aerial=True),
            C("Forward Air", 1, 3, aerial=True, combo=2),
            C("Back Air", 2, 7, aerial=True),
            C("Up Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("Volt Tackle", 4, 15, kind="fs"),
        copy=C("Thunder Jolt (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Luigi
    "Luigi": dict(
        hp=108, cls="medium", cap=6, passive="plumber_combos",
        deck=[
            shield(2), dodge("medium"),
            C("Poltergust Grab", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Fireball", 1, 3, kind="proj", qty=2),
            C("Green Missile", 1, 3, charge_step=1, charge_max=3,
              misfire=(0.125, 8), qty=2),
            C("Luigi Cyclone", 2, 6, react="grab_escape", react_cost=2),
            C("Super Jump Punch", 2, 3, finisher=9),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Up Air", 1, 3, aerial=True, combo=2, qty=2),
            C("Neutral Air", 1, 4, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=2),
            C("Forward Air", 1, 4, aerial=True),
        ],
        fs=C("Poltergust G-00.0", 4, 15, kind="fs"),
        copy=C("Fireball (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Olimar
    "Olimar": dict(
        hp=102, cls="light", cap=6, passive="pikmin",
        deck=[
            shield(2), dodge("light"),
            C("Up Throw", 1, 4, kind="grab", pikmin=True, qty=2),
            C("Jab", 0, 2),
            C("Pikmin Pluck", 0, kind="util", eff="pluck", qty=3),
            C("Pikmin Throw", 1, kind="proj", eff="pikmin_throw", qty=3),
            C("Pikmin Order", 0, kind="util", eff="order",
              react="order", react_cost=1),
            C("Forward Air", 1, 4, aerial=True, pikmin=True, combo=1, qty=2),
            C("Back Air", 2, 6, aerial=True, pikmin=True, finisher=3),
            C("Forward Smash", 3, 10, smash=True, pikmin=True, qty=2),
            C("Up Smash", 2, 7, pikmin=True, finisher=3),
            C("Winged Pikmin", 1, kind="react", react="winged"),
        ],
        fs=C("End of Day", 4, 12, kind="fs", eff="end_of_day"),
        copy=C("Pikmin Pluck (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Marth
    "Marth": dict(
        hp=108, cls="medium", cap=6, passive="precision",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Forward Tilt", 1, 3, tipper=1, qty=2),
            C("Dancing Blade", 1, 3, eff="dancing_blade", qty=2),
            C("Forward Air", 1, 3, aerial=True, combo=1, tipper=1, qty=2),
            C("Down Air", 2, 5, aerial=True, finisher=4),
            C("Forward Smash", 3, 8, smash=True, tipper=3, qty=2),
            C("Up Smash", 2, 6, tipper=2),
            C("Shield Breaker", 2, 5, smash=True, shield_break=True),
            C("Dolphin Slash", 1, 4, react="grab_escape", react_cost=1,
              escape_dmg=2),
            C("Counter", 2, kind="react", react="counter", qty=2),
        ],
        fs=C("Critical Hit", 4, 14, kind="fs", eff="critical_hit"),
        copy=C("Shield Breaker (Copy)", 2, 6, shield_break=True),
    ),
    # ------------------------------------------------------------ Incineroar
    "Incineroar": dict(
        hp=117, cls="heavy", cap=6, passive="crowd_pleaser",
        deck=[
            shield(2), dodge("heavy"),
            C("Back Throw", 2, 4, kind="grab", finisher=4, qty=2),
            C("Forward Throw", 1, 3, kind="grab", eff="next_discount"),
            C("Forward Tilt", 1, 3, qty=2),
            C("Alolan Whip", 2, 4, kind="grab", finisher=3, qty=2),
            C("Darkest Lariat", 2, 5, uncounterable=True, qty=2),
            C("Up Air", 1, 4, aerial=True),
            C("Cross Chop", 2, 5, aerial=True, finisher=3),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Smash", 3, 9, smash=True),
            C("Forward Smash", 4, 12, smash=True),
            C("Revenge", 1, kind="react", react="revenge", qty=2),
            C("Taunt", 0, kind="util", eff="taunt"),
        ],
        fs=C("Max Malicious Moonsault", 4, 16, kind="fs", eff="moonsault"),
        copy=C("Darkest Lariat (Copy)", 2, 6, uncounterable=True),
    ),
}


def echo(base, name, passive=None, swaps=(), **over):
    """Echo Fighter: copy a base fighter's deck, swap a few cards/passive."""
    b = FIGHTERS[base]
    deck = [dict(c) for c in b["deck"]]
    for old, new in swaps:
        i = next(i for i, c in enumerate(deck) if c["name"] == old)
        new = dict(new, qty=deck[i]["qty"])  # keep the original copy count
        deck[i] = new
    spec = dict(b, deck=deck, passive=passive or b["passive"])
    spec.update(over)
    FIGHTERS[name] = spec


# Dark Samus: same kit, Phazon passive, a faster-charging Charge Shot and a
# Dash Attack in place of Forward Tilt.
echo("Samus", "Dark Samus", passive="phazon",
     swaps=[("Forward Tilt", C("Dash Attack", 1, 3, combo=1)),
            ("Charge Shot", C("Charge Shot", 2, 5, kind="proj", charge_step=3,
                              charge_max=6))],
     hp=113)


# ============================================================ BATCH 2
FIGHTERS.update({
    # ------------------------------------------------------------ Ness
    "Ness": dict(
        hp=109, cls="medium", cap=6, passive="psi",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 4, kind="grab", finisher=6, qty=2),
            C("Jab", 0, 2),
            C("PK Fire", 1, 4, kind="proj", next_bonus=2, qty=2),
            C("PK Thunder", 1, 4, kind="proj"),
            C("PK Thunder 2", 2, 7, finisher=4),
            C("PK Flash", 2, 7, kind="proj"),
            C("PSI Magnet", 1, kind="react", react="absorb"),
            C("Down Tilt", 0, 2, combo=1),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7, combo=1),
            C("Forward Air", 1, 4, aerial=True, combo=2, qty=2),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 1, 4, aerial=True),
            C("Neutral Air", 1, 4, aerial=True),
        ],
        fs=C("PK Starstorm", 4, 15, kind="fs"),
        copy=C("PK Fire (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Captain Falcon
    "Captain Falcon": dict(
        hp=110, cls="medium", cap=6, passive="combo_king",
        deck=[
            shield(2), dodge("medium"),
            C("Down Throw", 1, 3, kind="grab", next_bonus=2, qty=2),
            C("Jab", 0, 2),
            C("Falcon Punch", 4, 14),
            C("Raptor Boost", 2, 6),
            C("Falcon Kick", 2, 6),
            C("Falcon Dive", 2, 5, kind="grab", react="grab_escape", react_cost=2),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Knee Smash", 2, 5, aerial=True, finisher=6, qty=2),
            C("Up Air", 1, 3, aerial=True, combo=2, qty=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2, qty=2),
            C("Back Air", 2, 6, aerial=True),
            C("Down Air", 2, 5, aerial=True, finisher=3),
            C("Up Smash", 2, 7),
        ],
        fs=C("Blue Falcon", 4, 15, kind="fs"),
        copy=C("Falcon Punch (Copy)", 3, 9),
    ),
    # ------------------------------------------------------------ Jigglypuff
    "Jigglypuff": dict(
        hp=100, cls="light", cap=6, passive="floaty",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Rest", 2, 5, finisher=14, eff="rest"),
            C("Pound", 1, 4, shield_break=True, qty=2),
            C("Rollout", 2, 4, charge_step=2, charge_max=6),
            C("Sing", 1, kind="util", eff="fludd"),
            C("Forward Air", 1, 4, aerial=True, combo=1, qty=2),
            C("Back Air", 2, 7, aerial=True, finisher=2, qty=2),
            C("Up Air", 1, 4, aerial=True, combo=1),
            C("Neutral Air", 1, 4, aerial=True),
            C("Down Smash", 2, 6),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 6),
        ],
        fs=C("Puff Up", 4, 15, kind="fs"),
        copy=C("Rollout (Copy)", 2, 6),
    ),
    # ------------------------------------------------------------ Peach
    "Peach": dict(
        hp=106, cls="medium", cap=6, passive="float",
        deck=[
            shield(2), dodge("medium"),
            C("Down Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Vegetable", 1, kind="util", eff="vegetable", qty=3),
            C("Peach Bomber", 2, 6),
            C("Parasol", 2, 5, react="grab_escape", react_cost=2),
            C("Toad", 2, kind="react", react="counter"),
            C("Forward Air", 2, 6, aerial=True, finisher=3),
            C("Neutral Air", 1, 4, aerial=True),
            C("Down Air", 1, 3, aerial=True, combo=2),
            C("Back Air", 1, 4, aerial=True),
            C("Up Air", 1, 4, aerial=True),
            C("Forward Smash", 3, 10, smash=True),
            C("Down Smash", 2, 6),
            C("Up Smash", 2, 6),
        ],
        fs=C("Peach Blossom", 4, 15, kind="fs"),
        copy=C("Vegetable (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Bowser
    "Bowser": dict(
        hp=122, cls="heavy", cap=6, passive="tough_guy",
        deck=[
            shield(2), dodge("heavy"),
            C("Back Throw", 2, 5, kind="grab", finisher=3, qty=2),
            C("Jab", 1, 4),
            C("Fire Breath", 1, 3, kind="proj", qty=2),
            C("Flying Slam", 2, 6, kind="grab", finisher=3, qty=2),
            C("Whirling Fortress", 2, 6, react="grab_escape", react_cost=2),
            C("Bowser Bomb", 3, 9, finisher=3),
            C("Down Tilt", 1, 4),
            C("Forward Tilt", 2, 7),
            C("Forward Smash", 4, 14, smash=True),
            C("Up Smash", 3, 10),
            C("Forward Air", 2, 7, aerial=True),
            C("Back Air", 3, 9, aerial=True, finisher=3),
            C("Up Air", 2, 7, aerial=True),
            C("Neutral Air", 1, 4, aerial=True),
        ],
        fs=C("Giga Bowser Punch", 4, 16, kind="fs"),
        copy=C("Fire Breath (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Ice Climbers
    "Ice Climbers": dict(
        hp=107, cls="medium", cap=6, passive="nana",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Ice Shot", 1, 3, kind="proj", qty=2),
            C("Squall Hammer", 2, 6),
            C("Belay", 2, 5, react="grab_escape", react_cost=2),
            C("Blizzard", 2, 5, kind="proj", combo=1),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 9, smash=True),
            C("Up Smash", 2, 6),
            C("Down Smash", 2, 6),
            C("Forward Air", 2, 6, aerial=True, finisher=3),
            C("Back Air", 1, 3, aerial=True, combo=1),
            C("Neutral Air", 1, 3, aerial=True, combo=1, qty=2),
            C("Up Air", 1, 3, aerial=True),
        ],
        fs=C("Iceberg", 4, 15, kind="fs"),
        copy=C("Ice Shot (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Sheik
    "Sheik": dict(
        hp=105, cls="light", cap=6, passive="swift",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", next_bonus=1, qty=2),
            C("Jab", 0, 2, combo=1),
            C("Needle Storm", 1, 3, kind="proj", charge_step=1, charge_max=2, qty=2),
            C("Burst Grenade", 2, 5, kind="proj"),
            C("Bouncing Fish", 2, 7, finisher=2),
            C("Vanish", 2, 5, react="grab_escape", react_cost=2),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Tilt", 1, 3, combo=2),
            C("Forward Air", 1, 3, aerial=True, combo=2, qty=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Back Air", 1, 4, aerial=True),
            C("Up Air", 1, 3, aerial=True, combo=1),
            C("Up Smash", 2, 7, finisher=3),
            C("Forward Smash", 3, 10, smash=True),
        ],
        fs=C("Sheikah Dance", 4, 15, kind="fs"),
        copy=C("Needle Storm (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Zelda
    "Zelda": dict(
        hp=107, cls="medium", cap=6, passive="magic",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 4, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Nayru's Love", 1, 3, react="cape", react_cost=1),
            C("Din's Fire", 2, 7, kind="proj", finisher=2, qty=2),
            C("Phantom Slash", 2, 6, kind="proj", charge_step=2, charge_max=4),
            C("Farore's Wind", 2, 6, react="grab_escape", react_cost=2),
            C("Down Tilt", 0, 2, combo=1),
            C("Up Tilt", 1, 5),
            C("Lightning Kick (Forward Air)", 2, 6, aerial=True, finisher=5),
            C("Lightning Kick (Back Air)", 2, 6, aerial=True, finisher=5),
            C("Up Air", 2, 6, aerial=True, finisher=2),
            C("Neutral Air", 1, 5, aerial=True),
            C("Down Air", 2, 7, aerial=True),
            C("Up Smash", 2, 8),
            C("Forward Smash", 3, 11, smash=True),
        ],
        fs=C("Triforce of Wisdom", 4, 15, kind="fs"),
        copy=C("Nayru's Love (Copy)", 1, 3),
    ),
})

# Daisy: Echo of Peach. Bloom passive (Smash attacks +1) instead of Float.
echo("Peach", "Daisy", passive="bloom",
     swaps=[("Peach Bomber", C("Daisy Bomber", 2, 6))],
     fs=C("Daisy Blossom", 4, 15, kind="fs"),
     hp=107)

# Peach/Daisy Turnip deck (pulled by Vegetable)
TURNIPS = ([C("Turnip", 0, 2, kind="proj", turnip=True)] * 5
           + [C("Wink Turnip", 0, 4, kind="proj", turnip=True)] * 2
           + [C("Dot-Eyes Turnip", 0, 6, kind="proj", turnip=True),
              C("Stitchface Turnip", 0, 12, kind="proj", turnip=True),
              C("Bob-omb", 0, 8, kind="proj", turnip=True)])
TURNIP_EV = sum(t["dmg"] for t in TURNIPS) / len(TURNIPS)


# ============================================================ BATCH 3
FIGHTERS.update({
    # ------------------------------------------------------------ Pichu
    "Pichu": dict(
        hp=97, cls="light", cap=6, passive="overcharge",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", electric=True, qty=2),
            C("Jab", 0, 2),
            C("Thunder Jolt", 1, 3, kind="proj", electric=True, qty=2),
            C("Skull Bash", 2, 5, electric=True, charge_step=2, charge_max=4),
            C("Agility", 0, 2, eff="next_discount", electric=True, qty=2),
            C("Thunder", 3, 8, kind="proj", finisher=4, electric=True),
            C("Forward Smash", 3, 9, smash=True, electric=True),
            C("Up Smash", 2, 6),
            C("Down Smash", 2, 5, electric=True),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Neutral Air", 1, 3, aerial=True, electric=True),
            C("Forward Air", 1, 3, aerial=True, combo=2, electric=True),
            C("Back Air", 2, 5, aerial=True, electric=True),
            C("Up Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("Volt Tackle", 4, 15, kind="fs"),
        copy=C("Thunder Jolt (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Falco
    "Falco": dict(
        hp=105, cls="light", cap=6, passive="spike",
        deck=[
            shield(2), dodge("light"),
            C("Down Throw", 1, 3, kind="grab", next_bonus=2, qty=2),
            C("Jab", 0, 2),
            C("Blaster", 1, 3, kind="proj", qty=2),
            C("Falco Phantasm", 1, 4, finisher=2),
            C("Fire Bird", 2, 6),
            C("Reflector", 0, 2, react="cape", react_cost=1),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Up Smash", 2, 7),
            C("Forward Smash", 3, 10, smash=True),
            C("Down Air", 2, 5, aerial=True, finisher=4),
            C("Up Air", 1, 3, aerial=True, combo=2, qty=2),
            C("Back Air", 2, 6, aerial=True, finisher=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Forward Air", 1, 4, aerial=True),
        ],
        fs=C("Team Star Fox (Falco)", 4, 15, kind="fs"),
        copy=C("Blaster (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Ganondorf
    "Ganondorf": dict(
        hp=115, cls="heavy", cap=6, passive="dark_power",
        deck=[
            shield(2), dodge("heavy"),
            C("Down Throw", 1, 3, kind="grab", next_bonus=2, qty=2),
            C("Jab", 1, 4),
            C("Warlock Punch", 4, 14),
            C("Flame Choke", 2, 5, kind="grab", next_bonus=3, qty=2),
            C("Wizard's Foot", 2, 7),
            C("Dark Dive", 2, 5, react="grab_escape", react_cost=2),
            C("Down Tilt", 1, 4),
            C("Forward Tilt", 2, 7),
            C("Forward Smash", 4, 13, smash=True),
            C("Up Smash", 3, 9),
            C("Forward Air", 3, 9, aerial=True, finisher=2),
            C("Back Air", 3, 9, aerial=True),
            C("Up Air", 2, 6, aerial=True),
            C("Neutral Air", 1, 4, aerial=True, combo=1),
            C("Down Air", 3, 8, aerial=True, finisher=4),
        ],
        fs=C("Ganon, the Demon King", 4, 16, kind="fs"),
        copy=C("Warlock Punch (Copy)", 3, 10),
    ),
    # ------------------------------------------------------------ Mewtwo
    "Mewtwo": dict(
        hp=104, cls="light", cap=6, passive="telekinesis",
        deck=[
            shield(2), dodge("light"),
            C("Back Throw", 1, 3, kind="grab", finisher=4, qty=2),
            C("Jab", 0, 2),
            C("Shadow Ball", 2, 5, kind="proj", charge_step=2, charge_max=6, qty=2),
            C("Confusion", 1, 3, react="cape", react_cost=1),
            C("Teleport", 1, 3, react="grab_escape", react_cost=1),
            C("Disable", 1, kind="util", eff="disable"),
            C("Up Throw", 2, 4, kind="grab", finisher=4),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Down Tilt", 0, 2, combo=1),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 8),
            C("Forward Air", 2, 7, aerial=True, finisher=2),
            C("Back Air", 2, 7, aerial=True, finisher=2),
            C("Up Air", 1, 4, aerial=True),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("Psystrike", 4, 15, kind="fs"),
        copy=C("Shadow Ball (Copy)", 2, 6, kind="proj"),
    ),
    # ------------------------------------------------------------ Roy
    "Roy": dict(
        hp=110, cls="medium", cap=6, passive="sweetspot",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, hilt=1),
            C("Flare Blade", 2, 6, charge_step=2, charge_max=6),
            C("Double-Edge Dance", 1, 3, eff="dancing_blade", qty=2),
            C("Blazer", 2, 5, react="grab_escape", react_cost=2),
            C("Counter", 2, kind="react", react="counter"),
            C("Forward Tilt", 1, 3, hilt=3, qty=2),
            C("Forward Smash", 3, 10, smash=True, hilt=4),
            C("Up Smash", 2, 6, hilt=3),
            C("Forward Air", 1, 3, aerial=True, combo=1, hilt=1, qty=2),
            C("Back Air", 2, 6, aerial=True, finisher=2),
            C("Down Air", 2, 5, aerial=True, finisher=4),
            C("Neutral Air", 1, 4, aerial=True),
        ],
        fs=C("Critical Hit (Roy)", 4, 14, kind="fs", eff="critical_hit"),
        copy=C("Flare Blade (Copy)", 2, 6),
    ),
    # ------------------------------------------------------------ Mr. Game & Watch
    "Mr. Game & Watch": dict(
        hp=103, cls="light", cap=6, passive="flat",
        deck=[
            shield(2), dodge("light"),
            C("Down Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Chef", 1, 3, kind="proj", qty=2),
            C("Judge", 2, 0, eff="judge", qty=2),
            C("Fire", 1, 3, react="grab_escape", react_cost=1),
            C("Oil Panic", 1, 0, kind="proj", eff="oil_release", react="oil", react_cost=1),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 1, 4, aerial=True, combo=1),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 2, 6, aerial=True, finisher=3),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("Octopus", 4, 15, kind="fs"),
        copy=C("Chef (Copy)", 1, 3, kind="proj"),
    ),
})

# Dr. Mario: Echo of Mario. Hits harder on big moves.
echo("Mario", "Dr. Mario", passive="power_doc",
     swaps=[("Fireball", C("Megavitamin", 1, 4, kind="proj")),
            ("Cape", C("Super Sheet", 1, kind="react", react="cape")),
            ("F.L.U.D.D.", C("Dr. Tornado", 2, 5)),
            ("Jab", C("Jab", 0, 1)),
            ("Back Throw", C("Back Throw", 1, 4, kind="grab"))],
     fs=C("Doctor Finale", 4, 15, kind="fs"),
     copy=C("Megavitamin (Copy)", 1, 4, kind="proj"),
     hp=110)

# Lucina: Echo of Marth. No Tipper, steady damage everywhere.
echo("Marth", "Lucina", passive="steady",
     swaps=[("Forward Tilt", C("Forward Tilt", 1, 4)),
            ("Forward Air", C("Forward Air", 1, 4, aerial=True, combo=1)),
            ("Forward Smash", C("Forward Smash", 3, 10, smash=True)),
            ("Up Smash", C("Up Smash", 2, 7))],
     hp=108)

# Chrom: Echo of Roy. No sweetspots; relentless pressure.
echo("Roy", "Chrom", passive="relentless",
     swaps=[("Jab", C("Jab", 0, 2)),
            ("Forward Tilt", C("Forward Tilt", 1, 4)),
            ("Forward Smash", C("Forward Smash", 3, 11, smash=True)),
            ("Up Smash", C("Up Smash", 2, 7)),
            ("Forward Air", C("Forward Air", 1, 4, aerial=True, combo=1)),
            ("Blazer", C("Soaring Slash", 2, 6, react="grab_escape", react_cost=2))],
     fs=C("Awakening Aether", 4, 15, kind="fs"),
     hp=107)

JUDGE = {1: 2, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7, 8: 8, 9: 18}
JUDGE_EV = sum(JUDGE.values()) / 9


# ============================================================ BATCH 4
FIGHTERS.update({
    # ------------------------------------------------------------ Pit
    "Pit": dict(
        hp=112, cls="medium", cap=6, passive="angel",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Palutena Bow", 1, 3, kind="proj", qty=2),
            C("Upperdash Arm", 2, 6, shield_break=True),
            C("Guardian Orbitars", 1, kind="react", react="cape"),
            C("Power of Flight", 1, 3, react="grab_escape", react_cost=1),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 6),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2, qty=2),
        ],
        fs=C("Lightning Chariot", 4, 15, kind="fs"),
        copy=C("Palutena Bow (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Zero Suit Samus
    "Zero Suit Samus": dict(
        hp=104, cls="light", cap=6, passive="acrobat",
        deck=[
            shield(2), dodge("light"),
            C("Plasma Whip Grab", 1, 3, kind="grab", next_bonus=2, qty=2),
            C("Jab", 0, 2),
            C("Paralyzer", 1, 3, kind="proj", eff="stun", qty=2),
            C("Plasma Whip", 2, 7),
            C("Boost Kick", 2, 6, finisher=5),
            C("Flip Jump", 1, 4, react="grab_escape", react_cost=1),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Down Smash", 2, 7),
            C("Up Smash", 2, 7),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Air", 1, 4, aerial=True, combo=2, qty=2),
            C("Neutral Air", 1, 4, aerial=True, combo=2),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Forward Air", 1, 5, aerial=True),
        ],
        fs=C("Zero Laser (Gunship)", 4, 15, kind="fs"),
        copy=C("Paralyzer (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Wario
    "Wario": dict(
        hp=109, cls="medium", cap=6, passive="garlic",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 4, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Wario Waft", 2, 2, charge_step=3, charge_max=15),
            C("Chomp", 1, 3, kind="grab", eff="chomp", qty=2),
            C("Wario Bike", 2, 7),
            C("Corkscrew", 2, 5, react="grab_escape", react_cost=2),
            C("Dash Attack", 1, 4),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 8),
            C("Forward Air", 1, 5, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 2, 6, aerial=True, finisher=3),
            C("Neutral Air", 1, 3, aerial=True, combo=2, qty=2),
            C("Down Air", 1, 3, aerial=True, combo=1),
        ],
        fs=C("Wario-Man", 4, 15, kind="fs"),
        copy=C("Chomp (Copy)", 1, 3, kind="grab"),
    ),
    # ------------------------------------------------------------ Snake
    "Snake": dict(
        hp=113, cls="medium", cap=6, passive="tactical",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 4, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Hand Grenade", 1, 3, kind="proj", next_bonus=1, qty=2),
            C("Remote Missile", 2, 6, kind="proj"),
            C("C4", 1, kind="util", eff="c4"),
            C("Cypher", 1, 3, react="grab_escape", react_cost=1),
            C("Forward Tilt", 1, 4, combo=1, qty=2),
            C("Up Tilt", 2, 7, finisher=2),
            C("Forward Smash (Rocket)", 3, 10, smash=True),
            C("Up Smash (Mortar)", 2, 6, smash=True),
            C("Down Smash", 2, 6, smash=True),
            C("Neutral Air", 1, 4, aerial=True),
            C("Back Air", 2, 6, aerial=True),
            C("Up Air", 2, 6, aerial=True, finisher=2),
        ],
        fs=C("Covering Fire", 4, 15, kind="fs"),
        copy=C("Hand Grenade (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Pokemon Trainer
    "Pokemon Trainer": dict(
        hp=110, cls="medium", cap=6, passive="trainer",
        deck=[
            shield(2), dodge("medium"),
            C("Grab", 1, 3, kind="grab", qty=2),
            C("Pokemon Change", 0, kind="util", eff="free_switch"),
            # Squirtle
            C("Squirtle: Water Gun", 1, 4, kind="proj", poke="Squirtle"),
            C("Squirtle: Withdraw", 1, 4, poke="Squirtle", react="grab_escape", react_cost=1),
            C("Squirtle: Up Air", 1, 3, aerial=True, combo=2, poke="Squirtle", qty=2),
            C("Squirtle: Forward Tilt", 1, 3, combo=2, poke="Squirtle"),
            # Ivysaur
            C("Ivysaur: Bullet Seed", 2, 7, poke="Ivysaur"),
            C("Ivysaur: Razor Leaf", 1, 3, kind="proj", poke="Ivysaur", qty=2),
            C("Ivysaur: Vine Whip", 2, 6, finisher=3, poke="Ivysaur"),
            C("Ivysaur: Up Smash", 2, 8, poke="Ivysaur"),
            # Charizard
            C("Charizard: Flamethrower", 2, 6, kind="proj", poke="Charizard"),
            C("Charizard: Flare Blitz", 3, 11, poke="Charizard"),
            C("Charizard: Rock Smash", 3, 10, smash=True, poke="Charizard"),
            C("Charizard: Back Air", 2, 7, aerial=True, finisher=3, poke="Charizard"),
        ],
        fs=C("Triple Finish", 4, 15, kind="fs"),
        copy=C("Flamethrower (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Diddy Kong
    "Diddy Kong": dict(
        hp=108, cls="light", cap=6, passive="monkey",
        deck=[
            shield(2), dodge("light"),
            C("Down Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Peanut Popgun", 1, 4, kind="proj", charge_step=1, charge_max=3, qty=2),
            C("Banana Peel", 0, kind="util", eff="banana", next_bonus=2, qty=2),
            C("Monkey Flip", 2, 5, kind="grab"),
            C("Rocketbarrel Boost", 2, 5, react="grab_escape", react_cost=2),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 7),
            C("Forward Air", 2, 6, aerial=True, finisher=2),
            C("Back Air", 1, 4, aerial=True, combo=1),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("Rocketbarrel Barrage", 4, 15, kind="fs"),
        copy=C("Peanut Popgun (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Lucas
    "Lucas": dict(
        hp=109, cls="light", cap=6, passive="psi",
        deck=[
            shield(2), dodge("light"),
            C("Back Throw", 1, 3, kind="grab", finisher=5, qty=2),
            C("Jab", 0, 2),
            C("PK Freeze", 2, 5, kind="proj", eff="stun", charge_step=1, charge_max=3),
            C("PK Fire", 1, 4, kind="proj", qty=2),
            C("PK Thunder", 1, 3, kind="proj"),
            C("PK Thunder 2", 2, 7, finisher=4),
            C("PSI Magnet", 1, kind="react", react="absorb"),
            C("Down Tilt", 0, 2, combo=1),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8, finisher=3),
            C("Down Smash", 2, 7),
            C("Forward Air", 1, 4, aerial=True),
            C("Back Air", 2, 7, aerial=True, finisher=2),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("PK Starstorm (Lucas)", 4, 15, kind="fs"),
        copy=C("PK Freeze (Copy)", 2, 5, kind="proj"),
    ),
})

# Dark Pit: Echo of Pit. Stronger single shots.
echo("Pit", "Dark Pit", passive="silver_bow",
     swaps=[("Palutena Bow", C("Silver Bow", 1, 4, kind="proj")),
            ("Upperdash Arm", C("Electroshock Arm", 2, 7))],
     fs=C("Dark Pit Staff", 4, 15, kind="fs"),
     copy=C("Silver Bow (Copy)", 1, 4, kind="proj"),
     hp=109)


# ============================================================ BATCH 5
FIGHTERS.update({
    # ------------------------------------------------------------ R.O.B.
    "R.O.B.": dict(
        hp=116, cls="heavy", cap=6, passive="gyro",
        deck=[
            shield(2), dodge("heavy"),
            C("Up Throw", 1, 3, kind="grab", next_bonus=2, qty=2),
            C("Jab", 0, 2),
            C("Robo Beam", 1, 3, kind="proj", charge_step=1, charge_max=3, qty=2),
            C("Gyro", 2, 4, kind="proj", charge_step=2, charge_max=6),
            C("Arm Rotor", 2, 6, combo=1),
            C("Robo Burner", 2, 5, react="grab_escape", react_cost=2),
            C("Forward Tilt", 1, 4),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 7),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 2, 6, aerial=True, finisher=2),
            C("Neutral Air", 1, 4, aerial=True),
            C("Down Air", 1, 4, aerial=True),
        ],
        fs=C("Guided Robo Beam", 4, 15, kind="fs"),
        copy=C("Robo Beam (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Toon Link
    "Toon Link": dict(
        hp=107, cls="light", cap=6, passive="zone",
        deck=[
            shield(2), dodge("light"),
            C("Back Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Hero's Bow", 1, 4, kind="proj", qty=2),
            C("Boomerang", 1, 3, kind="proj", next_bonus=1),
            C("Bomb", 1, 3, kind="proj", next_bonus=2, qty=2),
            C("Spin Attack", 2, 6, react="grab_escape", react_cost=2),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 7),
            C("Forward Air", 2, 7, aerial=True),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Back Air", 1, 4, aerial=True, combo=1),
            C("Up Air", 1, 4, aerial=True, finisher=2),
            C("Down Air", 2, 6, aerial=True, finisher=3),
        ],
        fs=C("Triforce Slash", 4, 15, kind="fs"),
        copy=C("Hero's Bow (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Wolf
    "Wolf": dict(
        hp=106, cls="medium", cap=6, passive="predator",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Blaster", 1, 4, kind="proj", qty=2),
            C("Wolf Flash", 2, 6, finisher=3),
            C("Fire Wolf", 2, 5, react="grab_escape", react_cost=2),
            C("Reflector", 0, 2, react="cape", react_cost=1),
            C("Forward Tilt", 1, 4),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Forward Air", 1, 4, aerial=True, combo=1),
            C("Back Air", 2, 6, aerial=True, finisher=3, qty=2),
            C("Neutral Air", 1, 4, aerial=True),
            C("Up Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("Team Star Wolf", 4, 15, kind="fs"),
        copy=C("Blaster (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Villager
    "Villager": dict(
        hp=107, cls="medium", cap=6, passive="pocket",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Pocket", 1, kind="react", react="pocket"),
            C("Lloid Rocket", 2, 7, kind="proj", qty=2),
            C("Timber", 1, 0, eff="timber", qty=2),
            C("Balloon Trip", 1, 3, react="grab_escape", react_cost=1),
            C("Down Tilt", 1, 3),
            C("Forward Smash (Bowling Ball)", 3, 11, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 7),
            C("Forward Air (Slingshot)", 1, 3, kind="proj", aerial=True),
            C("Back Air (Slingshot)", 1, 4, kind="proj", aerial=True, finisher=2),
            C("Neutral Air", 1, 4, aerial=True),
            C("Up Air", 1, 4, aerial=True),
        ],
        fs=C("Dream Home", 4, 15, kind="fs"),
        copy=C("Pocket (Copy)", 1, 4),
    ),
    # ------------------------------------------------------------ Mega Man
    "Mega Man": dict(
        hp=112, cls="medium", cap=6, passive="buster",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab (Mega Buster)", 0, 2, kind="proj"),
            C("Metal Blade", 1, 4, kind="proj", qty=2),
            C("Crash Bomber", 2, 5, kind="proj", next_bonus=2),
            C("Leaf Shield", 1, 3, kind="proj", react="stone", react_cost=1),
            C("Rush Coil", 1, 3, react="grab_escape", react_cost=1),
            C("Forward Tilt (Mega Buster)", 1, 3, kind="proj", combo=1),
            C("Neutral Air (Mega Buster)", 1, 3, kind="proj", aerial=True),
            C("Forward Smash (Charge Shot)", 3, 10, kind="proj", smash=True,
              charge_step=1, charge_max=3),
            C("Up Smash (Spark Shock)", 2, 7),
            C("Down Smash (Flame Blast)", 2, 7),
            C("Up Tilt (Mega Upper)", 2, 6, finisher=4),
            C("Back Air", 2, 6, aerial=True, finisher=2),
            C("Up Air", 2, 6, aerial=True),
            C("Down Air", 2, 5, aerial=True, finisher=3),
        ],
        fs=C("Mega Legends", 4, 15, kind="fs"),
        copy=C("Metal Blade (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Wii Fit Trainer
    "Wii Fit Trainer": dict(
        hp=110, cls="medium", cap=6, passive="fitness",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Sun Salutation", 2, 5, kind="proj", charge_step=2, charge_max=6, qty=2),
            C("Header", 1, 5, kind="proj"),
            C("Super Hoop", 2, 5, react="grab_escape", react_cost=2),
            C("Deep Breathing", 1, kind="util", eff="breath"),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Tilt", 1, 4),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 7),
            C("Forward Air", 2, 7, aerial=True),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("Wii Fit", 4, 15, kind="fs"),
        copy=C("Sun Salutation (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Rosalina & Luma
    "Rosalina & Luma": dict(
        hp=104, cls="light", cap=6, passive="luma",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Luma Shot", 1, 3, kind="proj", charge_step=1, charge_max=3, qty=2),
            C("Star Bits", 1, 3, kind="proj", combo=1),
            C("Gravitational Pull", 1, kind="react", react="cape"),
            C("Launch Star", 1, 3, react="grab_escape", react_cost=1),
            C("Down Tilt", 0, 2, combo=1),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 6),
            C("Forward Air", 1, 4, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 2, 6, aerial=True, finisher=3),
            C("Neutral Air", 1, 3, aerial=True, combo=2, qty=2),
        ],
        fs=C("Power Star", 4, 15, kind="fs"),
        copy=C("Luma Shot (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Little Mac
    "Little Mac": dict(
        hp=107, cls="medium", cap=6, passive="ko_meter",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 3, combo=1),
            C("Straight Lunge", 3, 10, charge_step=2, charge_max=4),
            C("Jolt Haymaker", 2, 6),
            C("Rising Uppercut", 2, 6, react="grab_escape", react_cost=2),
            C("Slip Counter", 2, kind="react", react="counter"),
            C("Forward Tilt", 1, 4, combo=1, qty=2),
            C("Up Tilt", 1, 4, combo=1),
            C("Down Tilt", 0, 2, combo=2),
            C("Dash Attack", 1, 4),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 7),
            C("Neutral Air", 1, 2, aerial=True),
            C("Back Air", 1, 2, aerial=True),
        ],
        fs=C("Giga Mac Rush", 4, 15, kind="fs"),
        copy=C("Straight Lunge (Copy)", 2, 7),
    ),
})

KO_UPPERCUT = C("KO Uppercut", 2, 11, finisher=4, uncounterable=True)


# ============================================================ BATCH 6
FIGHTERS.update({
    # ------------------------------------------------------------ Greninja
    "Greninja": dict(
        hp=106, cls="light", cap=6, passive="ninja",
        deck=[
            shield(2), dodge("light"),
            C("Up Throw", 1, 3, kind="grab", next_bonus=2, qty=2),
            C("Jab", 0, 2, combo=1),
            C("Water Shuriken", 1, 3, kind="proj", charge_step=1, charge_max=3, qty=2),
            C("Shadow Sneak", 2, 7, finisher=3),
            C("Hydro Pump", 1, 2, react="grab_escape", react_cost=1),
            C("Substitute", 2, kind="react", react="counter"),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8, finisher=2),
            C("Down Smash", 2, 6),
            C("Forward Air", 2, 7, aerial=True, finisher=3),
            C("Back Air", 1, 4, aerial=True, combo=1),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 1, 4, aerial=True),
        ],
        fs=C("Secret Ninja Attack", 4, 15, kind="fs"),
        copy=C("Water Shuriken (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Palutena
    "Palutena": dict(
        hp=110, cls="medium", cap=6, passive="goddess",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Autoreticle", 1, 3, kind="proj", qty=2),
            C("Explosive Flame", 2, 7, kind="proj"),
            C("Warp", 1, 3, react="grab_escape", react_cost=1),
            C("Counter/Reflect Barrier", 2, kind="react", react="barrier"),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 8, finisher=2),
            C("Down Smash", 2, 6),
            C("Neutral Air", 1, 3, aerial=True, combo=2, qty=2),
            C("Forward Air", 1, 4, aerial=True),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 1, 4, aerial=True, finisher=2),
        ],
        fs=C("Black Hole Laser", 4, 15, kind="fs"),
        copy=C("Autoreticle (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Pac-Man
    "Pac-Man": dict(
        hp=110, cls="medium", cap=6, passive="arcade",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 3, kind="grab", finisher=3, qty=2),
            C("Jab", 0, 2, combo=1),
            C("Bonus Fruit", 2, 0, kind="proj", eff="fruit", qty=2),
            C("Power Pellet", 2, 6, react="grab_escape", react_cost=2),
            C("Pac-Jump", 1, 4),
            C("Fire Hydrant", 1, kind="util", eff="banana", next_bonus=2),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 7),
            C("Forward Air", 1, 5, aerial=True, combo=1),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 1, 4, aerial=True),
            C("Neutral Air", 1, 3, aerial=True, combo=2, qty=2),
        ],
        fs=C("Super Pac-Man", 4, 15, kind="fs"),
        copy=C("Bonus Fruit (Copy)", 2, 5, kind="proj"),
    ),
    # ------------------------------------------------------------ Robin
    "Robin": dict(
        hp=109, cls="medium", cap=6, passive="tactician",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Thunder", 1, 4, kind="proj", tome=True, charge_step=2, charge_max=6, qty=2),
            C("Arcfire", 2, 6, kind="proj", tome=True, next_bonus=2),
            C("Elwind", 1, 4, kind="proj", tome=True, combo=1),
            C("Nosferatu", 2, 6, kind="grab", tome=True, eff="drain"),
            C("Down Tilt", 0, 2, combo=1),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash (Levin Sword)", 3, 12, smash=True),
            C("Up Smash (Levin Sword)", 2, 8),
            C("Down Smash", 2, 6),
            C("Forward Air (Levin Sword)", 2, 7, aerial=True, finisher=3),
            C("Back Air (Levin Sword)", 2, 7, aerial=True, finisher=3),
            C("Up Air", 2, 6, aerial=True),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("Pair Up", 4, 15, kind="fs"),
        copy=C("Thunder (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Shulk
    "Shulk": dict(
        hp=109, cls="medium", cap=6, passive="monado",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Monado Arts", 0, kind="util", eff="monado", qty=2),
            C("Back Slash", 2, 7, finisher=2),
            C("Air Slash", 2, 6, react="grab_escape", react_cost=2),
            C("Vision", 2, kind="react", react="counter"),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Tilt", 1, 4),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 6),
            C("Forward Air", 1, 4, aerial=True, combo=1),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Neutral Air", 1, 4, aerial=True),
            C("Up Air", 1, 4, aerial=True),
        ],
        fs=C("Chain Attack", 4, 15, kind="fs"),
        copy=C("Monado Buster (Copy)", 1, 5),
    ),
    # ------------------------------------------------------------ Bowser Jr.
    "Bowser Jr.": dict(
        hp=113, cls="heavy", cap=6, passive="clown_car",
        deck=[
            shield(2), dodge("heavy"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 1, 4),
            C("Clown Cannon", 2, 5, kind="proj", charge_step=2, charge_max=6),
            C("Clown Kart Dash", 2, 6, combo=1, qty=2),
            C("Abandon Ship", 2, 5, react="grab_escape", react_cost=2),
            C("Mechakoopa", 1, 3, kind="proj", next_bonus=2),
            C("Forward Tilt", 1, 4),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 7),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 1, 4, aerial=True),
            C("Neutral Air", 1, 4, aerial=True),
            C("Down Air", 1, 4, aerial=True, combo=1),
        ],
        fs=C("Shadow Mario Paint", 4, 15, kind="fs"),
        copy=C("Clown Cannon (Copy)", 2, 6, kind="proj"),
    ),
    # ------------------------------------------------------------ Duck Hunt
    "Duck Hunt": dict(
        hp=106, cls="medium", cap=6, passive="trio",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Trick Shot", 1, 3, kind="proj", next_bonus=1, qty=2),
            C("Clay Shooting", 1, 4, kind="proj"),
            C("Wild Gunman", 2, 0, kind="proj", eff="gunman"),
            C("Duck Jump", 1, 3, react="grab_escape", react_cost=1),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Down Tilt", 1, 3, combo=1),
            C("Forward Smash (Zapper)", 3, 9, kind="proj", smash=True),
            C("Up Smash", 2, 6),
            C("Down Smash", 2, 6),
            C("Forward Air", 1, 4, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("NES Zapper Posse", 4, 15, kind="fs"),
        copy=C("Trick Shot (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Ryu
    "Ryu": dict(
        hp=112, cls="medium", cap=6, passive="true_combo",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 4, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Hadoken", 1, 4, kind="proj", qty=2),
            C("Shoryuken", 2, 5, finisher=6, react="grab_escape", react_cost=2),
            C("Tatsumaki Senpukyaku", 2, 6, combo=1),
            C("Focus Attack", 1, kind="react", react="focus"),
            C("Forward Tilt", 1, 4, combo=1, qty=2),
            C("Down Tilt", 0, 2, combo=2),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 7),
            C("Forward Air", 1, 4, aerial=True),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 1, 4, aerial=True, combo=1),
            C("Neutral Air", 1, 4, aerial=True),
        ],
        fs=C("Shin Shoryuken", 4, 16, kind="fs"),
        copy=C("Hadoken (Copy)", 1, 4, kind="proj"),
    ),
})

# Ken: Echo of Ryu. Fiery Shoryuken, multi-hit Tatsumaki, weaker Hadoken.
echo("Ryu", "Ken", passive="fire_fist",
     swaps=[("Hadoken", C("Hadoken", 1, 3, kind="proj")),
            ("Tatsumaki Senpukyaku", C("Tatsumaki Senpukyaku", 2, 6, combo=2)),
            ("Shoryuken", C("Shoryuken (Flame)", 2, 6, finisher=6,
                            react="grab_escape", react_cost=2))],
     fs=C("Shinryuken", 4, 16, kind="fs"),
     hp=111)

FRUITS = [2, 3, 4, 5, 6, 7, 8, 9]          # Cherry ... Key
GUNMEN = [3, 4, 5, 6, 8]


# ============================================================ BATCH 7
FIGHTERS.update({
    # ------------------------------------------------------------ Cloud
    "Cloud": dict(
        hp=111, cls="medium", cap=6, passive="limit",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Blade Beam", 1, 4, kind="proj", special=True, qty=2),
            C("Cross Slash", 2, 6, special=True),
            C("Climhazzard", 2, 5, special=True, react="grab_escape", react_cost=2),
            C("Finishing Touch", 2, 4, finisher=6, special=True),
            C("Limit Charge", 1, kind="util", eff="limit_charge"),
            C("Up Tilt", 1, 4),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 7),
            C("Up Air", 2, 6, aerial=True, finisher=2),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Forward Air", 2, 6, aerial=True, finisher=3),
            C("Neutral Air", 1, 4, aerial=True, combo=1),
            C("Down Air", 1, 4, aerial=True),
        ],
        fs=C("Omnislash", 4, 15, kind="fs"),
        copy=C("Blade Beam (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Corrin
    "Corrin": dict(
        hp=108, cls="medium", cap=6, passive="dragonblood",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Dragon Fang Shot", 1, 4, kind="proj", charge_step=1, charge_max=3, qty=2),
            C("Dragon Lunge", 2, 6, next_bonus=2),
            C("Dragon Ascent", 2, 5, react="grab_escape", react_cost=2),
            C("Counter Surge", 2, kind="react", react="counter"),
            C("Forward Tilt", 1, 4),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 6),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 1, 4, aerial=True),
        ],
        fs=C("Torrential Roar", 4, 15, kind="fs"),
        copy=C("Dragon Fang Shot (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Bayonetta
    "Bayonetta": dict(
        hp=105, cls="light", cap=6, passive="bullet_climax",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Bullet Arts", 1, 3, kind="proj", qty=2),
            C("Heel Slide", 1, 4, combo=1),
            C("Afterburner Kick", 1, 4, aerial=True, combo=2),
            C("Witch Twist", 1, 3, aerial=True, combo=2, react="grab_escape", react_cost=1),
            C("Witch Time", 2, kind="react", react="witch"),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Forward Air", 1, 3, aerial=True, combo=2),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 1, 4, aerial=True),
            C("Down Air", 2, 5, aerial=True, finisher=3),
        ],
        fs=C("Infernal Climax", 4, 15, kind="fs"),
        copy=C("Bullet Arts (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Inkling
    "Inkling": dict(
        hp=109, cls="light", cap=6, passive="ink",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Splattershot", 1, 3, kind="proj", ink=1, qty=2),
            C("Splat Roller", 2, 7, ink=1),
            C("Splat Bomb", 2, 5, kind="proj", ink=2),
            C("Super Jump", 1, 3, react="grab_escape", react_cost=1),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash (Splat Brush)", 3, 10, smash=True, ink=1),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 6, ink=1),
            C("Forward Air", 1, 4, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 2, 5, aerial=True, finisher=2),
        ],
        fs=C("Killer Wail", 4, 15, kind="fs"),
        copy=C("Splattershot (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Ridley
    "Ridley": dict(
        hp=114, cls="heavy", cap=6, passive="apex",
        deck=[
            shield(2), dodge("heavy"),
            C("Back Throw", 1, 4, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Plasma Breath", 2, 5, kind="proj", charge_step=2, charge_max=6),
            C("Space Pirate Rush", 2, 6, kind="grab", finisher=4),
            C("Wing Blitz", 2, 6, react="grab_escape", react_cost=2),
            C("Skewer", 2, 4, tipper=8),
            C("Forward Tilt", 1, 4),
            C("Down Tilt", 1, 4),
            C("Forward Smash", 4, 13, smash=True),
            C("Up Smash", 3, 9),
            C("Down Smash", 2, 7),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 3, 9, aerial=True, finisher=3),
            C("Up Air", 2, 7, aerial=True, finisher=2),
            C("Neutral Air", 1, 4, aerial=True, combo=1),
            C("Down Air", 3, 8, aerial=True, finisher=4),
        ],
        fs=C("Plasma Scream", 4, 16, kind="fs"),
        copy=C("Plasma Breath (Copy)", 2, 6, kind="proj"),
    ),
    # ------------------------------------------------------------ Simon
    "Simon": dict(
        hp=113, cls="medium", cap=6, passive="whip",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 4, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Axe", 1, 4, kind="proj", qty=2),
            C("Cross", 1, 3, kind="proj", next_bonus=1),
            C("Holy Water", 1, 3, kind="proj", poison=True),
            C("Uppercut", 2, 6, react="grab_escape", react_cost=2),
            C("Forward Tilt", 2, 6),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 6),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 2, 6, aerial=True, finisher=2),
            C("Neutral Air", 1, 4, aerial=True),
            C("Down Air", 2, 5, aerial=True, finisher=3),
        ],
        fs=C("Grand Cross", 4, 15, kind="fs"),
        copy=C("Axe (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ King K. Rool
    "King K. Rool": dict(
        hp=122, cls="heavy", cap=6, passive="belly",
        deck=[
            shield(2), dodge("heavy"),
            C("Back Throw", 2, 5, kind="grab", finisher=3, qty=2),
            C("Jab", 1, 4),
            C("Blunderbuss", 2, 6, kind="proj"),
            C("Crownerang", 1, 4, kind="proj", qty=2),
            C("Propellerpack", 2, 5, react="grab_escape", react_cost=2),
            C("Gut Check", 2, kind="react", react="counter"),
            C("Forward Tilt", 2, 7),
            C("Forward Smash", 4, 13, smash=True),
            C("Up Smash", 3, 9),
            C("Down Smash", 2, 7),
            C("Forward Air", 2, 7, aerial=True),
            C("Back Air", 3, 9, aerial=True, finisher=3),
            C("Up Air", 2, 6, aerial=True, finisher=2),
            C("Neutral Air", 1, 4, aerial=True),
            C("Down Air", 2, 6, aerial=True, finisher=3),
        ],
        fs=C("Blast-o-Matic", 4, 16, kind="fs"),
        copy=C("Blunderbuss (Copy)", 2, 6, kind="proj"),
    ),
    # ------------------------------------------------------------ Isabelle
    "Isabelle": dict(
        hp=107, cls="light", cap=6, passive="pocket",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Pocket", 1, kind="react", react="pocket"),
            C("Lloid Trap", 1, kind="util", eff="trap"),
            C("Fishing Rod", 2, 6, kind="grab", next_bonus=2),
            C("Party Ball", 1, 5, kind="proj"),
            C("Balloon Trip", 1, 3, react="grab_escape", react_cost=1),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 6),
            C("Forward Air", 1, 4, aerial=True),
            C("Back Air", 1, 4, aerial=True, finisher=2),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2, qty=2),
            C("Down Air", 2, 5, aerial=True),
        ],
        fs=C("Dream Town Hall", 4, 15, kind="fs"),
        copy=C("Pocket (Copy)", 1, 4),
    ),
})

# Richter: Echo of Simon. Projectiles hit a little harder.
echo("Simon", "Richter", passive="richter",
     swaps=[("Holy Water", C("Holy Water (Blue Flame)", 1, 3, kind="proj",
                             poison=True, next_bonus=1))],
     fs=C("Grand Cross (Richter)", 4, 15, kind="fs"),
     hp=114)


# ============================================================ BATCH 8
FIGHTERS.update({
    # ------------------------------------------------------------ Young Link
    "Young Link": dict(
        hp=107, cls="light", cap=6, passive="fairy_bow",
        deck=[
            shield(2), dodge("light"),
            C("Back Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Fire Arrow", 1, 4, kind="proj", qty=2),
            C("Boomerang", 1, 3, kind="proj", next_bonus=1),
            C("Bomb", 1, 3, kind="proj", next_bonus=2),
            C("Spin Attack", 2, 6, react="grab_escape", react_cost=2),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 6),
            C("Forward Air", 2, 7, aerial=True),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Back Air", 1, 4, aerial=True, combo=1),
            C("Up Air", 1, 4, aerial=True, finisher=2),
            C("Down Air", 2, 6, aerial=True, finisher=3),
        ],
        fs=C("Triforce Slash (Young Link)", 4, 15, kind="fs"),
        copy=C("Fire Arrow (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Ike
    "Ike": dict(
        hp=113, cls="medium", cap=6, passive="ragnell",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", next_bonus=2, qty=2),
            C("Jab", 0, 3, combo=1),
            C("Eruption", 3, 9, smash=True, charge_step=2, charge_max=6),
            C("Quick Draw", 1, 4, combo=1),
            C("Aether", 2, 6, react="grab_escape", react_cost=2),
            C("Counter", 2, kind="react", react="counter"),
            C("Forward Tilt", 2, 7),
            C("Forward Smash", 4, 14, smash=True),
            C("Up Smash", 3, 9),
            C("Down Smash", 2, 7),
            C("Forward Air", 2, 7, aerial=True, finisher=2),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Neutral Air", 1, 4, aerial=True, combo=1, qty=2),
            C("Up Air", 2, 6, aerial=True),
            C("Down Air", 2, 7, aerial=True, finisher=3),
        ],
        fs=C("Great Aether", 4, 15, kind="fs"),
        copy=C("Eruption (Copy)", 2, 7),
    ),
    # ------------------------------------------------------------ Sonic
    "Sonic": dict(
        hp=107, cls="light", cap=6, passive="sonic_speed",
        deck=[
            shield(2), dodge("light"),
            C("Back Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Homing Attack", 1, 4, qty=2),
            C("Spin Dash", 2, 6, combo=1),
            C("Spin Charge", 2, 5, charge_step=2, charge_max=4),
            C("Spring Jump", 0, 2, react="grab_escape", react_cost=1),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 6),
            C("Down Smash", 2, 6),
            C("Forward Air", 1, 3, aerial=True, combo=2),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 1, 3, aerial=True),
        ],
        fs=C("Super Sonic", 4, 15, kind="fs"),
        copy=C("Homing Attack (Copy)", 1, 4),
    ),
    # ------------------------------------------------------------ King Dedede
    "King Dedede": dict(
        hp=119, cls="heavy", cap=6, passive="royal_armor",
        deck=[
            shield(2), dodge("heavy"),
            C("Back Throw", 2, 5, kind="grab", finisher=3, qty=2),
            C("Jab", 1, 4),
            C("Inhale", 2, 6, kind="grab"),
            C("Gordo Throw", 2, 7, kind="proj", qty=2),
            C("Super Dedede Jump", 3, 9, react="grab_escape", react_cost=2),
            C("Jet Hammer", 3, 10, smash=True, charge_step=2, charge_max=6),
            C("Forward Tilt", 2, 7),
            C("Forward Smash", 4, 14, smash=True),
            C("Up Smash", 3, 9),
            C("Down Smash", 2, 7),
            C("Forward Air", 2, 7, aerial=True),
            C("Back Air", 3, 9, aerial=True, finisher=3),
            C("Up Air", 2, 6, aerial=True, finisher=2),
            C("Neutral Air", 1, 4, aerial=True),
            C("Down Air", 2, 6, aerial=True, finisher=3),
        ],
        fs=C("Dede-Rush", 4, 16, kind="fs"),
        copy=C("Inhale (Copy)", 1, 4, kind="grab"),
    ),
    # ------------------------------------------------------------ Lucario
    "Lucario": dict(
        hp=107, cls="medium", cap=6, passive="aura",
        deck=[
            shield(2), dodge("medium"),
            C("Back Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Aura Sphere", 2, 4, kind="proj", charge_step=2, charge_max=6, qty=2),
            C("Force Palm", 2, 5, kind="grab"),
            C("Extreme Speed", 1, 3, react="grab_escape", react_cost=1),
            C("Double Team", 2, kind="react", react="counter"),
            C("Forward Tilt", 1, 4),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 6),
            C("Forward Air", 1, 4, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 1, 4, aerial=True),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("Mega Lucario", 4, 15, kind="fs"),
        copy=C("Aura Sphere (Copy)", 2, 6, kind="proj"),
    ),
    # ------------------------------------------------------------ Piranha Plant
    "Piranha Plant": dict(
        hp=114, cls="medium", cap=6, passive="potted",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Ptooie", 1, 4, kind="proj", charge_step=1, charge_max=3, qty=2),
            C("Poison Breath", 1, 3, kind="proj", poison=True),
            C("Piranhacopter", 2, 5, react="grab_escape", react_cost=2),
            C("Long-Stem Strike", 2, 6, charge_step=2, charge_max=6),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 6),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 1, 4, aerial=True),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 2, 5, aerial=True, finisher=3),
        ],
        fs=C("Petey Piranha", 4, 15, kind="fs"),
        copy=C("Ptooie (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Joker
    "Joker": dict(
        hp=110, cls="light", cap=6, passive="arsene",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Gun", 1, 3, kind="proj", qty=2),
            C("Eiha", 1, 2, kind="proj", poison=True),
            C("Grappling Hook", 1, 3, kind="grab", react="grab_escape", react_cost=1),
            C("Rebel's Guard", 1, kind="react", react="rebel"),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 6),
            C("Forward Air", 1, 4, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 2, 5, aerial=True, finisher=2),
        ],
        fs=C("All-Out Attack", 4, 15, kind="fs"),
        copy=C("Gun (Copy)", 1, 3, kind="proj"),
    ),
    # ------------------------------------------------------------ Hero
    "Hero": dict(
        hp=112, cls="medium", cap=6, passive="command",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Command Selection", 1, 0, kind="proj", eff="command", qty=2),
            C("Frizz", 1, 3, kind="proj", charge_step=2, charge_max=6),
            C("Zap", 1, 5, kind="proj"),
            C("Woosh", 1, 3, react="grab_escape", react_cost=1),
            C("Forward Tilt", 1, 4),
            C("Forward Smash", 3, 10, smash=True, misfire=(0.125, 10)),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 6),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 1, 4, aerial=True),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 2, 6, aerial=True, finisher=3),
        ],
        fs=C("Gigaslash", 4, 15, kind="fs"),
        copy=C("Frizz (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Banjo & Kazooie
    "Banjo & Kazooie": dict(
        hp=114, cls="medium", cap=6, passive="golden_feathers",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Egg Firing", 1, 4, kind="proj", qty=2),
            C("Rear Egg", 1, 4, kind="proj", next_bonus=1),
            C("Wonderwing", 2, 9, eff="wonderwing", qty=2),
            C("Shock Spring Jump", 1, 3, react="grab_escape", react_cost=1),
            C("Forward Smash", 3, 11, smash=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 6),
            C("Forward Air", 2, 6, aerial=True, finisher=2),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 2, 5, aerial=True, finisher=3),
        ],
        fs=C("The Mighty Jinjonator", 4, 15, kind="fs"),
        copy=C("Egg Firing (Copy)", 1, 3, kind="proj"),
    ),
})

# Hero's Command Selection spell list: (name, damage or effect)
SPELLS = [("Kaboom", 10), ("Kazap", 8), ("Sizzle", 6), ("Magic Burst", 9),
          ("Thwack", "thwack"), ("Psych Up", "psych"), ("Oomph", "oomph"),
          ("Snooze", "snooze")]


# ============================================================ BATCH 9 (final)
FIGHTERS.update({
    # ------------------------------------------------------------ Terry
    "Terry": dict(
        hp=114, cls="medium", cap=6, passive="go",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Power Wave", 1, 4, kind="proj", qty=2),
            C("Burn Knuckle", 2, 6, combo=1),
            C("Crack Shoot", 2, 6, finisher=3),
            C("Rising Tackle", 2, 5, react="grab_escape", react_cost=2),
            C("Power Dunk", 2, 6, finisher=3),
            C("Down Tilt", 0, 2, combo=2),
            C("Forward Tilt", 1, 4),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Forward Air", 1, 4, aerial=True),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Up Air", 1, 4, aerial=True),
        ],
        fs=C("Triple Wolf", 4, 15, kind="fs"),
        copy=C("Power Wave (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Byleth
    "Byleth": dict(
        hp=110, cls="medium", cap=6, passive="relics",
        deck=[
            shield(2), dodge("medium"),
            C("Sword of the Creator Grab", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Failnaught", 2, 6, kind="proj", charge_step=2, charge_max=6, qty=2),
            C("Areadbhar", 2, 7, tipper=3),
            C("Aymr", 3, 12, smash=True),
            C("Sword of the Creator", 1, 3, react="grab_escape", react_cost=1),
            C("Forward Tilt", 1, 4),
            C("Forward Smash (Areadbhar)", 3, 11, smash=True, tipper=2),
            C("Up Smash (Failnaught)", 2, 8, smash=True),
            C("Down Smash (Aymr)", 3, 9, smash=True),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 2, 6, aerial=True, finisher=2),
            C("Neutral Air", 1, 4, aerial=True),
            C("Down Air", 2, 6, aerial=True, finisher=3),
        ],
        fs=C("Progenitor God Kshudra", 4, 15, kind="fs"),
        copy=C("Failnaught (Copy)", 2, 6, kind="proj"),
    ),
    # ------------------------------------------------------------ Min Min
    "Min Min": dict(
        hp=116, cls="medium", cap=6, passive="arms",
        deck=[
            shield(2), dodge("medium"),
            C("ARMS Grab", 1, 4, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Ramram Punch", 1, 4, arm="Ramram", qty=2),
            C("Megawatt Punch", 2, 7, arm="Megawatt", qty=2),
            C("Dragon Laser", 2, 6, kind="proj", arm="Dragon"),
            C("ARMS Spring", 1, 3, react="grab_escape", react_cost=1),
            C("Down Tilt", 1, 3, combo=1),
            C("Forward Smash (Ramram)", 3, 10, smash=True, arm="Ramram"),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 6),
            C("Forward Air", 1, 4, aerial=True, arm="Ramram"),
            C("Back Air", 2, 6, aerial=True, finisher=3, arm="Megawatt"),
            C("Up Air", 1, 4, aerial=True),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
        ],
        fs=C("ARMS Rush", 4, 15, kind="fs"),
        copy=C("Ramram (Copy)", 1, 4),
    ),
    # ------------------------------------------------------------ Steve
    "Steve": dict(
        hp=108, cls="medium", cap=6, passive="craft",
        deck=[
            shield(2), dodge("medium"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab (Sword)", 0, 2, tool=True),
            C("Mine", 0, kind="util", eff="mine", qty=2),
            C("Create Block", 0, kind="react", react="block"),
            C("Minecart", 2, 6, kind="grab"),
            C("Elytra", 1, 3, react="grab_escape", react_cost=1),
            C("TNT", 1, kind="util", eff="c4"),
            C("Forward Tilt (Sword)", 1, 5, tool=True),
            C("Forward Smash (Pickaxe)", 3, 11, smash=True, tool=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 7, tool=True),
            C("Forward Air (Sword)", 2, 7, aerial=True, tool=True),
            C("Back Air (Sword)", 2, 7, aerial=True, finisher=3, tool=True),
            C("Up Air", 1, 4, aerial=True),
            C("Neutral Air", 1, 4, aerial=True, tool=True),
        ],
        fs=C("House of Boom", 4, 15, kind="fs"),
        copy=C("Mine (Copy)", 1, 4),
    ),
    # ------------------------------------------------------------ Sephiroth
    "Sephiroth": dict(
        hp=107, cls="light", cap=6, passive="one_winged",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2),
            C("Shadow Flare", 1, 4, kind="proj"),
            C("Flare", 1, 4, kind="proj", charge_step=2, charge_max=6, qty=2),
            C("Blade Dash", 2, 7),
            C("Octaslash", 2, 5, finisher=5, react="grab_escape", react_cost=2),
            C("Scintilla", 2, kind="react", react="counter"),
            C("Forward Tilt", 1, 4),
            C("Forward Smash", 3, 12, smash=True),
            C("Up Smash", 2, 8),
            C("Down Smash", 2, 6),
            C("Forward Air", 2, 7, aerial=True),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 2, 6, aerial=True, finisher=2),
            C("Neutral Air", 1, 4, aerial=True),
        ],
        fs=C("Supernova", 4, 15, kind="fs"),
        copy=C("Shadow Flare (Copy)", 1, 4, kind="proj"),
    ),
    # ------------------------------------------------------------ Pyra / Mythra
    "Pyra/Mythra": dict(
        hp=110, cls="medium", cap=6, passive="aegis",
        deck=[
            shield(2), dodge("medium"),
            C("Grab", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            # Pyra
            C("Pyra: Flame Nova", 2, 6, poke="Pyra"),
            C("Pyra: Blazing End", 2, 6, kind="proj", poke="Pyra"),
            C("Pyra: Prominence Revolt", 2, 6, poke="Pyra", react="grab_escape", react_cost=2),
            C("Pyra: Forward Smash", 3, 11, smash=True, poke="Pyra"),
            C("Pyra: Up Smash", 2, 8, poke="Pyra"),
            C("Pyra: Forward Air", 2, 6, aerial=True, poke="Pyra"),
            C("Pyra: Back Air", 2, 7, aerial=True, finisher=3, poke="Pyra"),
            # Mythra
            C("Mythra: Photon Edge", 1, 4, poke="Mythra"),
            C("Mythra: Lightning Buster", 2, 6, combo=2, poke="Mythra"),
            C("Mythra: Ray of Punishment", 2, 6, finisher=3, poke="Mythra"),
            C("Mythra: Forward Tilt", 1, 4, combo=1, poke="Mythra"),
            C("Mythra: Neutral Air", 1, 3, aerial=True, combo=2, poke="Mythra"),
            C("Mythra: Up Air", 1, 3, aerial=True, combo=2, poke="Mythra"),
            C("Foresight", 2, kind="react", react="witch"),
        ],
        fs=C("Burning Sword / Sacred Arrow", 4, 15, kind="fs"),
        copy=C("Flame Nova (Copy)", 2, 6),
    ),
    # ------------------------------------------------------------ Kazuya
    "Kazuya": dict(
        hp=115, cls="heavy", cap=6, passive="rage",
        deck=[
            shield(2), dodge("heavy"),
            C("Back Throw", 1, 4, kind="grab", qty=2),
            C("Jab", 0, 3, combo=1),
            C("Devil Fist", 2, 7),
            C("Devil Blaster", 2, 6, kind="proj"),
            C("Heaven's Door", 2, 6, kind="grab", finisher=4),
            C("Devil Wings", 2, 5, react="grab_escape", react_cost=2),
            C("Electric Wind God Fist", 1, 4, combo=1, misfire=(0.2, 3), qty=2),
            C("Tsunami Kick", 1, 4, combo=1),
            C("Down Tilt", 1, 4),
            C("Forward Smash", 4, 13, smash=True),
            C("Up Smash", 3, 9),
            C("Down Smash", 2, 7),
            C("Forward Air", 2, 6, aerial=True),
            C("Back Air", 2, 7, aerial=True, finisher=3),
            C("Up Air", 2, 6, aerial=True),
        ],
        fs=C("Final Blaster", 4, 16, kind="fs"),
        copy=C("Devil Fist (Copy)", 2, 7),
    ),
    # ------------------------------------------------------------ Sora
    "Sora": dict(
        hp=106, cls="light", cap=6, passive="keyblade",
        deck=[
            shield(2), dodge("light"),
            C("Forward Throw", 1, 3, kind="grab", qty=2),
            C("Jab", 0, 2, combo=1),
            C("Magic", 1, 0, kind="proj", eff="magic", qty=2),
            C("Sonic Blade", 2, 6, combo=1),
            C("Aerial Sweep", 1, 3, aerial=True, combo=2, react="grab_escape", react_cost=1),
            C("Counterattack", 2, kind="react", react="counter"),
            C("Up Tilt", 1, 3, eff="aerial_discount"),
            C("Forward Smash", 3, 10, smash=True),
            C("Up Smash", 2, 7),
            C("Down Smash", 2, 6),
            C("Forward Air", 1, 3, aerial=True, combo=2),
            C("Back Air", 2, 6, aerial=True, finisher=3),
            C("Up Air", 1, 3, aerial=True, combo=2),
            C("Neutral Air", 1, 3, aerial=True, combo=2),
            C("Down Air", 2, 5, aerial=True, finisher=2),
        ],
        fs=C("Kingdom Hearts", 4, 15, kind="fs"),
        copy=C("Firaga (Copy)", 1, 4, kind="proj"),
    ),
})

GO_CARDS = [C("Buster Wolf", 2, 11, finisher=4), C("Power Geyser", 2, 10, kind="proj")]
RAGE_DRIVE = C("Rage Drive", 2, 12, finisher=3)


# ============================================================ Meta Knight
FIGHTERS["Meta Knight"] = dict(
    hp=103, cls="light", cap=6, passive="dimensional",
    deck=[
        shield(2), dodge("light"),
        C("Forward Throw", 1, 3, kind="grab", qty=2),
        C("Jab", 0, 2, combo=1),
        C("Mach Tornado", 2, 6, combo=1),
        C("Drill Rush", 2, 6, next_bonus=2),
        C("Shuttle Loop", 2, 5, finisher=4, react="grab_escape", react_cost=2),
        C("Dimensional Cape", 1, 4),
        C("Up Tilt", 1, 3, eff="aerial_discount"),
        C("Forward Tilt", 1, 3, combo=2),
        C("Forward Smash", 3, 10, smash=True),
        C("Up Smash", 2, 6),
        C("Down Smash", 2, 6),
        C("Forward Air", 1, 3, aerial=True, combo=2),
        C("Back Air", 2, 6, aerial=True, finisher=3),
        C("Up Air", 1, 3, aerial=True, combo=2),
        C("Neutral Air", 1, 4, aerial=True),
        C("Down Air", 1, 3, aerial=True, combo=1),
    ],
    fs=C("Darkness Illusion", 4, 15, kind="fs"),
    copy=C("Mach Tornado (Copy)", 2, 6),
)

PASSIVES = {
    "jack_of_all_trades": "Once per turn, discard 1 card to draw 1.",
    "pikmin": "Pikmin Squad (see rules).",
    "precision": "Tipper keyword.",
    "crowd_pleaser": "Once per turn, a Grab that deals damage gives +2 Revenge counters.",
    "cargo": "When a Grab deals damage, your next attack this turn gets +3.",
    "hylian_shield": "The first Projectile that hits you each turn deals 1 less.",
    "power_suit": "Your Projectiles deal +1 damage.",
    "phazon": "Your Projectiles deal +1 damage (Phazon Charge Shot charges faster).",
    "flutter": "Your Aerials can't be Countered. Your Shield blocks 5.",
    "copy_ability": "Copied cards deal +3 damage.",
    "speed": "Your first Aerial each turn costs 1 less.",
    "static": "Grabs deal 1 less damage to you. Your Thunder Jolts deal +1 damage.",
    "plumber_combos": "When a Grab deals damage, your next attack this turn gets +2.",
    "psi": "PSI Magnet absorbs a Projectile and heals you for half its damage.",
    "combo_king": "Every Aerial after your first attack each turn deals +1.",
    "floaty": "Your Aerials deal +1 damage.",
    "float": "Your first Aerial each turn deals +2 damage.",
    "bloom": "Your first Aerial each turn deals +1, and your Turnips deal +1.",
    "tough_guy": "Attacks that would deal 3 or less damage to you deal 1 less.",
    "nana": "While Nana is with you, attacks deal +1 (Grabs +2). Taking 10+ damage from one card knocks Nana out for 2 of your turns.",
    "swift": "Your Combo bonuses are +1 higher.",
    "magic": "Your Projectiles ignore 2 points of Shield.",
    "overcharge": "Electric attacks deal +2, but you take 1 damage each time you play one.",
    "spike": "Your Finisher bonuses are +2 higher.",
    "dark_power": "Attacks that cost 3 or more deal +1.",
    "telekinesis": "Your Grabs deal +2.",
    "sweetspot": "Hilt keyword: bonus if you have 0 Energy left after paying.",
    "flat": "The first attack that hits you each turn deals 1 less.",
    "power_doc": "Attacks with 7+ base damage deal +1.",
    "steady": "Dancing Blade's chain bonus is +4 instead of +3.",
    "relentless": "Every attack after your second each turn deals +1.",
    "angel": "Every Aerial after your first attack each turn deals +1.",
    "silver_bow": "Your Projectiles deal +1 damage.",
    "acrobat": "Your Finisher bonuses apply at 15 HP or less (instead of 12).",
    "garlic": "Chomp heals you for the damage it deals.",
    "tactical": "Your Smash attacks deal +1.",
    "trainer": "Squirtle: Combo bonuses +1. Ivysaur: Projectiles +1. Charizard: attacks +1. Playing another Pokemon's card switches to it: the first switch each turn is free, later ones cost +1 Energy.",
    "monkey": "When a Grab deals damage, your next attack this turn gets +2.",
    "gyro": "Your charging cards gain +1 extra damage each turn.",
    "zone": "Projectiles played after another attack this turn deal +1.",
    "predator": "Your first attack each turn deals +1.",
    "pocket": "Pocket catches a Projectile and adds it to your hand to throw back for 0 Energy.",
    "buster": "Your first Projectile each turn deals +1.",
    "fitness": "Deep Breathing: your attacks deal +2 for the rest of the turn and you heal 4.",
    "luma": "While Luma is with you, attacks deal +1. Taking 9+ damage from one card knocks Luma away for 2 of your turns.",
    "ninja": "Substitute (your Counter) deals back the full damage instead of half.",
    "goddess": "Your Aerials deal +1 if you played a Projectile earlier this turn.",
    "arcade": "Bonus Fruit rolls twice and keeps the better fruit.",
    "tactician": "Tome cards go on cooldown for 2 of your turns after use, then return to your discard. Nosferatu heals half its damage.",
    "monado": "Monado Arts switches stance. Buster: attacks +1, take +1. Shield: take -2, attacks -1. Smash: Finishers +3 and apply at 18 HP.",
    "clown_car": "Hits of 8 or more deal 1 less to you.",
    "trio": "Your hand size is 6.",
    "true_combo": "Once per turn, an attack costing 0-1 (not a Projectile) deals +1 if it follows another attack.",
    "fire_fist": "Like Ryu's true combos, plus your Finisher bonuses are +1 higher.",
    "limit": "Dealing or taking 35 damage charges your Limit. Your next special (Blade Beam, Cross Slash, Climhazzard, Finishing Touch) deals +3 and spends it. Limit Charge adds 10.",
    "dragonblood": "Your first attack each turn that costs 2 or more deals +1.",
    "bullet_climax": "Aerials with Combo deal +1 more when the Combo applies.",
    "ink": "Ink cards add ink to the opponent (max 4, fades 1 per turn). Your attacks deal +1 at 1+ ink, +2 at 3+ ink.",
    "apex": "Attacks that cost 3 or more deal +1.",
    "whip": "Your first melee attack each turn that costs 2 or more deals +1.",
    "richter": "Your Projectiles deal +1 damage.",
    "belly": "The first melee hit each turn that deals 5+ damage to you deals 1 less.",
    "fairy_bow": "When one of your Projectiles hits, your next attack this turn gets +1.",
    "ragnell": "Attacks with 7+ base damage deal +1.",
    "sonic_speed": "Your first 1-cost attack each turn is free.",
    "royal_armor": "Attacks that would deal 3 or less damage to you deal 1 less.",
    "aura": "Your attacks deal +1 below 66% HP and +2 below 33% HP.",
    "potted": "The first Grab each turn against you deals 2 less.",
    "arsene": "Taking 35 damage fills your Rebellion gauge and summons Arsene for 2 of your turns: your attacks deal +2. Rebel's Guard blocks 6 and adds 10 to the gauge.",
    "command": "Command Selection casts a random spell (Kaboom, Kazap, Sizzle, Magic Burst, Thwack, Psych Up, Oomph, Snooze). Forward Smash has a 1-in-8 critical hit for +10.",
    "golden_feathers": "Wonderwing can't be reacted to, but you only have 3 Golden Feathers per game.",
    "go": "When you fall to 35% HP or less, you enter GO! and Buster Wolf and Power Geyser go to your hand (once per game).",
    "relics": "Your Smash attacks get Finisher +3.",
    "arms": "An ARMS attack played right after a different ARM (Ramram, Megawatt, Dragon) deals +2.",
    "craft": "Start with 2 materials. Mine adds 2 (max 4). Tool attacks deal +1 with 1-2 materials and +2 with 3+, using 1 material. Create Block blocks 5 (not Grabs) for 1 material.",
    "one_winged": "Below 50% HP, your attacks deal +2.",
    "aegis": "Pyra: attacks costing 3+ deal +1. Mythra: Aerials deal +1. Playing the other blade's card swaps: the first swap each turn is free, later ones cost +1.",
    "rage": "Below 35% HP, your attacks deal +1 and Rage Drive goes to your hand (once per game).",
    "keyblade": "Your Aerials deal +1. Magic cycles Firaga (burn), Thundaga (Finisher +3), Blizzaga (stun).",
    "dimensional": "After you Dodge, your next attack can't be reacted to.",
    "ko_meter": "Dealing or taking 15 damage fills 1 KO pip. At 3 pips, KO Uppercut (11 dmg, Finisher +4, can't be Countered) goes to your hand.",
}

PIKMIN_COLORS = ["Red", "Yellow", "Blue", "White", "Purple"]
THROW_DMG = {"Red": 5, "Yellow": 4, "Blue": 3, "White": 3, "Purple": 6, "?": 3}
LEAD_PRIORITY = {"Red": 0, "Purple": 1, "Yellow": 2, "White": 3, "Blue": 4}

# How much the AI values keeping a reaction in hand
REACT_KEEP = dict(shield=2.5, dodge=3.5, counter=4.0, revenge=3.0, cape=1.5,
                  grab_escape=1.2, winged=2.0, order=2.0, stone=2.5, absorb=3.0,
                  oil=2.0, pocket=2.5, barrier=4.0, focus=2.5,
                  witch=4.0, rebel=2.5, block=2.5)
# Penalty for spending a reaction card (opportunity cost)
REACT_SPEND = dict(shield=1.0, dodge=3.0, counter=1.0, revenge=1.0, cape=0.5,
                   grab_escape=2.0, winged=1.5, order=1.0, stone=1.5, absorb=0.5,
                   oil=0.5, pocket=0.5, barrier=1.0, focus=1.0,
                   witch=1.0, rebel=1.0, block=0.5)

ATTACK_KINDS = ("melee", "proj", "grab", "fs")


# ----------------------------------------------------------------------------
# DAMAGE TUNING (balance pass): per-fighter card damage adjustments applied on
# top of the deck lists above. HP comes from Smash Ultimate weight (weights.py).
# ----------------------------------------------------------------------------
# TUNING-BEGIN
TUNING = {'Banjo & Kazooie': {'Wonderwing': -1},
 'Bayonetta': {'Bullet Arts': 2, 'Forward Throw': -1},
 'Bowser': {'Back Throw': 3, 'Fire Breath': 3, 'Flying Slam': 3, 'Forward Tilt': 3},
 'Bowser Jr.': {'Down Smash': -1, 'Up Smash': -2},
 'Byleth': {'Areadbhar': 1,
            'Failnaught': 2,
            'Sword of the Creator Grab': 2,
            'Up Smash (Failnaught)': 1},
 'Captain Falcon': {'Down Throw': 1, 'Knee Smash': -3, 'Neutral Air': -1, 'Up Air': -1},
 'Chrom': {'Forward Air': -1, 'Forward Throw': 2},
 'Cloud': {'Forward Throw': -1},
 'Corrin': {'Back Throw': 2, 'Dragon Fang Shot': -2, 'Dragon Lunge': -1, 'Up Smash': -1},
 'Daisy': {'Daisy Bomber': 3, 'Down Smash': 1, 'Down Throw': 2, 'Forward Air': 2},
 'Dark Pit': {'Back Throw': 1, 'Electroshock Arm': 1, 'Silver Bow': 2},
 'Dark Samus': {'Charge Shot': 1, 'Grapple Beam': -1},
 'Diddy Kong': {'Down Smash': -1, 'Down Throw': 1, 'Peanut Popgun': 1},
 'Donkey Kong': {'Cargo Throw': 2, 'Forward Tilt': 1},
 'Dr. Mario': {'Back Throw': -2, 'Megavitamin': -2, 'Up Air': -2},
 'Duck Hunt': {'Back Air': -3,
               'Clay Shooting': -2,
               'Down Smash': -3,
               'Duck Jump': -1,
               'Forward Air': -1,
               'Forward Throw': -1,
               'Trick Shot': -1,
               'Up Smash': -3},
 'Falco': {'Blaster': 2, 'Up Air': 2},
 'Fox': {'Back Throw': 1, 'Up Air': -1, 'Up Smash': -1},
 'Ganondorf': {'Back Air': -1,
               'Dark Dive': -3,
               'Down Throw': -1,
               'Down Tilt': -2,
               'Flame Choke': -3,
               'Forward Air': -2,
               'Forward Tilt': -3,
               'Jab': -2,
               'Neutral Air': -2,
               'Up Air': -3,
               'Up Smash': -2,
               "Wizard's Foot": -3},
 'Greninja': {'Shadow Sneak': -1, 'Up Smash': -2, 'Water Shuriken': -1},
 'Hero': {'Forward Throw': 1, 'Up Smash': 1},
 'Ice Climbers': {'Neutral Air': 2, 'Squall Hammer': 1},
 'Ike': {'Aether': -3,
         'Back Air': -3,
         'Down Air': -3,
         'Down Smash': -3,
         'Forward Air': -3,
         'Forward Throw': -1,
         'Forward Tilt': -3,
         'Neutral Air': -2,
         'Quick Draw': -1,
         'Up Air': -2},
 'Incineroar': {'Alolan Whip': 1, 'Darkest Lariat': 1},
 'Inkling': {'Forward Throw': 2, 'Splat Roller': 1, 'Splattershot': 1},
 'Isabelle': {'Fishing Rod': -1, 'Forward Throw': 1, 'Up Smash': -2},
 'Jigglypuff': {'Back Air': 2, 'Forward Air': 1},
 'Joker': {'Back Air': -2,
           'Down Air': -1,
           'Down Smash': -3,
           'Forward Air': -1,
           'Forward Throw': -1,
           'Gun': -1,
           'Up Smash': -3},
 'Kazuya': {'Back Throw': 2, 'Devil Fist': 1, 'Down Smash': 1, 'Electric Wind God Fist': 1},
 'Ken': {'Back Air': -1,
         'Back Throw': -1,
         'Forward Tilt': -2,
         'Hadoken': -1,
         'Shoryuken (Flame)': -1,
         'Tatsumaki Senpukyaku': -1,
         'Up Smash': -2},
 'King Dedede': {'Back Throw': 2, 'Down Smash': 2, 'Forward Tilt': 3, 'Gordo Throw': 2},
 'King K. Rool': {'Back Throw': 2, 'Crownerang': 3, 'Down Smash': 1},
 'Kirby': {'Back Air': 2, 'Forward Throw': 1, 'Inhale': 1, 'Up Tilt': 1},
 'Link': {'Bow and Arrows': 1, 'Forward Throw': -1, 'Remote Bomb': -1},
 'Little Mac': {'Dash Attack': -1,
                'Down Smash': -3,
                'Forward Smash': -1,
                'Forward Throw': -1,
                'Forward Tilt': -2,
                'Jolt Haymaker': -3,
                'Rising Uppercut': -3,
                'Up Smash': -3,
                'Up Tilt': -2},
 'Lucario': {'Aura Sphere': 3, 'Back Throw': 1, 'Down Smash': 1, 'Up Smash': 1},
 'Lucas': {'PK Fire': -2, 'Up Smash': -1},
 'Lucina': {'Dancing Blade': 1, 'Forward Air': 1, 'Forward Tilt': 2},
 'Luigi': {'Poltergust Grab': 2, 'Up Air': -1},
 'Mario': {'Up Air': -1},
 'Marth': {'Dancing Blade': -1,
           'Down Air': -1,
           'Forward Air': -1,
           'Forward Smash': -1,
           'Forward Throw': -1,
           'Forward Tilt': -1,
           'Shield Breaker': -1,
           'Up Smash': -1},
 'Mega Man': {'Forward Throw': 1, 'Metal Blade': 1},
 'Meta Knight': {'Drill Rush': 2, 'Mach Tornado': 2, 'Up Smash': 2},
 'Mewtwo': {'Back Throw': 1, 'Forward Air': 1, 'Shadow Ball': 2, 'Up Smash': 2},
 'Min Min': {'Megawatt Punch': -1, 'Ramram Punch': 1},
 'Mr. Game & Watch': {'Chef': 2, 'Down Throw': 1},
 'Ness': {'Back Throw': 1},
 'Olimar': {'Up Throw': 2},
 'Pac-Man': {'Back Throw': 1, 'Down Smash': -1, 'Up Smash': -2},
 'Palutena': {'Autoreticle': -1, 'Back Throw': 2, 'Neutral Air': -1},
 'Peach': {'Down Throw': 3, 'Peach Bomber': 2},
 'Pichu': {'Agility': 1, 'Forward Throw': 1, 'Thunder Jolt': 3, 'Up Smash': 1},
 'Pikachu': {'Thunder Jolt': -1},
 'Piranha Plant': {'Forward Throw': -1, 'Ptooie': -2, 'Up Smash': -2},
 'Pit': {'Back Throw': 1, 'Neutral Air': 1, 'Palutena Bow': 1},
 'Pokemon Trainer': {'Grab': 3, 'Ivysaur: Razor Leaf': 1, 'Squirtle: Up Air': 1},
 'Pyra/Mythra': {'Grab': 2, 'Pyra: Back Air': 1, 'Pyra: Up Smash': 1},
 'R.O.B.': {'Down Smash': 1, 'Robo Beam': 1, 'Up Smash': 2, 'Up Throw': 1},
 'Richter': {'Axe': -1, 'Forward Tilt': -1, 'Uppercut': -1},
 'Ridley': {'Back Throw': 1, 'Up Air': -1},
 'Robin': {'Forward Air (Levin Sword)': -1,
           'Forward Throw': 1,
           'Thunder': -2,
           'Up Smash (Levin Sword)': -2},
 'Rosalina & Luma': {'Down Smash': -1, 'Luma Shot': -1, 'Neutral Air': -1, 'Up Smash': -2},
 'Roy': {'Forward Throw': 1},
 'Ryu': {'Back Air': -1, 'Back Throw': -1, 'Forward Tilt': -2, 'Hadoken': -2, 'Up Smash': -1},
 'Samus': {'Charge Shot': 1, 'Grapple Beam': -1, 'Missile': 1},
 'Sephiroth': {'Blade Dash': -1, 'Forward Throw': 1, 'Up Smash': -1},
 'Sheik': {'Forward Throw': 1, 'Needle Storm': -1},
 'Shulk': {'Back Slash': 1, 'Back Throw': 3},
 'Simon': {'Axe': -2, 'Forward Throw': -2, 'Forward Tilt': -1, 'Up Smash': -2, 'Uppercut': -1},
 'Snake': {'Back Throw': 1, 'Hand Grenade': 1},
 'Sonic': {'Back Air': -1, 'Down Smash': -1, 'Homing Attack': -1, 'Spin Dash': -1, 'Up Smash': -1},
 'Sora': {'Aerial Sweep': -1,
          'Back Air': -3,
          'Down Air': -2,
          'Down Smash': -3,
          'Forward Throw': -1,
          'Sonic Blade': -3,
          'Up Smash': -3,
          'Up Tilt': -1},
 'Steve': {'Forward Throw': 1, 'Up Smash': 1},
 'Terry': {'Power Wave': -2, 'Up Smash': -1},
 'Toon Link': {'Back Throw': 2, 'Bomb': -1, "Hero's Bow": -2, 'Up Smash': -1},
 'Villager': {'Forward Throw': 1},
 'Wario': {'Chomp': 1, 'Forward Throw': -2, 'Neutral Air': -1, 'Wario Bike': -1},
 'Wii Fit Trainer': {'Back Throw': 1, 'Sun Salutation': 2},
 'Wolf': {'Back Air': 2, 'Forward Throw': -1},
 'Yoshi': {'Back Throw': 3, 'Egg Throw': 2},
 'Young Link': {'Back Throw': 1, 'Fire Arrow': -2, 'Up Smash': -1},
 'Zelda': {'Back Throw': 1, "Din's Fire": 1, 'Down Air': 2, 'Up Smash': 2},
 'Zero Suit Samus': {'Paralyzer': 2, 'Plasma Whip Grab': 3, 'Up Air': 1}}
# TUNING-END


def apply_tuning():
    for name, changes in TUNING.items():
        for c in FIGHTERS[name]["deck"]:
            if c["name"] in changes:
                c["dmg"] = max(1, c["dmg"] + changes[c["name"]])


apply_tuning()


def validate():
    for name, f in FIGHTERS.items():
        n = sum(c["qty"] for c in f["deck"])
        assert n == 20, f"{name} deck has {n} cards"
        assert f["passive"] in PASSIVES, f"{name}: unknown passive {f['passive']}"


# ----------------------------------------------------------------------------
# PLAYER / GAME STATE
# ----------------------------------------------------------------------------
class Player:
    def __init__(self, name, rng):
        spec = FIGHTERS[name]
        self.name, self.spec, self.rng = name, spec, rng
        self.hp = round(spec["hp"] * CONFIG["hp_mult"])
        self.max_hp = self.hp
        self.oil = 0
        self.c4 = 0
        self.tree = False
        self.cooldown = []   # [card, turns_left]
        self.art = None
        self.focus_stun = False
        self.limit_acc = 0
        self.limit_ready = False
        self.ink = 0
        self.belly_used = False
        self.potted_used = False
        self.trap = False
        self.feathers = 3
        self.materials = 2
        self.go_given = False
        self.rage_given = False
        self.magic_idx = 0
        self.rebellion = 0
        self.arsene = 0
        self.ko_acc = 0
        self.ko_given = False
        self.active = "Pyra" if spec["passive"] == "aegis" else "Squirtle"
        self.flat_used = False
        self.asleep = False
        self.nana = True
        self.nana_back = 0
        self.float_used = False
        self.tdeck = [dict(t) for t in TURNIPS] if spec["passive"] in ("float", "bloom") else []
        rng.shuffle(self.tdeck)
        self.tdisc = []
        self.cap = spec["cap"]
        self.passive = spec["passive"]
        self.deck = [dict(c) for c in spec["deck"] for _ in range(c["qty"])]
        rng.shuffle(self.deck)
        self.hand, self.disc = [], []
        self.energy = 0
        self.meter_acc = 0
        self.meter = 0
        self.fs_given = False
        self.revenge = 0
        self.poison = []  # poison stacks ON this player (turns remaining each)
        self.proj_armor_used = False
        self.static_used = False
        # Olimar
        self.squad = []
        self.pdeck = PIKMIN_COLORS * 2
        rng.shuffle(self.pdeck)
        self.pdisc = []
        # stats
        self.dmg_dealt = 0
        self.fs_played = False
        self.grab_bonus_used = False
        self.charging = None          # card set aside to charge (web game)

    def shield_value(self):
        return 5 if self.passive == "flutter" else CONFIG["shield_value"]

    # --- deck handling ---
    def draw(self, n=1):
        for _ in range(n):
            if not self.deck:
                if not self.disc:
                    return
                self.deck, self.disc = self.disc, []
                self.rng.shuffle(self.deck)
            self.hand.append(self.deck.pop())

    def draw_to(self, size):
        need = size - len(self.hand)
        if need > 0:
            self.draw(need)

    def to_cooldown(self, card):
        card.pop("charge", None)
        card.pop("smash_charge", None)
        card.pop("charging_turns", None)
        self.cooldown.append([card, 2])

    def to_discard(self, card):
        """Move a card that left the hand to the discard pile."""
        card.pop("charge", None)
        card.pop("smash_charge", None)
        card.pop("charging_turns", None)
        if not card.get("temp"):  # copied cards vanish
            self.disc.append(card)

    # --- Peach / Daisy ---
    def pull_turnip(self, game):
        if not self.tdeck:
            self.tdeck, self.tdisc = [dict(t) for t in TURNIPS], []
            self.rng.shuffle(self.tdeck)
        t = dict(self.tdeck.pop(), temp=True)
        self.hand.append(t)
        game.log(f"  {self.name} pulls a {t['name']} ({t['dmg']})")

    # --- Olimar ---
    def pluck(self, game, n=1):
        for _ in range(n):
            if len(self.squad) >= 3:
                return
            if not self.pdeck:
                self.pdeck, self.pdisc = self.pdisc, []
                self.rng.shuffle(self.pdeck)
                if not self.pdeck:
                    return
            color = self.pdeck.pop()
            self.squad.append(color)
            game.log(f"  {self.name} plucks a {color} Pikmin -> squad {self.squad}")

    def lose_lead(self, game):
        if self.squad:
            c = self.squad.pop(0)
            self.pdisc.append(c)
            game.log(f"  {self.name} loses Lead {c} Pikmin")

    def sort_squad(self):
        self.squad.sort(key=lambda c: LEAD_PRIORITY.get(c, 9))


class Game:
    def __init__(self, a, b, rng, verbose=False, capture=False):
        self.rng = rng
        self.p = [Player(a, rng), Player(b, rng)]
        self.turn = 0
        self.over = False
        self.winner = None
        self.method = None
        self.verbose = verbose
        self.capture = capture
        self.events = []
        self.fx_events = []
        # Opening hands are dealt before anyone's first turn, so the second
        # player can react during the first player's turn.
        for i, pl in enumerate(self.p):
            size = CONFIG["first_player_opening_draw"] if i == 0 else CONFIG["hand_size"]
            pl.draw(size + (1 if pl.passive == "trio" else 0))

    def log(self, msg):
        if self.verbose:
            print(msg)
        if self.capture:
            self.events.append(msg.strip())

    def fx(self, kind, **kw):
        """Structured events for the web client's animations."""
        if self.capture:
            self.fx_events.append(dict(kw, kind=kind))

    def other(self, pl):
        return self.p[1] if pl is self.p[0] else self.p[0]

    def end(self, winner, method):
        if not self.over:
            self.over, self.winner, self.method = True, winner, method
            self.log(f"*** {winner.name} wins by {method} ***")


# ----------------------------------------------------------------------------
# DAMAGE
# ----------------------------------------------------------------------------
def deal(game, target, amt, source, method="KO"):
    if amt <= 0 or game.over:
        return
    target.hp -= amt
    source.dmg_dealt += amt
    game.log(f"  {target.name} takes {amt} -> {target.hp} HP")
    game.fx("dmg", target=game.p.index(target), amt=amt, hp=target.hp)
    # Smash Meter
    target.meter_acc += amt
    while target.meter_acc >= CONFIG["meter_per_damage"]:
        target.meter_acc -= CONFIG["meter_per_damage"]
        target.meter += 1
    if target.meter >= CONFIG["meter_needed"] and not target.fs_given:
        target.fs_given = True
        target.hand.append(dict(target.spec["fs"]))
        game.log(f"  {target.name}'s Final Smash is ready!")
    if target.passive == "pikmin" and amt >= CONFIG["lead_loss_damage"]:
        target.lose_lead(game)
    if target.passive == "luma" and target.nana and amt >= 9:
        target.nana, target.nana_back = False, 2
        game.log("  Luma is knocked away!")
    if 0 < target.hp:
        if target.passive == "go" and not target.go_given and target.hp <= 0.35 * target.max_hp:
            target.go_given = True
            target.hand += [dict(c, temp=True) for c in GO_CARDS]
            game.log(f"  {target.name} is in GO! state")
        if target.passive == "rage" and not target.rage_given and target.hp < 0.35 * target.max_hp:
            target.rage_given = True
            target.hand.append(dict(RAGE_DRIVE, temp=True))
            game.log(f"  {target.name} enters Rage!")
    if target.passive == "arsene" and target.arsene == 0:
        target.rebellion += amt
        if target.rebellion >= 35:
            target.rebellion, target.arsene = 0, 2
            game.log(f"  {target.name} summons Arsene!")
    for p in (target, source):
        if p.passive == "limit" and not p.limit_ready:
            p.limit_acc += amt
            if p.limit_acc >= 35:
                p.limit_ready, p.limit_acc = True, 0
                game.log(f"  {p.name}'s Limit is charged!")
        if p.passive == "ko_meter" and not p.ko_given:
            p.ko_acc += amt
            if p.ko_acc >= 45:
                p.ko_given = True
                p.hand.append(dict(KO_UPPERCUT, temp=True))
                game.log(f"  {p.name}'s KO Uppercut is ready!")
    if target.passive == "nana" and target.nana and amt >= 10:
        target.nana, target.nana_back = False, 2
        game.log(f"  Nana is knocked away!")
    if target.hp <= 0:
        game.end(source, method)


# ----------------------------------------------------------------------------
# CARD RESOLUTION (shared by AI dry-runs and real play)
# ----------------------------------------------------------------------------
def new_ctx(me, opp, energy, real=False):
    return dict(energy=energy, prev=None, attacks=0, aerial_disc=False,
                next_disc=False, next_bonus=0, squad=list(me.squad),
                opp_hp=opp.hp, opp_energy=opp.energy, revenge=me.revenge,
                grab_bonus_used=me.grab_bonus_used, real=real, rng=me.rng,
                copy_held=any(c.get("copied") for c in me.hand),
                float_used=me.float_used, nana=me.nana, disable=False,
                oil=me.oil, active=me.active, free_switch=False, switched=False,
                tree=me.tree, buster_used=False, breath=False, proj_played=False,
                art=me.art, limit=me.limit_ready, opp_ink=opp.ink,
                feathers=me.feathers, materials=me.materials, last_arm=None,
                magic=me.magic_idx)


def compute(card, ctx, me):
    """Return resolution info for playing `card` in context, or None if
    unplayable. Mutates ctx to reflect the play (cost, discounts, squad)."""
    kind = card["kind"]
    if kind == "react":
        return None
    if card.get("eff") == "timber" and not ctx["tree"]:
        kind = "util"  # first play plants the sapling
    is_attack = kind in ATTACK_KINDS
    lead = ctx["squad"][0] if ctx["squad"] else None

    if (card.get("pikmin") or card.get("eff") == "pikmin_throw") and not ctx["squad"]:
        return None
    if card.get("eff") == "oil_release" and ctx["oil"] <= 0:
        return None
    if card.get("eff") == "wonderwing" and ctx["feathers"] <= 0:
        return None

    cost = card["cost"]
    poke = card.get("poke")
    if poke and poke != ctx["active"]:
        if ctx["free_switch"]:
            ctx["free_switch"] = False
        elif not ctx["switched"]:
            pass  # first switch each turn is free
        else:
            cost += 1
        ctx["switched"] = True
        ctx["active"] = poke
    if card.get("pikmin") and lead == "Purple":
        cost += 1
    if (is_attack and kind != "fs" and me.passive == "sonic_speed" and card["cost"] == 1
            and not ctx.get("sonic_used")):
        cost -= 1
        ctx["sonic_used"] = True
    if kind == "proj" and me.passive == "buster" and not ctx["buster_used"]:
        ctx["buster_bonus"] = True
        ctx["buster_used"] = True
    if card.get("aerial") and ctx["aerial_disc"]:
        cost -= 1
    if is_attack and ctx["next_disc"]:
        cost -= 1
    if card.get("aerial") and me.passive == "speed" and not ctx.get("speed_used"):
        cost -= 1
    cost = max(0, cost)
    if cost > ctx["energy"]:
        return None

    info = dict(card=card, cost=cost, dmg=0, kind=kind,
                aerial=card.get("aerial", False),
                uncounterable=card.get("uncounterable", False)
                or (card.get("aerial", False) and me.passive == "flutter"),
                shield_break=card.get("shield_break", False),
                ignore=0, poison=False, util_value=0.0, lead=lead,
                sets_bonus=0)

    ctx["energy"] -= cost
    dmg = card["dmg"] + card.get("charge", 0) + card.get("smash_charge", 0)

    # --- Pikmin ---
    if card.get("eff") == "pikmin_throw":
        dmg = THROW_DMG.get(lead, 3)
        if lead == "Yellow":
            info["ignore"] = 2
        if lead == "White":
            info["poison"] = True
        ctx["squad"].pop(0)
    elif card.get("pikmin"):
        if lead == "Red":
            dmg += 2
        elif lead == "Purple":
            dmg += 4
        elif lead == "Blue" and kind == "grab":
            dmg += 3
        elif lead == "Yellow":
            info["ignore"] = 2
        elif lead == "White":
            info["poison"] = True

    # --- passives that change damage ---
    if kind == "proj" and me.passive == "power_suit":
        dmg += 1
    if kind == "proj" and me.passive == "phazon":
        dmg += 1
    if me.passive == "static" and card["name"] == "Thunder Jolt":
        dmg += 1
    if card.get("copied") and me.passive == "copy_ability":
        dmg += 3
    if card.get("aerial") and me.passive == "combo_king" and ctx["attacks"] > 0:
        dmg += 1
    if card.get("aerial") and me.passive == "floaty":
        dmg += 1
    if card.get("aerial") and me.passive == "float" and not ctx["float_used"]:
        dmg += 2
        ctx["float_used"] = True
    if me.passive == "bloom":
        if card.get("aerial") and not ctx["float_used"]:
            dmg += 1
            ctx["float_used"] = True
        if card.get("turnip"):
            dmg += 1
    if is_attack and kind != "fs" and me.passive == "nana" and ctx["nana"]:
        dmg += 2 if kind == "grab" else 1
    if is_attack and kind != "fs" and me.passive == "luma" and ctx["nana"]:
        dmg += 1
    if kind == "proj" and me.passive == "magic":
        info["ignore"] = 2
    if card.get("electric") and me.passive == "overcharge":
        dmg += 2
        info["self_dmg"] = 1
        info["util_value"] -= 0.8
    if is_attack and kind != "fs" and me.passive == "dark_power" and card["cost"] >= 3:
        dmg += 1
    if kind == "grab" and me.passive == "telekinesis":
        dmg += 2
    if is_attack and kind != "fs" and me.passive == "power_doc" and card["dmg"] >= 7:
        dmg += 1
    if is_attack and me.passive == "relentless" and ctx["attacks"] >= 2:
        dmg += 1
    if card.get("aerial") and me.passive == "angel" and ctx["attacks"] > 0:
        dmg += 1
    if ctx.pop("buster_bonus", False):
        dmg += 1
    if card.get("arm") and me.passive == "arms":
        if ctx["last_arm"] and ctx["last_arm"] != card["arm"]:
            dmg += 2
        ctx["last_arm"] = card["arm"]
    if card.get("tool") and me.passive == "craft" and ctx["materials"] > 0:
        dmg += 2 if ctx["materials"] >= 3 else 1
        ctx["materials"] -= 1
    if is_attack and kind != "fs" and me.passive == "one_winged" and me.hp < 0.5 * me.max_hp:
        dmg += 2
    if is_attack and kind != "fs" and me.passive == "rage" and me.hp < 0.35 * me.max_hp:
        dmg += 1
    if card.get("aerial") and me.passive == "keyblade":
        dmg += 1
    if me.passive == "aegis" and is_attack and kind != "fs":
        if ctx["active"] == "Pyra" and card["cost"] >= 3:
            dmg += 1
        elif ctx["active"] == "Mythra" and card.get("aerial"):
            dmg += 1
    if card.get("eff") == "magic":
        spell = ("Firaga", "Thundaga", "Blizzaga")[ctx["magic"]]
        ctx["magic"] = (ctx["magic"] + 1) % 3
        info["spell"] = spell
        if spell == "Firaga":
            dmg = 4
            info["poison"] = True
        elif spell == "Thundaga":
            dmg = 6 + (3 if ctx["opp_hp"] <= CONFIG["finisher_threshold"] else 0)
        else:
            dmg = 4
            ctx["disable"] = True
    if is_attack and kind != "fs" and me.passive == "ragnell" and card["dmg"] >= 7:
        dmg += 1
    if is_attack and kind != "fs" and me.passive == "aura":
        frac = me.hp / me.max_hp
        dmg += 2 if frac < 0.33 else (1 if frac < 0.66 else 0)
    if is_attack and kind != "fs" and me.passive == "arsene" and me.arsene > 0:
        dmg += 2
    if card.get("eff") == "wonderwing":
        ctx["feathers"] -= 1
        info["unreactable"] = True
    if card.get("eff") == "command":
        if ctx["real"]:
            spell, val = ctx["rng"].choice(SPELLS)
            info["spell"] = spell
            if val == "thwack":
                dmg = ctx["opp_hp"] if ctx["opp_hp"] <= 15 else 2
            elif val == "psych":
                dmg = 0
                ctx["next_bonus"] += 4
            elif val == "oomph":
                dmg = 0
                ctx["breath"] = True
            elif val == "snooze":
                dmg = 1
                ctx["disable"] = True
            else:
                dmg = val
        else:
            dmg = 4.6
            info["util_value"] += 0.9
    if (is_attack and kind != "fs" and me.passive == "dragonblood" and card["cost"] >= 2
            and not ctx.get("once_used")):
        dmg += 1
        ctx["once_used"] = True
    if is_attack and kind != "fs" and me.passive == "apex" and card["cost"] >= 3:
        dmg += 1
    if kind == "melee" and me.passive == "whip" and card["cost"] >= 2 and not ctx.get("once_used"):
        dmg += 1
        ctx["once_used"] = True
    if kind == "proj" and me.passive == "richter":
        dmg += 1
    if is_attack and kind != "fs" and me.passive == "ink":
        dmg += 2 if ctx["opp_ink"] >= 3 else (1 if ctx["opp_ink"] >= 1 else 0)
    if card.get("special") and me.passive == "limit" and ctx["limit"]:
        dmg += 3
        ctx["limit"] = False
        info["limit_used"] = True
    if card.get("poison"):
        info["poison"] = True
    if card.get("aerial") and me.passive == "goddess" and ctx["proj_played"]:
        dmg += 1
    if (me.passive in ("true_combo", "fire_fist") and kind == "melee"
            and card["cost"] <= 1 and ctx["attacks"] > 0 and not ctx.get("true_used")):
        dmg += 1
        ctx["true_used"] = True
    if is_attack and kind != "fs" and ctx["art"] == "Buster":
        dmg += 1
    if is_attack and kind != "fs" and ctx["art"] == "Shield":
        dmg -= 1
    if card.get("eff") == "fruit":
        if ctx["real"]:
            rolls = [ctx["rng"].choice(FRUITS) for _ in range(2 if me.passive == "arcade" else 1)]
            dmg = max(rolls)
        else:
            dmg = 6.8 if me.passive == "arcade" else 5.5
    if card.get("eff") == "gunman":
        dmg = ctx["rng"].choice(GUNMEN) if ctx["real"] else sum(GUNMEN) / len(GUNMEN)
    if kind == "proj" and me.passive == "zone" and ctx["attacks"] > 0:
        dmg += 1
    if is_attack and kind != "fs" and me.passive == "predator" and ctx["attacks"] == 0:
        dmg += 1
    if is_attack and kind != "fs" and ctx["breath"]:
        dmg += 2
    if card.get("eff") == "timber":
        if kind == "util":
            ctx["tree"] = True
            info["util_value"] = 4.0
        else:
            dmg = 12
            ctx["tree"] = False
    if kind == "proj" and me.passive == "silver_bow":
        dmg += 1
    if card.get("smash") and me.passive == "tactical":
        dmg += 1
    if me.passive == "trainer" and is_attack and kind != "fs":
        if ctx["active"] == "Charizard":
            dmg += 1
        elif ctx["active"] == "Ivysaur" and kind == "proj":
            dmg += 1
    if card.get("eff") == "judge":
        if ctx["real"]:
            roll = ctx["rng"].randint(1, 9)
            dmg = JUDGE[roll]
            info["judge"] = roll
        else:
            dmg = JUDGE_EV
    if card.get("eff") == "oil_release":
        dmg = int(ctx["oil"] * 1.5)
        ctx["oil"] = 0

    # --- keywords ---
    if card.get("combo") and ctx["attacks"] > 0:
        dmg += card["combo"] + (1 if me.passive == "swift" else 0)
        if me.passive == "bullet_climax" and card.get("aerial"):
            dmg += 1
        if me.passive == "trainer" and ctx["active"] == "Squirtle":
            dmg += 1
    if card.get("eff") == "dancing_blade" and ctx["prev"] == card["name"]:
        dmg += 4 if me.passive == "steady" else 3
    if card.get("tipper") and ctx["energy"] >= 1:
        dmg += card["tipper"]
    thr = 15 if me.passive == "acrobat" else CONFIG["finisher_threshold"]
    if ctx["art"] == "Smash":
        thr = 18
    if card.get("smash") and me.passive == "relics" and ctx["opp_hp"] <= thr:
        dmg += 3
    if card.get("finisher") and ctx["opp_hp"] <= thr:
        dmg += card["finisher"] + (2 if me.passive == "spike" else 0)
        dmg += (3 if ctx["art"] == "Smash" else 0) + (1 if me.passive == "fire_fist" else 0)
    if card.get("hilt") and ctx["energy"] == 0:
        dmg += card["hilt"]
    if card.get("misfire"):
        chance, bonus = card["misfire"]
        if ctx["real"]:
            if ctx["rng"].random() < chance:
                dmg += bonus
                info["misfire"] = True
        else:
            dmg += chance * bonus
    if card.get("eff") == "critical_hit":
        dmg = ctx["opp_hp"] if ctx["opp_hp"] <= 15 else 14
    if is_attack and ctx["revenge"]:
        dmg += ctx["revenge"]
        ctx["revenge"] = 0
    if is_attack and ctx["disable"]:
        info["unreactable"] = True
        ctx["disable"] = False
    if is_attack and ctx["next_bonus"]:
        dmg += ctx["next_bonus"]
        ctx["next_bonus"] = 0

    # --- discounts / effects ---
    if card.get("aerial") and ctx["aerial_disc"]:
        ctx["aerial_disc"] = False
    if card.get("aerial") and me.passive == "speed":
        ctx["speed_used"] = True
    if is_attack and ctx["next_disc"]:
        ctx["next_disc"] = False
    eff = card.get("eff")
    if eff == "aerial_discount":
        ctx["aerial_disc"] = True
    if eff == "next_discount":
        ctx["next_disc"] = True
    bonus = card.get("next_bonus", 0)
    if kind == "proj" and me.passive == "fairy_bow":
        bonus += 1
    if kind == "grab" and me.passive == "cargo":
        bonus += 3
    if kind == "grab" and me.passive in ("plumber_combos", "monkey"):
        bonus += 2
    if bonus:
        ctx["next_bonus"] += bonus
        info["sets_bonus"] = bonus
    if eff == "copy" and not ctx["copy_held"]:
        info["util_value"] = 3.0
        ctx["copy_held"] = True
    if kind == "proj":
        ctx["proj_played"] = True
    if eff == "monado":
        if ctx["opp_hp"] <= 20:
            art = "Smash"
        elif me.hp < 0.35 * me.max_hp:
            art = "Shield"
        else:
            art = "Buster"
        info["util_value"] = 2.5 if art != ctx["art"] else -1
        ctx["art"] = art
    if eff == "drain" and me.passive == "tactician":
        info["util_value"] += 0.3 * min(dmg, me.max_hp - me.hp)
    if eff == "mine":
        info["util_value"] = 1.5 if ctx["materials"] < 4 else -1
        ctx["materials"] = min(4, ctx["materials"] + 2)
    if eff == "limit_charge":
        info["util_value"] = 0.0 if ctx["limit"] else 2.0
    if eff == "trap":
        info["util_value"] = 0.0 if me.trap else 3.5
    if eff == "breath":
        ctx["breath"] = True
        info["util_value"] = 2.0 + (0.6 * min(4, me.max_hp - me.hp) if me.passive == "fitness" else 0)
    if eff == "disable":
        ctx["disable"] = True
        info["util_value"] = 2.0
    if eff == "stun":
        ctx["disable"] = True
        info["util_value"] += 1.0
    if eff == "c4":
        info["util_value"] = 0.0 if me.c4 else 4.5
    if eff == "free_switch":
        ctx["free_switch"] = True
        info["util_value"] = 0.3
    if eff == "banana":
        info["util_value"] = 0.8 * min(1, ctx["opp_energy"])
        ctx["opp_energy"] = max(0, ctx["opp_energy"] - 1)
    if eff == "chomp" and me.passive == "garlic":
        info["util_value"] += 0.6 * min(dmg, me.max_hp - me.hp)
    if eff == "vegetable":
        info["util_value"] = 0.85 * TURNIP_EV
    if eff == "rest":
        info["util_value"] = -2.5  # asleep: no Reactions next turn
    if eff == "fludd":
        info["util_value"] = 1.3 * min(2, ctx["opp_energy"])
        ctx["opp_energy"] = max(0, ctx["opp_energy"] - 2)
    if eff == "pluck":
        room = 3 - len(ctx["squad"])
        add = min(2, room)
        ctx["squad"] += ["?"] * add
        info["util_value"] = 2.2 * add
    if eff == "order":
        info["util_value"] = 0.4 if len(ctx["squad"]) >= 2 else -1
    if eff == "taunt":
        if ctx["revenge"] == 0:
            ctx["revenge"] = 2
            info["util_value"] = 0.5
        else:
            info["util_value"] = -1
    if eff == "end_of_day":
        info["util_value"] = 1.5 * (3 - len(ctx["squad"]))
        ctx["squad"] += ["?"] * (3 - len(ctx["squad"]))
    if kind == "grab" and me.passive == "crowd_pleaser" and not ctx["grab_bonus_used"]:
        ctx["grab_bonus_used"] = True
        ctx["revenge"] = min(CONFIG["revenge_max"], ctx["revenge"] + 2)

    info["dmg"] = dmg
    if is_attack:
        ctx["attacks"] += 1
        ctx["opp_hp"] -= dmg
    ctx["prev"] = card["name"]
    return info


# ----------------------------------------------------------------------------
# AI: PLANNING
# ----------------------------------------------------------------------------
def order_key(c):
    if c["kind"] == "util":
        return (0, 0)
    if c.get("eff") in ("aerial_discount", "next_discount") or c.get("next_bonus"):
        return (1, 0)
    if c["kind"] == "grab":
        return (2, 0)
    if c.get("eff") == "dancing_blade":
        return (3, 0)
    if c.get("eff") == "pikmin_throw":
        return (6, 0)
    if c["kind"] == "fs":
        return (7, 0)
    return (4 + (1 if c.get("finisher") else 0), c["cost"], c.get("aerial", False))


def react_cost(c):
    return c["cost"] if c["kind"] == "react" else c.get("react_cost", c["cost"])


def keep_value(c):
    if c["kind"] == "fs":
        return 999  # never discard
    if c.get("react") and c["kind"] == "react":
        return REACT_KEEP[c["react"]]
    v = 0.35 * c["dmg"]
    if c.get("charge_step"):
        v += 0.8 + 0.6 * c.get("charge", 0)
    if c.get("temp"):
        v += 1.5
    if c.get("react"):
        v = max(v, REACT_KEEP[c["react"]])
    if c["kind"] == "util":
        v = 1.0
    return v


def kept_value(kept, energy_left):
    seen = Counter()
    total = 0.0
    budget = energy_left
    for c in sorted(kept, key=keep_value, reverse=True):
        r = c.get("react")
        if r:
            rc = react_cost(c)
            if rc <= budget:
                budget -= rc
                total += REACT_KEEP[r] * (1.0 if seen[r] == 0 else 0.5)
                seen[r] += 1
            continue
        v = 0.35 * c["dmg"]
        if c.get("charge_step") and c.get("charge", 0) < c["charge_max"]:
            v += 0.5 * c["charge_step"] + 0.3 * c.get("charge", 0)
        total += v
    return total


def dry_run(me, opp, seq, energy):
    ctx = new_ctx(me, opp, energy)
    dmg = util = 0.0
    for c in seq:
        info = compute(c, ctx, me)
        if info is None:
            return None
        dmg += info["dmg"]
        util += info["util_value"]
        if info["poison"]:
            util += 1.5 if len(opp.poison) < CONFIG["poison_max"] else 0.5
    return dmg, util, ctx["energy"]


def plan(me, opp):
    hand = me.hand
    n = len(hand)
    best_score, best = -1e9, ([], [])
    for mask in range(1 << n):
        play = [hand[i] for i in range(n) if mask >> i & 1]
        if any(c["kind"] == "react" for c in play):
            continue
        rest = [hand[i] for i in range(n) if not mask >> i & 1]
        disc_pool = sorted([c for c in rest if c["kind"] != "fs"], key=keep_value)
        base_cost = sum(c["cost"] for c in play)
        if base_cost > me.energy + len(disc_pool) + 3:
            continue
        seq = sorted(play, key=order_key)
        for k in range(len(disc_pool) + 1):
            res = dry_run(me, opp, seq, me.energy + k)
            if res is None:
                continue
            dmg, util, left = res
            kept = [c for c in rest if c not in disc_pool[:k]] if k else rest
            left_c = min(left, me.cap)
            score = dmg + util + kept_value(kept, left_c) + 0.5 * left_c
            if dmg >= opp.hp:
                score += 1000
            if score > best_score:
                best_score, best = score, (seq, disc_pool[:k])
    return best


# ----------------------------------------------------------------------------
# AI: REACTIONS
# ----------------------------------------------------------------------------
def reaction_options(d, info, dmg):
    """Every legal Reaction the defender could play against this hit."""
    if dmg <= 0 or info["kind"] == "fs" or d.asleep or info.get("unreactable"):
        return []
    kind = info["kind"]
    opts = []
    for c in d.hand:
        r = c.get("react")
        if not r:
            continue
        cost = react_cost(c)
        if cost > d.energy:
            continue
        bonus = 0
        if r == "shield":
            if kind == "grab" or info["shield_break"]:
                continue
            prevented = min(dmg, max(0, d.shield_value() - info["ignore"]))
        elif r == "dodge":
            prevented = dmg
        elif r == "counter":
            if kind != "melee" or info["uncounterable"]:
                continue
            prevented, bonus = dmg, (dmg if d.passive == "ninja" else (dmg + 1) // 2)
        elif r == "barrier":
            if kind == "proj":
                prevented, bonus = dmg, dmg
            elif kind == "melee" and not info["uncounterable"]:
                prevented, bonus = dmg, (dmg + 1) // 2
            else:
                continue
        elif r == "block":
            if kind == "grab" or d.materials < 1:
                continue
            prevented = min(5, dmg)
        elif r == "rebel":
            if kind == "grab":
                continue
            prevented, bonus = min(6, dmg), 1.5
        elif r == "witch":
            if kind != "melee":
                continue
            prevented, bonus = dmg, 3
        elif r == "focus":
            if kind == "grab":
                continue
            prevented, bonus = min(5, dmg), 2
        elif r == "revenge":
            if kind != "melee":
                continue
            prevented = dmg // 2
            bonus = 0.8 * min(prevented, CONFIG["revenge_max"] - d.revenge)
        elif r == "cape":
            if kind != "proj":
                continue
            prevented, bonus = dmg, dmg
        elif r == "grab_escape":
            if kind != "grab":
                continue
            prevented, bonus = dmg, c.get("escape_dmg", 0)
        elif r == "winged":
            if not (kind == "grab" or info["aerial"]):
                continue
            prevented = dmg
        elif r == "order":
            if kind != "melee" or not d.squad:
                continue
            prevented, bonus = min(4, dmg), -1.5
        elif r == "oil":
            if kind != "proj":
                continue
            prevented, bonus = dmg, 0.7 * dmg
        elif r == "pocket":
            if kind != "proj":
                continue
            prevented, bonus = dmg, 0.7 * min(dmg, 10)
        elif r == "absorb":
            if kind != "proj":
                continue
            prevented = dmg
            bonus = min((dmg + 1) // 2, d.max_hp - d.hp) if d.passive == "psi" else 0
        elif r == "stone":
            if kind == "grab":
                continue
            prevented = min(6, dmg)
        else:
            continue
        val = prevented + bonus - cost - REACT_SPEND[r]
        if dmg >= d.hp > dmg - prevented:
            val += 100
        opts.append(dict(card=c, prevented=prevented, bonus=bonus, val=val,
                         react=r, cost=cost))
    return opts


def no_reaction_reason(d, info):
    """Why a defender holding Reaction cards couldn't use any (for the web UI)."""
    held = [c for c in d.hand if c.get("react")]
    if not held:
        return None
    kind = info["kind"]
    if kind == "fs":
        return "Final Smashes can't be reacted to"
    if d.asleep:
        return "you're asleep"
    if info.get("unreactable"):
        return "this attack can't be reacted to"
    if all(react_cost(c) > d.energy for c in held):
        return "not enough Energy for your Reactions"
    if kind == "grab":
        return "Shields and Counters can't stop Grabs"
    if kind == "proj":
        return "your Reactions can't stop Projectiles"
    return "none of your Reactions work against this"


def ai_pick_reaction(opts):
    """CPU choice: best-value Reaction worth more than 0.5, else none."""
    best, best_val = None, 0.5
    for o in opts:
        if o["val"] > best_val:
            best, best_val = o, o["val"]
    return best


def choose_reaction(d, info, dmg):
    o = ai_pick_reaction(reaction_options(d, info, dmg))
    return (o["card"], o["prevented"], o["bonus"]) if o else (None, 0, 0)



# ----------------------------------------------------------------------------
# TURN
# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
# TURN
# ----------------------------------------------------------------------------
def begin_turn(game, me, opp, first_turn_p1=False):
    """Start of turn through drawing and the free Energy. Returns a play
    context, or None if the game ended during start-of-turn effects."""
    me.grab_bonus_used = False
    me.float_used = False
    me.asleep = False
    if me.passive in ("nana", "luma") and not me.nana:
        me.nana_back -= 1
        if me.nana_back <= 0:
            me.nana = True
            game.log("  Partner is back!")
    opp.proj_armor_used = False
    opp.static_used = False
    opp.flat_used = False
    opp.belly_used = False
    opp.potted_used = False
    game.log(f"\n-- Turn {game.turn}: {me.name} ({me.hp} HP, {me.energy} En) "
             f"vs {opp.name} ({opp.hp} HP) --")

    # Start of turn: poison, charging cards, auto-pluck
    if me.poison:
        game.log(f"  Poison ticks on {me.name} ({len(me.poison)} stacks)")
        deal(game, me, len(me.poison), opp, method="KO (poison)")
        if game.over:
            return None
        me.poison = [t - 1 for t in me.poison if t > 1]
    if me.ink:
        me.ink -= 1
    if me.c4:
        game.log(f"  {me.name}'s C4 detonates!")
        deal(game, opp, me.c4, me)
        me.c4 = 0
        if game.over:
            return None
    for c in me.hand:
        if c.get("charge_step"):
            step = c["charge_step"] + (1 if me.passive == "gyro" else 0)
            c["charge"] = min(c["charge_max"], c.get("charge", 0) + step)
    if me.charging:
        c = me.charging
        c["charging_turns"] = c.get("charging_turns", 0) + 1
        if c.get("charge_step"):
            step = c["charge_step"] + (1 if me.passive == "gyro" else 0)
            c["charge"] = min(c["charge_max"], c.get("charge", 0) + step)
        if c.get("smash"):
            c["smash_charge"] = CHARGE_SMASH_BONUS
        if c["charging_turns"] == 1:
            game.log(f"  {me.name}'s charged card is ready")
    if me.passive == "pikmin" and len(me.squad) <= 1:
        me.pluck(game, 1)

    # Draw
    size = CONFIG["first_player_opening_draw"] if first_turn_p1 else CONFIG["hand_size"]
    if me.passive == "trio":
        size += 1
    for entry in me.cooldown:
        entry[1] -= 1
    for entry in [e for e in me.cooldown if e[1] <= 0]:
        me.cooldown.remove(entry)
        me.disc.append(entry[0])
    me.draw_to(size)
    if me.passive == "jack_of_all_trades" and me.hand:
        worst = min(me.hand, key=keep_value)
        if keep_value(worst) <= 1.5:
            me.hand.remove(worst)
            me.to_discard(worst)
            me.draw(1)

    me.energy += CONFIG["energy_per_turn"]
    ctx = new_ctx(me, opp, me.energy, real=True)
    if me.focus_stun:
        ctx["disable"] = True
        me.focus_stun = False
    return ctx


def discard_for_energy(game, me, card):
    me.hand.remove(card)
    me.to_discard(card)
    me.energy += 1


def play_card(game, me, opp, card, ctx):
    """Generator: plays one card. If the defender has a legal Reaction it
    yields ("react", info, dmg, options) and expects the chosen option (or
    None) to be sent back. Returns True if the card was played."""
    if game.over or card not in me.hand:
        return False
    ctx["squad"] = list(me.squad)
    ctx["opp_hp"] = opp.hp
    ctx["opp_energy"] = opp.energy
    ctx["energy"] = me.energy
    ctx["active"] = me.active
    info = compute(card, ctx, me)
    if info is None:
        return False
    me.energy = ctx["energy"]
    me.hand.remove(card)
    kind = info["kind"]
    if card["name"] == "KO Uppercut":
        me.ko_given, me.ko_acc = False, 0
    if kind == "fs":
        me.fs_played = True
        card.pop("charge", None)
    elif card.get("tome") and me.passive == "tactician":
        me.to_cooldown(card)
    else:
        me.to_discard(card)
    game.log(f"  {me.name} plays {card['name']} (cost {info['cost']})"
             + (f" for {info['dmg']}" if kind in ATTACK_KINDS else "")
             + (" MISFIRE!" if info.get("misfire") else ""))
    game.fx("play", actor=game.p.index(me), card=card["name"], ckind=kind, cost=info["cost"],
            dmg=info["dmg"] if kind in ATTACK_KINDS else None, misfire=bool(info.get("misfire")))

    # real side effects that the ctx only approximated
    eff = card.get("eff")
    if eff == "pikmin_throw":
        me.pdisc.append(me.squad.pop(0))
    if eff == "pluck":
        me.pluck(game, 2)
    if eff == "order":
        me.sort_squad()
    if eff == "taunt" and me.revenge == 0:
        me.revenge = 2
    if eff == "fludd":
        opp.energy = max(0, opp.energy - 2)
    if eff == "end_of_day":
        me.pluck(game, 3)
    if eff == "vegetable":
        me.pull_turnip(game)
    if eff == "rest":
        me.asleep = True
        game.log(f"  {me.name} falls asleep")
    me.float_used = ctx["float_used"]
    me.oil = ctx["oil"]
    me.tree = ctx["tree"]
    me.feathers = ctx["feathers"]
    me.materials = ctx["materials"]
    me.magic_idx = ctx["magic"]
    if info.get("spell"):
        game.log(f"  Command Selection: {info['spell']}!")
    if info.get("limit_used"):
        me.limit_ready = False
    if eff == "limit_charge" and not me.limit_ready:
        me.limit_acc += 10
        if me.limit_acc >= 35:
            me.limit_ready, me.limit_acc = True, 0
            game.log(f"  {me.name}'s Limit is charged!")
    ctx["limit"] = me.limit_ready
    if eff == "trap" and not me.trap:
        me.trap = True
        game.log(f"  {me.name} sets a Lloid Trap")
    if me.art != ctx["art"]:
        me.art = ctx["art"]
        game.log(f"  {me.name} activates Monado {me.art}")
    if eff == "timber":
        game.log(f"  {me.name} {'plants a sapling' if me.tree else 'chops the tree down!'}")
    if eff == "breath" and me.passive == "fitness":
        heal = min(4, me.max_hp - me.hp)
        me.hp += heal
        game.log(f"  {me.name} breathes deep and heals {heal}")
    if me.active != ctx["active"]:
        game.log(f"  {me.name} switches to {ctx['active']}")
        me.active = ctx["active"]
    if eff == "c4" and not me.c4:
        me.c4 = 6
        game.log(f"  {me.name} plants C4")
    if eff == "banana":
        opp.energy = max(0, opp.energy - 1)
    if info.get("judge"):
        game.log(f"  Judge rolls {info['judge']}!")
    if info.get("self_dmg"):
        deal(game, me, info["self_dmg"], opp, method="KO (Pichu recoil)")
        if game.over:
            return True
    if kind in ATTACK_KINDS:
        me.revenge = 0  # consumed by compute

    if kind not in ATTACK_KINDS:
        return True

    # Defender passives that soften the hit
    dmg = info["dmg"]
    if (kind == "proj" and opp.passive == "hylian_shield"
            and not opp.proj_armor_used and dmg > 0):
        opp.proj_armor_used = True
        dmg = max(0, dmg - 1)
        game.log(f"  {opp.name}'s Hylian Shield blocks 1")

    if kind == "grab" and opp.passive == "static":
        dmg = max(0, dmg - 1)
    if opp.passive == "potted" and kind == "grab" and not opp.potted_used and dmg > 0:
        opp.potted_used = True
        dmg = max(0, dmg - 2)
    if opp.passive in ("tough_guy", "royal_armor") and 0 < dmg <= 3:
        dmg -= 1
    if opp.art == "Buster" and dmg > 0:
        dmg += 1
    elif opp.art == "Shield" and dmg > 0:
        dmg = max(0, dmg - 2)
    if opp.passive == "belly" and not opp.belly_used and kind == "melee" and dmg >= 5:
        opp.belly_used = True
        dmg -= 1
    if opp.passive == "clown_car" and dmg >= 8:
        dmg -= 1
    if opp.passive == "flat" and not opp.flat_used and dmg > 0:
        opp.flat_used = True
        dmg -= 1

    # Defender reacts
    opts = reaction_options(opp, info, dmg)
    if not opts and game.capture and dmg > 0:
        reason = no_reaction_reason(opp, info)
        if reason:
            game.fx("noreact", actor=game.p.index(opp), card=card["name"], reason=reason)
    choice = (yield ("react", info, dmg, opts)) if opts else None
    rc, prevented, bonus = (choice["card"], choice["prevented"], choice["bonus"]) if choice else (None, 0, 0)
    if rc:
        r = rc["react"]
        opp.energy -= react_cost(rc)
        opp.hand.remove(rc)
        opp.to_discard(rc)
        game.log(f"  {opp.name} reacts with {rc['name']}")
        game.fx("react", actor=game.p.index(opp), card=rc["name"], react=r, prevented=prevented)
        if r == "counter" or (r == "barrier" and kind == "melee"):
            back = dmg if opp.passive == "ninja" else (dmg + 1) // 2
            deal(game, me, back, opp, method="KO (counter/reflect)")
            dmg = 0
        elif r == "barrier":
            deal(game, me, dmg, opp, method="KO (counter/reflect)")
            dmg = 0
        elif r == "block":
            dmg -= prevented
            opp.materials -= 1
        elif r == "rebel":
            dmg -= prevented
            if opp.arsene == 0:
                opp.rebellion += 10
                if opp.rebellion >= 35:
                    opp.rebellion, opp.arsene = 0, 2
                    game.log(f"  {opp.name} summons Arsene!")
        elif r == "witch":
            dmg = 0
            opp.focus_stun = True
            game.log(f"  Witch Time! {me.name} is slowed")
        elif r == "focus":
            dmg -= prevented
            opp.focus_stun = True
            game.log(f"  {opp.name} absorbs the hit and will crumple the next attack")
        elif r == "cape":
            deal(game, me, dmg, opp, method="KO (counter/reflect)")
            dmg = 0
        elif r == "pocket":
            pk = C(f"Pocketed {card['name']}", 0, min(dmg, 10), kind="proj", temp=True)
            opp.hand.append(pk)
            game.log(f"  {opp.name} pockets it ({pk['dmg']})")
            dmg = 0
        elif r == "oil":
            opp.oil = min(12, opp.oil + dmg)
            game.log(f"  {opp.name} stores {dmg} in Oil Panic ({opp.oil})")
            dmg = 0
        elif r == "absorb":
            if opp.passive == "psi":
                heal = min((dmg + 1) // 2, opp.max_hp - opp.hp)
                opp.hp += heal
                game.log(f"  {opp.name} absorbs and heals {heal}")
            dmg = 0
        elif r == "revenge":
            gained = min(prevented, CONFIG["revenge_max"] - opp.revenge)
            opp.revenge += gained
            dmg -= prevented
        elif r == "grab_escape":
            deal(game, me, rc.get("escape_dmg", 0), opp)
            dmg = 0
        elif r == "order":
            opp.lose_lead(game)
            dmg -= prevented
        else:
            dmg -= prevented
            if r == "dodge" and opp.passive == "dimensional":
                opp.focus_stun = True
                game.log(f"  {opp.name} vanishes with Dimensional Cape")
        if game.over:
            return True
    ctx["revenge"] = me.revenge  # only real hits grant Revenge
    if eff == "stun" and dmg <= 0:
        ctx["disable"] = False
    if dmg > 0 and card.get("ink") and me.passive == "ink":
        opp.ink = min(4, opp.ink + card["ink"])
        ctx["opp_ink"] = opp.ink
    if dmg > 0 and opp.trap and kind in ("melee", "grab"):
        opp.trap = False
        game.log(f"  {me.name} sets off the Lloid Trap!")
        deal(game, me, 6, opp)
        if game.over:
            return True
    if eff == "drain" and me.passive == "tactician" and dmg > 0:
        heal = min((dmg + 1) // 2, me.max_hp - me.hp)
        me.hp += heal
        game.log(f"  {me.name} drains {heal}")
    if eff == "chomp" and me.passive == "garlic" and dmg > 0:
        heal = min(dmg, me.max_hp - me.hp)
        me.hp += heal
        game.log(f"  {me.name} chomps and heals {heal}")
    if dmg <= 0 and info["sets_bonus"]:
        ctx["next_bonus"] = max(0, ctx["next_bonus"] - info["sets_bonus"])
    if dmg > 0:
        method = "Critical Hit" if eff == "critical_hit" and dmg >= opp.hp else "KO"
        if kind == "fs" and method == "KO":
            method = "KO (Final Smash)"
        deal(game, opp, dmg, me, method=method)
        if info["poison"]:
            if len(opp.poison) < CONFIG["poison_max"]:
                opp.poison.append(CONFIG["poison_duration"])
            else:  # at max stacks: refresh the oldest
                opp.poison[opp.poison.index(min(opp.poison))] = CONFIG["poison_duration"]
        if kind == "grab" and me.passive == "crowd_pleaser" and not me.grab_bonus_used:
            me.grab_bonus_used = True
            me.revenge = min(CONFIG["revenge_max"], me.revenge + 2)
            ctx["revenge"] = me.revenge
        pass
        if eff == "copy" and opp.spec.get("copy") and not any(
                c.get("copied") for c in me.hand):
            cp = dict(opp.spec["copy"], temp=True, copied=True)
            me.hand.append(cp)
            game.log(f"  {me.name} copies {cp['name']}")
    return True


CHARGE_SMASH_BONUS = 3


def can_charge(me, card):
    """Smash attacks and cards that build charge can be set aside to charge."""
    return (card in me.hand and me.charging is None and me.energy >= 1
            and card["kind"] not in ("react", "fs", "util")
            and (card.get("smash") or card.get("charge_step")))


def charge_card(game, me, card):
    """Pay 1 Energy and set a card aside face-down to charge.
    Smash attacks: release next turn for +3 damage (or they fizzle).
    Charging cards: keep building every turn until you release them."""
    me.hand.remove(card)
    me.energy -= 1
    card["charging_turns"] = 0
    me.charging = card
    game.log(f"  {me.name} starts charging a card")
    game.fx("charge", actor=game.p.index(me))


def end_turn(me, game=None):
    c = me.charging
    if c and c.get("charging_turns", 0) >= 1 and not c.get("charge_step"):
        me.charging = None
        me.to_discard(c)
        if game:
            game.log(f"  {me.name}'s charged {c['name']} fizzles")
    if me.arsene > 0:
        me.arsene -= 1
    me.energy = min(me.energy, me.cap)


def drive(gen, pick):
    """Run a play_card generator, answering Reaction requests with pick(opts)."""
    try:
        req = next(gen)
        while True:
            req = gen.send(pick(req[3]))
    except StopIteration as e:
        return e.value


def take_turn(game, me, opp, first_turn_p1=False):
    """CPU turn (used by the simulator)."""
    ctx = begin_turn(game, me, opp, first_turn_p1)
    if ctx is None:
        return
    seq, discards = plan(me, opp)
    for c in discards:
        discard_for_energy(game, me, c)
    if discards:
        game.log(f"  Discards {[c['name'] for c in discards]} for energy -> {me.energy}")
    ctx["energy"] = me.energy
    for card in seq:
        if game.over:
            return
        drive(play_card(game, me, opp, card, ctx), ai_pick_reaction)
    if not game.over:
        end_turn(me)


def play_game(a, b, rng, verbose=False):
    g = Game(a, b, rng, verbose)
    order = g.p
    g.p[1].energy = CONFIG["p2_start_energy"]
    first = True
    while not g.over and g.turn < CONFIG["max_turns"]:
        g.turn += 1
        me = order[(g.turn - 1) % 2]
        take_turn(g, me, g.other(me), first_turn_p1=first)
        first = False
    return g


# ----------------------------------------------------------------------------
# RUNNING / REPORTING
# ----------------------------------------------------------------------------
def run_matchup(args):
    a, b, games, seed = args
    rng = random.Random(f"{seed}-{a}-{b}")
    r = dict(a=a, b=b, a_wins=0, games=0, rounds=[], first_wins=0, draws=0,
             methods=Counter(), fs={a: 0, b: 0}, dpr={a: [], b: []})
    for i in range(games):
        p1, p2 = (a, b) if i % 2 == 0 else (b, a)
        g = play_game(p1, p2, rng)
        rounds = (g.turn + 1) // 2
        r["games"] += 1
        r["rounds"].append(rounds)
        for slot, pl in enumerate(g.p):
            key = pl.name if a != b else (a if slot == 0 else b)
            if pl.fs_played:
                r["fs"][key] += 1
            r["dpr"][key].append(pl.dmg_dealt / max(1, rounds))
        if not g.over:
            r["draws"] += 1
            continue
        if g.winner is g.p[0]:
            r["first_wins"] += 1
        r["methods"][(g.winner.name, g.method)] += 1
        if g.winner.name == a and a != b:
            r["a_wins"] += 1
    return r


def run(games, seed, names=None, procs=None):
    names = names or list(FIGHTERS)
    jobs = [(a, b, games, seed) for i, a in enumerate(names) for b in names[i:]]
    if procs == 1:
        results = list(map(run_matchup, jobs))
    else:
        with mp.Pool(procs) as pool:
            results = pool.map(run_matchup, jobs)
    return summarize(results, names, games, seed)


def summarize(results, names, games, seed):
    wr = {}                       # (a, b) -> win% for a
    rounds = {}
    methods = defaultdict(Counter)
    fs_used, fighter_games = Counter(), Counter()
    dpr = defaultdict(list)
    first_wins = total = draws = 0
    for r in results:
        a, b = r["a"], r["b"]
        decided = r["games"] - r["draws"]
        if a != b:
            wr[(a, b)] = 100 * r["a_wins"] / max(1, decided)
            wr[(b, a)] = 100 - wr[(a, b)]
        avg = sum(r["rounds"]) / len(r["rounds"])
        rounds[(a, b)] = rounds[(b, a)] = avg
        first_wins += r["first_wins"]
        total += decided
        draws += r["draws"]
        for (w, m), c in r["methods"].items():
            methods[w][m] += c
        fighter_games[a] += r["games"]
        fighter_games[b] += r["games"]  # mirror: both slots are this fighter
        for k in ((a, b) if a != b else (a,)):
            fs_used[k] += r["fs"][k]
            dpr[k] += r["dpr"][k]

    overall = {a: sum(wr[(a, b)] for b in names if b != a) / max(1, len(names) - 1)
               for a in names}
    order = sorted(names, key=lambda n: -overall[n])
    out = [f"Smash Deckbuilder sim: {games} games per matchup, seed {seed}, "
           f"{len(names)} fighters\n"]

    out.append("OVERALL (excluding mirrors)")
    out.append(f"  {'Fighter':<12}{'Win%':>6}{'Rounds':>8}{'Dmg/rnd':>9}{'FS%':>6}"
               f"   Best matchup / Worst matchup")
    for a in order:
        others = [b for b in names if b != a]
        best = max(others, key=lambda b: wr[(a, b)])
        worst = min(others, key=lambda b: wr[(a, b)])
        avg_r = sum(rounds[(a, b)] for b in names) / len(names)
        d = dpr[a]
        out.append(f"  {a:<12}{overall[a]:>5.1f}%{avg_r:>8.1f}{sum(d) / len(d):>9.1f}"
                   f"{100 * fs_used[a] / fighter_games[a]:>5.0f}%"
                   f"   {best} {wr[(a, best)]:.0f}% / {worst} {wr[(a, worst)]:.0f}%")
    allr = [rounds[(a, b)] for a in names for b in names]
    out.append(f"\n  Average game length: {sum(allr) / len(allr):.1f} rounds")
    out.append(f"  First-player win rate: {100 * first_wins / max(1, total):.1f}%"
               f"   (draws/timeouts: {draws})")

    lopsided = sorted({tuple(sorted((a, b))) for a in names for b in names
                       if a != b and abs(wr[(a, b)] - 50) > 15},
                      key=lambda p: -abs(wr[p] - 50))
    out.append(f"\nMATCHUPS OUTSIDE 35-65% ({len(lopsided)})")
    for a, b in lopsided:
        hi, lo = (a, b) if wr[(a, b)] > 50 else (b, a)
        out.append(f"  {hi} beats {lo} {wr[(hi, lo)]:.0f}%")

    short = {n: n[:8] for n in names}
    w = 9
    out.append("\nWIN RATE MATRIX (row vs column)")
    out.append(" " * 12 + "".join(f"{short[n]:>{w}}" for n in order))
    for a in order:
        row = f"{a:<12}"
        for b in order:
            row += f"{'--':>{w}}" if a == b else f"{wr[(a, b)]:>{w - 1}.0f}%"
        out.append(row)

    out.append("\nHOW EACH FIGHTER WINS")
    for a in order:
        tot = sum(methods[a].values()) or 1
        parts = ", ".join(f"{m} {100 * c / tot:.0f}%" for m, c in methods[a].most_common())
        out.append(f"  {a:<12}{parts}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=300)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--only", nargs="+", help="only these fighters")
    ap.add_argument("--procs", type=int, default=None, help="worker processes")
    ap.add_argument("--hp-mult", type=float, default=None, help="scale all HP")
    ap.add_argument("--p2-energy", type=int, default=None,
                    help="Energy Player 2 starts with")
    ap.add_argument("--meter", type=int, default=None,
                    help="Meter needed for Final Smash")
    ap.add_argument("--log", nargs=2, metavar=("P1", "P2"),
                    help="print a full log of one game")
    args = ap.parse_args()
    validate()
    if args.hp_mult is not None:
        CONFIG["hp_mult"] = args.hp_mult
    if args.p2_energy is not None:
        CONFIG["p2_start_energy"] = args.p2_energy
    if args.meter is not None:
        CONFIG["meter_needed"] = args.meter
    if args.log:
        play_game(args.log[0], args.log[1], random.Random(args.seed), verbose=True)
        return
    print(run(args.games, args.seed, args.only, args.procs))


if __name__ == "__main__":
    main()
