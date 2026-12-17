"""Write tools/ai_eval/prompts.json: the exact messages and form schema sent to each model."""
import datetime as dt, json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))
from sil import ai_bridge  # noqa: E402

qs = [json.loads(l)["q"] for l in (HERE / "questions.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
today = dt.date(2026, 11, 30)  # last day of the sample data
out = {"schema": ai_bridge.FORM_SCHEMA, "items": [{"q": q, "messages": ai_bridge.messages(q, today)} for q in qs]}
(HERE / "prompts.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
print(len(qs), "prompts")
