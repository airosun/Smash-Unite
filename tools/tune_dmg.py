import os, sys; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
"""Balance pass: HP is locked to weight; nudge card damage until win rates even out.
Writes the TUNING table into smash_sim.py between the TUNING markers."""
import sys, re, json, pprint
import multiprocessing as mp
import smash_sim as S
from tiers import TIERS, TIER_TARGET

TARGET = {n: TIER_TARGET[TIERS[n]] for n in S.FIGHTERS}

ATK = ("melee", "proj", "grab")

def overall(games, seed):
    names = list(S.FIGHTERS)
    jobs = [(a, b, games, seed) for i, a in enumerate(names) for b in names[i + 1:]]
    with mp.Pool() as p:
        rs = p.map(S.run_matchup, jobs)
    w, n = {k: 0.0 for k in names}, {k: 0 for k in names}
    rounds = []
    for r in rs:
        d = r["games"] - r["draws"]
        w[r["a"]] += r["a_wins"]; n[r["a"]] += d
        w[r["b"]] += d - r["a_wins"]; n[r["b"]] += d
        rounds += r["rounds"]
    return {k: 100 * w[k] / n[k] for k in names}, sum(rounds) / len(rounds)

def candidates(name, buff):
    cards = [c for c in S.FIGHTERS[name]["deck"]
             if c["kind"] in ATK and c["dmg"] >= 2 and not c.get("eff") in ("judge", "fruit", "command", "magic", "gunman", "oil_release", "timber")]
    tun = S.TUNING.get(name, {})
    ok = [c for c in cards if (tun.get(c["name"], 0) < 3 if buff else tun.get(c["name"], 0) > -3 and c["dmg"] > 2)]
    # most-played first: more copies, then mid-cost workhorses
    return sorted(ok, key=lambda c: (-c["qty"], abs(c["cost"] - 1.5), -c["dmg"]))

def save_tuning():
    s = open("smash_sim.py").read()
    body = "TUNING = " + pprint.pformat(S.TUNING, width=100, sort_dicts=True) + "\n"
    s = re.sub(r"# TUNING-BEGIN\n.*?# TUNING-END", "# TUNING-BEGIN\n" + body + "# TUNING-END", s, flags=re.S)
    open("smash_sim.py", "w").write(s)

PREV = {}

def step(wr, tol, per_point):
    changed = 0
    for name, v in wr.items():
        dev = v - TARGET[name]
        prev = PREV.get(name)
        PREV[name] = dev
        if abs(dev) < tol:
            continue
        k = max(1, min(3, round(abs(dev) / per_point)))
        if prev is not None and (prev > 0) != (dev > 0):
            k = 1          # flipped direction last time: take a small step
        buff = dev < 0
        for c in candidates(name, buff)[:k]:
            d = 1 if buff else -1
            c["dmg"] += d
            S.TUNING.setdefault(name, {})
            S.TUNING[name][c["name"]] = S.TUNING[name].get(c["name"], 0) + d
            if S.TUNING[name][c["name"]] == 0:
                del S.TUNING[name][c["name"]]
            changed += 1
    S.TUNING = {k: v for k, v in S.TUNING.items() if v}
    return changed

if __name__ == "__main__":
    iters, games = int(sys.argv[1]), int(sys.argv[2])
    for it in range(iters):
        wr, rounds = overall(games, 200 + it)
        off = sorted(((k, v - TARGET[k]) for k, v in wr.items()), key=lambda kv: kv[1])
        print(f"iter {it}: rounds {rounds:.1f}, most under {off[0][0]} {off[0][1]:+.1f}, most over {off[-1][0]} {off[-1][1]:+.1f}, "
              f"more than 4 off target: {sum(1 for _, d in off if abs(d) > 4)}", flush=True)
        if it == iters - 1:
            break
        n = step(wr, tol=2.5, per_point=5.0)
        save_tuning()
        print(f"  changed {n} cards", flush=True)
    json.dump(wr, open("tune_dmg_last.json", "w"))
