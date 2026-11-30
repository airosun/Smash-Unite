import os, sys; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
"""Auto-tune each fighter's HP toward a 50% overall win rate."""
import sys, re
import smash_sim as S

def overall(games, seed):
    txt = S.run(games, seed)
    res = {}
    for ln in txt.splitlines():
        m = re.match(r"\s{2}(\S.*?)\s+(\d+\.\d)%\s+\d", ln)
        if m and m.group(1) in S.FIGHTERS:
            res[m.group(1)] = float(m.group(2))
    rounds = float(re.search(r"Average game length: ([\d.]+)", txt).group(1))
    return res, rounds, txt

def tune(iters=8, games=100, gain=0.3, tol=4, seed=1):
    for it in range(iters):
        res, rounds, txt = overall(games, seed + it)
        dev = max(abs(50 - v) for v in res.values())
        print(f"iter {it}: rounds {rounds}, max dev {dev:.1f}", flush=True)
        print("  " + ", ".join(f"{n} {S.FIGHTERS[n]['hp']}hp {res[n]:.0f}%" for n in res), flush=True)
        if dev < tol:
            break
        for n, v in res.items():
            step = max(-8, min(8, round((50 - v) * gain)))
            S.FIGHTERS[n]["hp"] += step
            # keep Echo fighters' deck changes, only HP moves
    return {n: S.FIGHTERS[n]["hp"] for n in S.FIGHTERS}

if __name__ == "__main__":
    print(tune(iters=int(sys.argv[1]) if len(sys.argv) > 1 else 8))
