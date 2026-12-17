# Ask box AI evaluation

- `questions.jsonl`: 50 realistic questions with the fields the answer must have.
- `make_prompts.py`: writes `prompts.json` (the exact messages and form schema from `backend/sil/ai_bridge.py`).
- `run_ollama.py MODEL [--cpu] [--threads 4]`: standard library only; runs every prompt against a local Ollama
  model and saves raw outputs and timings to `results/`.
- `score.py [results/*.jsonl] [-v]`: rebuilds the sample data and scores the rules alone, each model alone,
  and "rules + AI" (the AI only gets questions the rules couldn't fully read, as in the app).
