import os, sys; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
"""Tune only the listed fighters' HP against the whole roster."""
import sys, json
import multiprocessing as mp
import smash_sim as S

def rates(names, games, seed):
    jobs = [(n, o, games, seed) for n in names for o in S.FIGHTERS if o != n]
    with mp.Pool() as p:
        rs = p.map(S.run_matchup, jobs)
    out = {n: [] for n in names}
    dpr = {n: [] for n in names}
    for r in rs:
        out[r["a"]].append(100 * r["a_wins"] / max(1, r["games"] - r["draws"]))
        dpr[r["a"]] += r["dpr"][r["a"]]
    return ({n: sum(v) / len(v) for n, v in out.items()},
            {n: sum(v) / len(v) for n, v in dpr.items()},
            {n: (min(v), max(v)) for n, v in out.items()})

def tune(names, iters=4, games=100, gain=0.3, tol=3):
    for it in range(iters):
        wr, dpr, rng = rates(names, games, 50 + it)
        print(f"iter {it}: " + ", ".join(
            f"{n} {S.FIGHTERS[n]['hp']}hp {wr[n]:.0f}% ({dpr[n]:.1f} dmg, {rng[n][0]:.0f}-{rng[n][1]:.0f})"
            for n in names), flush=True)
        if all(abs(50 - v) < tol for v in wr.values()):
            break
        for n in names:
            S.FIGHTERS[n]["hp"] += max(-6, min(6, round((50 - wr[n]) * gain)))
    return {n: S.FIGHTERS[n]["hp"] for n in names}

if __name__ == "__main__":
    names = sys.argv[2:]
    print(json.dumps(tune(names, iters=int(sys.argv[1]))))
