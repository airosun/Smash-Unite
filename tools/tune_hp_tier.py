import os, sys; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
"""Fine-tune: nudge HP within +/-6 of the weight-based value toward tier targets."""
import sys, json, re
import multiprocessing as mp
import smash_sim as S
import weights as W
from tiers import TIERS, TIER_TARGET
from save_hp import save
from tune_dmg import overall

TARGET = {n: TIER_TARGET[TIERS[n]] for n in S.FIGHTERS}
BASE = json.load(open("tools/weight_hp.json"))
BASE.setdefault("Meta Knight", 104)
LIMIT = 6

if __name__ == "__main__":
    iters, games = int(sys.argv[1]), int(sys.argv[2])
    for it in range(iters):
        wr, rounds = overall(games, 500 + it)
        off = {n: wr[n] - TARGET[n] for n in wr}
        bad = sum(1 for d in off.values() if abs(d) > 4)
        worst = sorted(off.items(), key=lambda kv: kv[1])
        print(f"iter {it}: rounds {rounds:.1f}, most under {worst[0][0]} {worst[0][1]:+.1f}, "
              f"most over {worst[-1][0]} {worst[-1][1]:+.1f}, more than 4 off: {bad}", flush=True)
        json.dump(wr, open("tune_hp_last.json", "w"))
        if it == iters - 1:
            break
        hp = {}
        for n, d in off.items():
            if abs(d) < 2:
                continue
            cur = S.FIGHTERS[n]["hp"]
            new = cur + max(-3, min(3, round(-d * 0.25)))
            new = max(BASE[n] - LIMIT, min(BASE[n] + LIMIT, new))
            if new != cur:
                hp[n] = new
                S.FIGHTERS[n]["hp"] = new
        save(hp)
        print(f"  adjusted HP for {len(hp)} fighters", flush=True)
