"""Held-out schedule, fixed before any dev results were seen: the 20 seed songs NOT in schedule.json, new RNG seed.
usage: python make_final_schedule.py > schedule_final.json"""
import json, random
rng = random.Random(4242)
N = 20
templates = [t["id"] for t in json.load(open("templates.json"))["templates"]]
dev_seeds = {r["seed"] for r in json.load(open("schedule.json"))["runs"]}
seeds = [l.strip() for l in open("../data/seeds.txt") if l.strip() and not l.startswith("#") and l.strip() not in dev_seeds]
assert len(seeds) == N, len(seeds)
tpl = (templates * 3)[:N]; rng.shuffle(tpl)
firsts = ["native", "steer"] * (N // 2); rng.shuffle(firsts)
rng.shuffle(seeds)
runs = [{"order": i + 1, "seed": seeds[i], "template": tpl[i],
         "side_order": [firsts[i], "steer" if firsts[i] == "native" else "native"]} for i in range(N)]
print(json.dumps({"rng_seed": 4242, "goal_at_track": 3, "tracks_scored": 15, "runs": runs}, ensure_ascii=False, indent=1))
