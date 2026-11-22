"""Build viz/life_of_a_shift.html from the template and results/ CSVs.

Usage: python3 -m viz.build_page
"""
import json

import pandas as pd

from common import RESULTS, ROOT

w = pd.read_csv(RESULTS / "change_window.csv")
f = pd.read_csv(RESULTS / "fatigue_curve.csv")

data = {
    "window": {
        f"{'fly' if fly else 'stop'}_{'line' if line else 'partial'}": {
            "n": int(g.changes.iloc[0]), "rel": g.rel.tolist(), "xgf": g.xgf60.tolist(), "xga": g.xga60.tolist(),
        }
        for (fly, line), g in w.groupby(["on_the_fly", "line"])
    },
    "fatigue": {"sec": f.sec.tolist(), "pct": f.share.tolist(), "n": f.n.tolist()},
}
page = (ROOT / "viz" / "life_of_a_shift.template.html").read_text().replace("/*DATA*/", json.dumps(data))
(ROOT / "viz" / "life_of_a_shift.html").write_text(page)
