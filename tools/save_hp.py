import os, sys; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
"""Write HP values into smash_sim.py (base fighters and Echo fighters)."""
import re, json, sys
def save(hp, path="smash_sim.py"):
    s = open(path).read()
    for name, v in hp.items():
        s, n = re.subn(r'("%s": dict\(\n\s+hp=)\d+' % re.escape(name), lambda m: m.group(1) + str(v), s)
        if n:
            continue
        s, n = re.subn(r'(FIGHTERS\["%s"\] = dict\(\n\s+hp=)\d+' % re.escape(name), lambda m: m.group(1) + str(v), s)
        if n:
            continue
        m = re.search(r'echo\("[^"]+", "%s".*?\)\n' % re.escape(name), s, re.S)
        assert m, name
        block = m.group(0)
        if re.search(r"\bhp=\d+", block):
            new = re.sub(r"\bhp=\d+", f"hp={v}", block)
        else:
            new = block[:-2] + f",\n     hp={v})\n"
        s = s.replace(block, new)
    open(path, "w").write(s)
if __name__ == "__main__":
    save(json.loads(sys.argv[1]))
