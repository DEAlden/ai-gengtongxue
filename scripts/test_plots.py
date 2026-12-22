"""Synthetic positive and negative checks for the optional transformed-coordinate search."""

from collections import Counter
from types import SimpleNamespace
import numpy as np
from curves import add_curve
import plots


class Example:
    def __init__(self):
        self.clouds = []
        self.curves = []
        self.deep_hits = []
        self.counts = Counter()
        self.args = SimpleNamespace(deep_plots=True, plot_seeds=[1, 7, 42, 123])
        self.flags = []

    def flag(self, k, *vals, **kw):
        self.flags.append((k, vals[4]["seed"]))

    def warn(self, msg):
        raise AssertionError(msg)

    def is_ref(self, _):
        return False


def run(seed):
    a = Example()
    x = np.arange(70)
    g = np.random.default_rng(seed)
    y = g.normal(size=len(x))
    add_curve(a, "sample", "noisy", x, y + 0.04 * x, "curve")
    a.clouds.append(
        ("page", None, [(v, u, j) for j, (v, u) in enumerate(zip(y, np.cos(x)))])
    )
    v = np.arange(20)
    thin = np.random.RandomState(seed).normal(size=(5, 20))
    for i, row in enumerate(thin - thin.mean(axis=0)):
        add_curve(a, "sample", "series" + str(i), v, row + v, "group", "red", 1)
    add_curve(a, "sample", "center", v, v, "group", "red", 2)
    plots.run(a)
    return a.flags


if __name__ == "__main__":
    flags = run(42)
    assert {k for k, s in flags if s == 42} == {
        "plot_scatter",
        "plot_increments",
        "plot_replicate",
    }, flags
    for s in [40123, 224739, 233851, 653103, 777709]:
        assert not run(s), s
    print("三类合成匹配均找到了指定种子，五组未列出的种子对照没有触发。")
