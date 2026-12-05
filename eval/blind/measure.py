#!/usr/bin/env python3
"""Measure decision detection on a blind, labelled prompt set (written without seeing lore's code).

  python3 eval/blind/measure.py [--show]
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "solution"))
from lore import cues  # noqa: E402

items = json.load(open(os.path.join(HERE, "prompts.json")))
half = next((a for a in sys.argv if a in ("--tune", "--holdout")), None)
if half == "--tune":
    items = items[0::2]
elif half == "--holdout":
    items = items[1::2]
tp = fn = fp = tn = strong_fp = 0
miss, false = [], []
for it in items:
    r = cues.detect(it["text"])
    fired = r["strength"] is not None
    if it["label"] == "remember":
        tp += fired
        fn += not fired
        if not fired:
            miss.append(it)
    else:
        fp += fired
        tn += not fired
        strong_fp += r["strength"] == "strong"
        if fired:
            false.append((it, r["strength"], r["phrases"]))
n_rem, n_ign = tp + fn, fp + tn
print("recall %d/%d (%.0f%%) · false alarms %d/%d (%.0f%%), of which strong (Stop reminder) %d" % (
    tp, n_rem, 100.0 * tp / n_rem, fp, n_ign, 100.0 * fp / n_ign, strong_fp))
if "--show" in sys.argv:
    print("\nMISSED:")
    for it in miss:
        print("  [%s] %s" % (it["kind"], it["text"]))
    print("\nFALSE ALARMS:")
    for it, s, ph in false:
        print("  [%s/%s] %s   <- %s" % (it["kind"], s, it["text"], ph))
