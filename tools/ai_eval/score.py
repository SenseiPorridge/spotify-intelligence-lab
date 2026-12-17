"""Score the Ask box on tools/ai_eval/questions.jsonl.

python tools/ai_eval/score.py                      # rule-based grammar only
python tools/ai_eval/score.py results/*.jsonl      # plus each model run from run_ollama.py

Builds the sample database (tools/generate_sample.py, seed 2026), then checks
the QuerySpec each method produces against the expected fields.
"""

from __future__ import annotations

import json
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from sil import ai_bridge, grammar  # noqa: E402
from sil.db import Database  # noqa: E402
from sil.engine import data_bounds  # noqa: E402
from sil.importer import import_paths  # noqa: E402

HERE = Path(__file__).resolve().parent


def load_questions():
    return [json.loads(l) for l in (HERE / "questions.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


def build():
    out = Path(tempfile.mkdtemp())
    subprocess.run([sys.executable, str(ROOT / "tools" / "generate_sample.py"), "--out", str(out)],
                   check=True, capture_output=True)
    db = Database(":memory:")
    import_paths(db, [out])
    return grammar.EntityIndex.build(db), data_bounds(db)


def check(spec, expect, bounds) -> list[str]:
    """Return the fields that are wrong (empty list = correct)."""
    if spec is None:
        return ["no answer"]
    bad = []
    for k, v in expect.items():
        if k == "period":
            if v is None:
                ok = spec.date_from is None and spec.date_to is None
            else:
                p = grammar._extract_period(grammar._Text(v), bounds[1], bounds[0])
                ok = p is not None and (spec.date_from, spec.date_to) == (p[0], p[1])
        elif k == "tracks":
            got = [t.split(" — ")[0].lower() for t in spec.tracks]
            ok = got == [t.lower() for t in v]
        elif k == "albums":
            got = [a.lower() for a in spec.albums]
            ok = len(got) == len(v) and all(g.startswith(x.lower()) for g, x in zip(got, v))
        else:
            got = getattr(spec, k)
            ok = got in v if isinstance(v, list) and k in ("time_grain", "split_by") else got == v
        if not ok:
            bad.append(k)
    return bad


def main(paths):
    qs = load_questions()
    idx, bounds = build()
    rows = {}
    rule_ok = []
    for q in qs:
        r = grammar.parse(q["q"], idx, bounds)
        bad = check(r.spec, q["e"], bounds)
        rule_ok.append(not bad)
    rows["rules (no AI)"] = (rule_ok, None)

    for path in paths:
        recs = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
        by_q = {r["q"]: r for r in recs}
        ok, hybrid, secs = [], [], []
        for i, q in enumerate(qs):
            rec = by_q.get(q["q"])
            if not rec:
                ok.append(None)
                hybrid.append(None)
                continue
            if rec.get("error"):
                ok.append(False)
                hybrid.append(rule_ok[i])
                continue
            try:
                form = json.loads(rec["output"])
                spec, unknown = ai_bridge.form_to_spec(form, idx, bounds)
            except Exception:  # noqa: BLE001  (bad JSON counts as a miss)
                spec, unknown = None, []
            good = not check(spec, q["e"], bounds)
            ok.append(good)
            # Hybrid: rules first; the AI only gets questions the rules could not fully read.
            r = grammar.parse(q["q"], idx, bounds)
            rules_clean = r.spec is not None and not r.unknown
            hybrid.append(rule_ok[i] if rules_clean else good)
            secs.append(rec["seconds"])
        rows[Path(path).stem] = (ok, hybrid, secs)

    n = len(qs)
    print(f"{'method':38} {'alone':>7} {'rules+AI':>9} {'median s':>9} {'p90 s':>7}")
    for name, val in rows.items():
        if val[1] is None:
            print(f"{name:38} {sum(val[0]):>3}/{n}")
            continue
        ok, hybrid, secs = val
        m = sum(v is not None for v in ok)
        ok, hybrid = [v for v in ok if v is not None], [v for v in hybrid if v is not None]
        med = statistics.median(secs) if secs else float('nan')
        p90 = sorted(secs)[int(len(secs) * 0.9) - 1] if secs else float('nan')
        print(f"{name:38} {sum(ok):>3}/{m} {sum(hybrid):>5}/{m} {med:>9.2f} {p90:>7.2f}")
    if "-v" in sys.argv:
        for i, q in enumerate(qs):
            marks = " ".join("·" if v[0][i] is None else "✓" if v[0][i] else "✗" for v in rows.values())
            print(marks, q["q"])


if __name__ == "__main__":
    main([a for a in sys.argv[1:] if not a.startswith("-")])
