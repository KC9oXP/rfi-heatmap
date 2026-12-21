"""Run: python3 -m tests.test_dsp   (from the rfi-heatmap folder)

Feeds synthetic cases through the detector and prints the metrics.
Asserts the arcing cases score high and the decoys score low.
"""
import numpy as np

from rfi_heatmap.dsp import ArcAnalyzer
from rfi_heatmap.sim import SignalGen

FS = 2.048e6


def run(name, setup, secs=4.0, seed=1):
    g = SignalGen(fs=FS, seed=seed)
    setup(g)
    a = ArcAnalyzer(FS)
    res = []
    blk = 65536
    for _ in range(int(secs * FS / blk)):
        res += a.push(g.block(blk))
    tail = res[-4:]  # after sync window filled
    m = {k: float(np.mean([r.as_dict()[k] for r in tail])) for k in ("level", "imp", "rate", "sync", "score")}
    print(f"{name:34s} level {m['level']:7.1f}  imp {m['imp']:5.1f} dB  rate {m['rate']:6.0f}/s"
          f"  sync {m['sync']:5.1f} dB  score {m['score']:5.1f}")
    return m


def main():
    cases = {
        "noise only": lambda g: None,
        "strong arcing": lambda g: setattr(g, "arc_amp", 0.5),
        "weak arcing (near floor)": lambda g: setattr(g, "arc_amp", 0.06),
        "very weak arcing": lambda g: setattr(g, "arc_amp", 0.025),
        "ignition-like random pulses": lambda g: (setattr(g, "ign_amp", 0.5), setattr(g, "ign_rate", 120)),
        "120 Hz smooth buzz (supply)": lambda g: setattr(g, "buzz_amp", 0.03),
        "arcing + ignition": lambda g: (setattr(g, "arc_amp", 0.3), setattr(g, "ign_amp", 0.5)),
        "big carriers + noise": lambda g: setattr(g, "carriers", [(0.2, 0.5), (-0.1, 0.3), (0.33, 0.2)]),
    }
    out = {k: run(k, f) for k, f in cases.items()}
    assert out["noise only"]["score"] < 10, out["noise only"]
    assert out["strong arcing"]["score"] > 60
    assert out["weak arcing (near floor)"]["score"] > 30
    assert out["ignition-like random pulses"]["score"] < 15
    assert out["big carriers + noise"]["score"] < 10
    assert out["arcing + ignition"]["score"] > 40
    assert out["120 Hz smooth buzz (supply)"]["score"] < 30
    print("OK")


if __name__ == "__main__":
    main()
