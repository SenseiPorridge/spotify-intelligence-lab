# Free on-device AI for the Ask box: test results (17 Dec 2026)

**Recommendation:** keep the rules as the main Ask box, and add Qwen 3.5 4B through Ollama as an optional,
off-by-default backup that only sees questions the rules can't fully read. It costs nothing (it runs on each
user's own machine), answered 48 of 50 test questions correctly on its own, and the rules + AI together got
49 of 50, against 37 of 50 for the rules alone.

## What was tested

- 50 realistic questions (`questions.jsonl`) using artists from the playlist sample (Muse, The 1975,
  Cavetown, Keane, Kid Cudi, Lemaitre...). 13 of them are worded in ways the rules can't read yet
  ("my most-played tune back in 2023", "which band have I been obsessed with this year",
  "how many times have I played Knights of Cydonia").
- The model only fills in a small form (measure, grouping, ranking, names, period phrase, filters). Code then
  checks every name against the real listening history and turns the period phrase into dates with the
  grammar's own date rules. The model never sees the data and never produces a number.
- Ollama 0.40 on Owen's PC (i5-12600KF, RTX 4070, 32 GB). GPU runs use the RTX 4070. "cpu-t4" runs force the
  model onto the CPU with 4 threads, to imitate an ordinary laptop with no usable graphics card.
- "rules+AI" is how the prototype works: the rules answer first, and the AI is only asked when the rules leave
  words they didn't understand.

## Results

| Model (Ollama tag) | Download | Correct alone | Rules + AI | Time per question, GPU | CPU only, 4 threads |
|---|---|---|---|---|---|
| Rules only (no AI) | none | 37/50 | | instant | instant |
| qwen3.5:0.8b | 1.3 GB | 30/50 | 40/50 | 0.4 s | 4.3 s |
| qwen3.5:2b | 2.7 GB | 36/50 | 45/50 | 0.8 s | 9.8 s |
| **qwen3.5:4b** | **3.3 GB** | **48/50** | **49/50** | **1.0 s** | **15 s** (12-question sample) |
| qwen3.5:9b | 6.6 GB | 48/50 | 49/50 | 1.6 s | not run |
| gemma4:12b | 8.0 GB | 50/50 | 49/50 | 1.3 s | not run (too big for most laptops) |

Download sizes are what Ollama stored and include the image part of these models; the text part is smaller.

## What we learned

- 4B is the sweet spot: as accurate as the 9B at half the size. 0.8B and 2B make too many mistakes, and the
  0.8B invented song names (all caught and rejected by the name check, which is why that check matters).
- Asking the model to write every field, including the defaults, is much more accurate than letting it write
  only the fields it needs (4B: 48/50 vs 32/50), even though the short form is 3 times faster.
- Speed: about 1 second with any graphics card; about 15 seconds on a 4-core CPU with no graphics card. Because
  the rules answer most questions instantly, only the unusual ones wait.
- Rules + AI misses one question the big model alone gets ("Queen, Fleetwood Mac and Coldplay compared over
  time"): the rules read it fully but wrongly, so it never reaches the AI. That's a rules fix.
- Caveat: the 50 questions and the prompt were written together, so real accuracy will be a little lower.
  Owen's own questions should be added to `questions.jsonl` as he uses the app.

## Options considered

- **Ollama (chosen for now):** free, Windows/Mac/Linux, uses any GPU, JSON-schema output so the form is always
  valid. Fits today's app, which already runs locally. Users who don't install it lose nothing.
- **In the browser (WebLLM or Transformers.js with WebGPU):** no install at all, so better if the app goes
  public as a website. Chrome and Edge only for now; Safari and Firefox WebGPU support is still patchy. The
  same form and prompt would work, so this can be added later without changing the design.
- **Chrome's built-in Gemini Nano (Prompt API):** free and supports JSON-schema output, but Chrome only, needs
  22 GB free disk and a 4 GB+ GPU or 16 GB RAM. Worth revisiting as an extra option.
- **Paid cloud AI:** ruled out (Owen's rule: no cost).

## How to run it again

See `README.md` in this folder. Raw outputs for the table are in `results-2026-12-17/`.
