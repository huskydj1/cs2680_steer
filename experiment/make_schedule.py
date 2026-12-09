"""Randomize the run schedule once, before any runs. usage: python make_schedule.py > schedule.json"""
import json, random
rng = random.Random(2680)
N = 20
templates = [t["id"] for t in json.load(open("templates.json"))["templates"]]
seeds = [l.strip() for l in open("../data/seeds.txt") if l.strip() and not l.startswith("#")]
tpl = (templates * 3)[:N]; rng.shuffle(tpl)            # each template 2-3 times
firsts = ["native", "steer"] * (N // 2); rng.shuffle(firsts)  # each side first in exactly half
chosen_seeds = rng.sample(seeds, N)                      # 20 different seed songs
runs = []
for i in range(N):
    first = firsts[i]
    runs.append({"order": i + 1, "seed": chosen_seeds[i], "template": tpl[i],
                 "side_order": [first, "steer" if first == "native" else "native"]})
print(json.dumps({"rng_seed": 2680, "goal_at_track": 3, "tracks_scored": 15, "runs": runs},
                 ensure_ascii=False, indent=1))
