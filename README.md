<div align="center">

<img src="assets/antihuman-banner.svg" alt="AntiHuman: local-first AI text cleaner, fact-locked rewriter, and style studio banner" title="AntiHuman Studio" width="1200" height="320"/>

<br/>

[![License: MIT](https://img.shields.io/badge/License-MIT-18181b.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-18181b.svg)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/Tests-105%20Passed-15803d.svg)](tests/)
[![Zero Required Deps](https://img.shields.io/badge/Core%20Deps-0%20Required-18181b.svg)](pyproject.toml)
[![Fork of AntiWatermark](https://img.shields.io/badge/Fork%20of-AntiWatermark-4b5563.svg)](https://github.com/policeakshithreddy/antiwatermark)
[![Local-First](https://img.shields.io/badge/Storage-Local%20Disk%20(data%2F)-18181b.svg)](#-privacy--local-storage)

<p>
  <a href="#-quick-start">Quick Start</a> •
  <a href="#demo-video">Demo Video</a> •
  <a href="#-screenshots">Screenshots</a> •
  <a href="#-features">Features</a> •
  <a href="#-the-honest-truth-about-ai-detectors">Truth About AI Detectors</a> •
  <a href="#-bottlenecks--limitations">Bottlenecks</a> •
  <a href="#-best-use-cases">Best Use Cases</a> •
  <a href="#-attribution--origin">Attribution</a>
</p>

</div>

---

## Why I Built This

Most online "AI humanizers" put strict daily word caps behind a paywall, send your drafts to third-party servers, and silently mangle code, URLs, or technical facts just to nudge a detector meter.

I built **AntiHuman** as an actively expanded fork of **[AntiWatermark](https://github.com/policeakshithreddy/antiwatermark)** (originally created by Police Akshith Reddy under the MIT License) to solve my own daily cap problem with a clean, local-first studio where your keys, presets, history, and style rules live on your own disk.

> Built by **[Devesh Tatkare](https://deveshtatkare.com/)**. If you're tired of hitting daily word caps on other AI humanizers, clone it and run it locally.

> **Contributions:** This fork is **not accepting external PRs or feature contributions** out of respect for the upstream project. Please send bug reports, ideas, and contributions directly to **[policeakshithreddy/antiwatermark](https://github.com/policeakshithreddy/antiwatermark)**. See [CONTRIBUTING.md](CONTRIBUTING.md).

---

## How It Works

<p align="center">
  <img src="assets/antihuman-processing-pipeline.svg" alt="AntiHuman 5-step text processing pipeline: upload, Immunity Shield, Fast Clean or LLM rewrite, Fact-Lock Gate, and side-by-side Diff with Style DNA" title="AntiHuman Processing Pipeline" width="1120" height="220"/>
</p>

AntiHuman runs a **multi-engine, fact-locked workflow**:

1. **Paste or upload** plain text, `.txt`, `.md`, `.html`, `.csv`, or `.docx` (images inside `.docx` are automatically skipped; only text is extracted).
2. **Immunity Shield** locks code blocks, inline code, LaTeX, URLs, and emails with collision-safe tokens (`⟦AW-...⟧`) and strips invisible Unicode steganography.
3. **Choose an engine**: instant zero-dependency **Fast Clean**, **Google Gemini**, **OpenRouter** (`:free` and paid models), or **Local Ollama**.
4. **Fact-Lock Gate & optional `2-Pass`** verify numbers, URLs, HTML attributes, and technical terms, reject bloated or truncated Pass 2 outputs, and strip stray markdown backticks.
5. **Review in Diff & learn locally** with synchronized side-by-side scrolling and optional per-preset **Style DNA** stored only under `data/`.

---

## Demo Video

<p align="center">
  <a href="assets/antihuman-promo-reel-v4.mp4">
    <img src="assets/antihuman-promo-reel-cover.png" alt="Watch the 31-second AntiHuman overview video (1080x1920 MP4)" title="Watch AntiHuman 31s Overview" width="900"/>
  </a>
</p>

<p align="center">
  <sub>Click the preview above to open <a href="assets/antihuman-promo-reel-v4.mp4"><code>assets/antihuman-promo-reel-v4.mp4</code></a> (31s · 1080×1920 · 2.4 MB).</sub>
</p>

---

## Screenshots

### Main Studio (Fast Clean, Mode Switcher & Fact-Lock Metrics)
<p align="center">
  <img src="assets/antihuman-local-ai-text-cleaner-studio.png" alt="AntiHuman local web studio showing Fast Clean mode stripping hidden Unicode characters and AI clichés with 6/6 Facts Kept" title="AntiHuman Local Studio UI" width="1024" height="720"/>
</p>

### Local Analytics, 16-Week Heatmap & Activity Log
<p align="center">
  <img src="assets/antihuman-local-usage-heatmap-analytics.png" alt="AntiHuman local analytics dashboard with disk-persisted token counters, 16-week usage heatmap, repeated AI phrase breakdown, and paginated activity log" title="AntiHuman Local Analytics and Heatmap" width="1024" height="852"/>
</p>

*(Screenshots captured against a clean empty `data/` directory using the built-in sample text, with no personal presets, keys, or history.)*

---

## Features

| Feature | What It Does |
| :--- | :--- |
| **Fast Clean (0 deps, offline)** | Deterministic cleanup that strips zero-width marks, Unicode Tag block (`U+E0000` to `U+E007F`), bidi isolates, stray variation selectors (preserving emojis), smart quotes/exotic spaces, chatbot filler, and common AI clichés. |
| **Google Gemini API** | Native `generateContent` support for both `AIza...` and `AQ.` auth keys (with automatic Vertex AI Express fallback), live model dropdown, and 1-token availability `Check` ping (not counted in analytics). |
| **OpenRouter API** | Supports live `:free` and paid models with proper `role: "system"` / `role: "user"` separation, reasoning-token handling, routed-model logging, and 1-token health check. |
| **Local Ollama** | 100% offline neural rewriting via local loopback (`http://127.0.0.1:11434`) with token tracking and unlimited local runs. |
| **Up to 4 Variations** | Native presets generate up to 4 distinct variations per rewrite (`<<<AW_VAR_N>>>` parser with malformed-marker and plain-paragraph fallbacks). |
| **Quality-Gated `2-Pass`** | Optional cross-model polish (`Gemini ↔ OpenRouter`) with per-variation fact-lock checks, `too_short` / `too_long` bloat gates, automatic Pass 1 fallback, and stray-backtick stripping. |
| **Offline Style DNA Learning** | Per-preset local style profiles (`data/learning/<preset>.json`). Only learns when you explicitly toggle `Learned` on; `Distill Style` compresses chosen vs unchosen picks into a compact ~70-token DNA card with rollback history. |
| **Length Modes** | `Concise`, `Normal`, and `Long` output targeting for LLM modes. |
| **Editable & Custom Presets** | Built-in presets (`General`, `Practitioner Voice`, `Business & Executive`, `Academic & Research`, `Casual`) plus `+ New Preset` saved locally in `data/presets.json`. |
| **Persistent Chunked Jobs** | Long drafts run in background chunks saved to `data/active_job.json`, with stop/cancel controls and a resume popup if you refresh mid-run. |
| **Side-by-Side Sync Diff** | Synchronized proportional scrolling between Input, Output, and highlighted Diff view. |
| **Disk-Persisted Analytics** | Local `data/analytics.json` (per-day Gemini, OpenRouter, and Ollama tokens), 16-week hover heatmap, streak counter, top repeated AI phrases, and paginated/filterable Activity Log. |
| **Cross-Platform Launchers & PWA** | One-click `start.sh` / `stop.sh` (Linux/macOS/WSL), `start.bat` / `stop.bat` (Windows), `install-shortcut.sh` (Linux desktop icon), `manifest.json` PWA support, favicon, and full icon suite. |
| **Legacy Tooling Kept Intact** | Includes the upstream Manifest V3 Chrome extension (`extension/`), CLI (`antiwatermark`), clipboard daemon, and Python SDK (`from antiwatermark import clean_text, validate_output`). |

---

## The Honest Truth About AI Detectors

If you are expecting a magic button that guarantees **"0% AI"** on every detector, read this first.

1. **Public AI detectors are probabilistic, not proof.** Tools like ZeroGPT and GPTZero measure statistical predictability (perplexity) and sentence-length variance (burstiness) over a sliding window of tokens. They do **not** read a hidden "AI stamp".
2. **Short text swings wildly (`0%` ↔ `100%`).** On 40 to 80 word snippets (~300 to 500 chars), there are too few sentences to measure rhythm reliably. Changing two words or splitting one sentence can flip the score from `100% AI` to `0% AI`, even on human-written technical notes.
3. **General LLMs vs commercial humanizers (like WriteHuman).** Commercial humanizers use models fine-tuned specifically against detectors. They sometimes beat detectors on short snippets, but often sacrifice clarity or quietly corrupt facts (for example, flipping `data-nosnippet` vs `nosnippet`). General API models (Gemini, OpenRouter free models, Llama) are RLHF-tuned to be smooth and predictable, so even `2-Pass` rewriting between two general LLMs will still get flagged on some detectors.
4. **Regex cannot remove statistical watermarks like SynthID-Text.** Invisible Unicode characters (`\u200B`, `\uFEFF`, Unicode Tag characters, etc.) *can* be stripped deterministically by Fast Clean. **SynthID-Text** is baked into normal token selection itself, so rewriting with Gemini replaces an old watermark with a new Gemini watermark.
5. **What actually matters:** Clear, accurate, fact-checked writing with uneven natural sentence lengths and concrete details you actually edited. Use AntiHuman's **readability, Diff, and `Facts Kept` counter** as the source of truth rather than a noisy detector gauge.

---

## Bottlenecks & Limitations

- **Free-tier API limits & flakiness:** OpenRouter `:free` models frequently hit HTTP `429` rate limits, drop variation markers, or exhaust tokens on reasoning models. Gemini free-tier models occasionally return HTTP `503` during high demand. Use the built-in **`Check`** button (1-token ping) before long runs.
- **Weak laptops + local Ollama:** Local 7B to 8B+ models run slowly on CPU-only laptops. Prefer Fast Clean or a fast free cloud model if your machine struggles.
- **Long-draft token & latency cost:** Splitting long docs into chunks works reliably, but `4 variations × 2-Pass` multiplies token usage and wait time. Turn `2-Pass` off for bulk drafts and reserve it for short final sections.
- **Fact-Lock is heuristic, not a formal verifier:** The `Facts Kept` guard checks numbers, percentages, URLs, HTML tags/attributes, code spans, and key tokens. It cannot verify subtle logic reversals, so always skim the **Diff** before publishing.
- **No built-in PDF/OCR ingestion:** Text extraction covers `.txt`, `.md`, `.html`, `.csv`, and `.docx` (skipping embedded images). Convert PDFs to text first if needed.
- **Heuristic score ≠ ZeroGPT:** The in-app `Heuristic Score` measures burstiness, cliché markers, and list symmetry locally. It is **not** a clone of ZeroGPT or Turnitin.
- **Windows launchers untested live:** `start.bat` and `stop.bat` were written for Windows 10/11, so verify your Python path if it differs on your machine.

---

## Best Use Cases

- **Stripping hidden Unicode & AI clichés fast** before pasting drafts into CMSes, emails, docs, or academic editors (use **Fast Clean**: instant, zero tokens).
- **Rewriting rough drafts into a consistent voice** without losing URLs, HTML attributes, code blocks, numbers, or LaTeX.
- **Generating 4 phrasing options side-by-side** and picking the clearest sentence structure instead of fighting a single chat prompt.
- **Avoiding paid daily word caps** on commercial humanizers by pairing your own free Gemini/OpenRouter keys or local Ollama.
- **Building your own private style profile** locally over time via `Style DNA` instead of re-pasting massive few-shot prompts every session.
- **Cleaning `.docx` drafts without touching images** and reviewing every single change in a synchronized **Diff**.

---

## Quick Start

### One-Click Launch (Recommended)

**Linux / macOS / WSL:**
```bash
git clone https://github.com/devesh-69/antihuman.git
cd antihuman
./start.sh
```
`start.sh` creates `.venv/`, installs the package cleanly, creates `data/` with locked permissions (`700`), starts `http://localhost:8000`, and opens your browser. Stop it with:
```bash
./stop.sh
```

**Optional Linux desktop/dock shortcut (with icon):**
```bash
./install-shortcut.sh
```

**Windows 10/11:**
- Double-click **`start.bat`** to set up and open `http://localhost:8000`
- Double-click **`stop.bat`** to stop the server
- *(Tip: right-click a shortcut to `start.bat` → Properties → Change Icon… → select `web/favicon.ico`.)*

### Other Workflows (CLI, Extension, SDK)

```bash
# CLI cleaning & diagnostics
.venv/bin/antiwatermark "Certainly! Let's delve into this rich tapestry of data."
.venv/bin/antiwatermark draft.md --inplace
.venv/bin/antiwatermark draft.md --json

# Run local test suite
ANTIWATERMARK_DISABLE_ANALYTICS=1 .venv/bin/pytest -q
```

- **Chrome Extension:** Open `chrome://extensions` → enable **Developer mode** → **Load unpacked** → select [`extension/`](extension/).
- **Python SDK:**
  ```python
  from antiwatermark import clean_text
  cleaned, diagnostics = clean_text("Your draft here...", humanize=True)
  ```
- **Environment Overrides:**
  - `ANTIWATERMARK_PORT` (default `8000`)
  - `ANTIWATERMARK_DATA_DIR` (default `./data`)
  - `ANTIWATERMARK_DISABLE_ANALYTICS=1` (disables writing to `data/analytics.json`, used by tests)

---

## Privacy & Local Storage

Everything personal stays inside `data/` (git-ignored):

- `data/config.json` (`0600`): your optional Gemini / OpenRouter API keys and selected models
- `data/presets.json`: your custom style presets
- `data/history.json`: saved rewrite outputs
- `data/analytics.json`: local usage counts, token totals, and heatmap data
- `data/learning/`: per-preset Style DNA profiles
- `data/active_job.json`: in-progress background chunk state

Only text you explicitly submit in **Gemini** or **OpenRouter** mode is sent to that provider's API. **Fast Clean** and **Local Ollama** never leave your machine.

---

## Attribution & Origin

AntiHuman is a fork of **[AntiWatermark](https://github.com/policeakshithreddy/antiwatermark)** by **Police Akshith Reddy**, released under the [MIT License](LICENSE).

- The original `LICENSE` and copyright notice are preserved verbatim.
- The underlying Python package name (`antiwatermark/`) and `LocalOnlyPolicy` in `antiwatermark/backend.py` remain intact for compatibility and existing SDK/CLI users.
- Major additions in this fork: AntiHuman Obsidian Mono UI & icon suite, Gemini + OpenRouter live model integrations, `2-Pass` fact-locked cross-model pipeline, 4-variation parsing, Offline Style DNA distillation, persistent chunked jobs with resume-on-refresh, `.docx` text-only extraction, local disk analytics/heatmap, cross-platform launchers, and expanded Fast Clean normalization rules.

---

## License

MIT License (see [LICENSE](LICENSE)).  
Original work © 2026 Police Akshith Reddy. Fork modifications & Studio UI maintained by [Devesh Tatkare](https://deveshtatkare.com/).
