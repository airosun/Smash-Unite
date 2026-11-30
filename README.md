# Smash Unite

A 1v1 deck-building card game built around fighters from Super Smash Bros. Ultimate.
Every fighter (82 of them; Pokémon Trainer is one deck) has a fixed 20-card deck made
from their moveset, HP based on their in-game weight, a passive ability and a Final Smash.

Play in the browser against the CPU or against a friend with a 4-letter room code.

## How a turn works
1. **Start of turn:** draw back up to 5 cards and gain 1 Energy.
2. **Charge phase:** discard any cards for +1 Energy each.
3. **Play phase:** play the cards you can afford. Unspent Energy carries over (cap 6)
   so you can pay for Reactions on your opponent's turn.

When you're attacked and hold a legal Reaction (Shield, Dodge, Counter, Reflector,
grab escapes and fighter-specific ones), you choose whether to use it or take the hit.
Shields beat attacks, Grabs beat Shields, and the first fighter to 0 HP loses.
Player 2 starts with 2 Energy to offset going second.

## Project layout
| Path | What it is |
|---|---|
| `smash_sim.py` | The game engine: every fighter, card, passive and mechanic, plus the AI and the balance simulator |
| `weights.py` | Smash Ultimate weights used to set HP |
| `server.py`, `match.py`, `card_text.py` | FastAPI + WebSocket server and interactive match logic |
| `static/` | Browser client (HTML/CSS/JS) |
| `tools/` | Balance tools: tune damage, tune HP, export `decks.md` |
| `decks.md` | Readable list of every deck |

## Run locally
```bash
pip install -r requirements.txt
uvicorn server:app --reload
# open http://localhost:8000
```

## Balance tools
```bash
python smash_sim.py --games 200 --only Mario Kirby Fox   # simulate matchups
python smash_sim.py --log Kirby Samus                     # print one full game
python tools/tune_dmg.py 6 16                             # card-damage balance pass
python tools/export_decks.py                              # rebuild decks.md
```

## Deploying
`render.yaml` defines a Render web service (`uvicorn server:app`).
