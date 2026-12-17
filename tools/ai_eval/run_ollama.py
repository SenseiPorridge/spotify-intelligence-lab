"""Run the Ask-box form-filling prompts against a local Ollama model (standard library only).

python run_ollama.py MODEL [--cpu] [--threads N] [--out results]

--cpu        keep the whole model on the CPU (num_gpu 0), to imitate a laptop with no usable GPU
--threads N  limit CPU threads (e.g. 4 for an ordinary laptop)
Writes results/<model>[-cpu].jsonl with the raw JSON output and timings for each question.
"""
import argparse, json, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("model")
ap.add_argument("--cpu", action="store_true")
ap.add_argument("--threads", type=int)
ap.add_argument("--out", default=str(HERE / "results"))
ap.add_argument("--limit", type=int, help="only the first N questions (quick speed checks)")
ap.add_argument("--tag", default="", help="added to the results file name")
ap.add_argument("--host", default="http://127.0.0.1:11434")
a = ap.parse_args()

data = json.loads((HERE / "prompts.json").read_text(encoding="utf-8"))
if a.limit:
    data["items"] = data["items"][:a.limit]
opts = {"temperature": 0, "num_ctx": 4096}
if a.cpu:
    opts["num_gpu"] = 0
if a.threads:
    opts["num_thread"] = a.threads


def call(messages):
    body = {"model": a.model, "messages": messages, "stream": False, "format": data["schema"],
            "think": False, "options": opts, "keep_alive": "10m"}
    req = urllib.request.Request(a.host + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())


# Warm-up: load the model once so load time isn't counted against the first question.
t0 = time.time()
call(data["items"][0]["messages"])
load_s = time.time() - t0

name = a.model.replace(":", "_").replace("/", "_") + ("-cpu" if a.cpu else "") + (f"-t{a.threads}" if a.threads else "") + (f"-{a.tag}" if a.tag else "")
out = Path(a.out); out.mkdir(exist_ok=True)
with open(out / f"{name}.jsonl", "w", encoding="utf-8") as f:
    for i, it in enumerate(data["items"]):
        t = time.time()
        try:
            r = call(it["messages"])
            rec = {"q": it["q"], "output": r["message"]["content"], "seconds": round(time.time() - t, 3),
                   "prompt_tokens": r.get("prompt_eval_count"), "output_tokens": r.get("eval_count"),
                   "gen_tok_s": round(r["eval_count"] / (r["eval_duration"] / 1e9), 1) if r.get("eval_duration") else None}
        except Exception as e:  # noqa: BLE001
            rec = {"q": it["q"], "error": str(e), "seconds": round(time.time() - t, 3)}
        f.write(json.dumps(rec) + "\n"); f.flush()
        print(f"{i+1:>2} {rec['seconds']:6.2f}s  {it['q'][:60]}", flush=True)
print(f"first load + answer: {load_s:.1f}s -> {out / (name + '.jsonl')}")
