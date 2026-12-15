# Voice questions with Cohere Transcribe (experimental, macOS only)

The web UI of the SQL agent can take a question by voice. The speech is transcribed on the
Mac by a local Cohere Transcribe model, running on the GPU through MLX. This page records
what the feature supports, the versions in use and what has been tested.

> **Experimental.** Voice questions work **only on macOS with Apple Silicon** (M1 or later),
> are **off by default** and may change in any release. They belong to the agent and the web
> UI: the `text2sql_core` library does not use them. How to turn them on:
> [agent/README.md](../agent/README.md#voice-questions-experimental-macos-only).

## How it works

```
browser (ui/)                       Next.js server           agent server (agent/)
microphone ─► MediaRecorder ─► WAV ─► /api/transcribe ─────► POST /transcribe
             (WebM or MP4)    mono    (adds the bearer key)    check: mono 16-bit WAV, 16 kHz,
                              16 kHz                                  at most max_seconds
                                                               Cohere Transcribe (mlx-audio, GPU)
question box ◄────────────────── text ◄──────────────────────── {"text", "seconds", "elapsed_s"}
```

- The browser converts the recording to the format the model reads, so the server needs no
  audio converter (no ffmpeg).
- The model is loaded once, in the background when the agent server starts, and serves one
  transcription at a time.
- The transcript mode is `clean`: fillers and repetitions are left out.
- The text goes into the question box, to check and edit: nothing is sent to the agent LLM
  until the user sends it.
- No audio leaves the Mac, and none is kept: the temporary file of each recording is deleted
  at once.

## Requirements

| | |
|---|---|
| Operating system | macOS on Apple Silicon (`arm64`); no other platform is supported |
| Python packages | uv group `voice`: `uv sync --group voice` (installed only on macOS `arm64`) |
| Disk | about 0.9 GB for the nano model, in the Hugging Face cache (`~/.cache/huggingface`) |
| Browser | a browser with `MediaRecorder` and the Web Audio API, on `localhost` or `127.0.0.1` (the microphone is allowed only on secure pages) |
| Network | only the first time, to download the model from Hugging Face (public, no account needed) |

## Versions in use

The versions of the tests below. `uv.lock` pins the exact versions of every package.

| Component | Version |
|---|---|
| mlx-audio | 0.6.11 (the first release with Cohere Transcribe 2.0; `pyproject.toml` asks for `>=0.6.11`) |
| mlx, mlx-metal | 0.32.5 |
| transformers | 5.27.1 |
| huggingface-hub | 2.7.0 |
| numpy | 2.5.5 |
| Python | 3.12.16 |
| Next.js, React (web UI) | 16.5.1, 19.3.1 |
| Node.js | 24.18.0 |
| macOS | 27.2.1, Apple M4 Pro |

## Models

| Model | Parameters | Status |
|---|---|---|
| [CohereLabs/cohere-transcribe-2.0-nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano) | 0.45B | **tested**, the default (`[agent.voice] model`); revision `d99838e` of the Hugging Face repository |
| [CohereLabs/cohere-transcribe-2.0](https://huggingface.co/CohereLabs/cohere-transcribe-2.0) | 2.15B | not tested; it should load in the same way, and is expected to be more accurate and slower |

Both are released under the Apache 2.0 license and load in mlx-audio directly from Hugging
Face, without conversion. The community MLX conversions (e.g. `mlx-community/...-8bit`) are
not used: the official checkpoints are preferred.

### Measures with the nano model

On the Mac above, from a test of the transcriber and the responses of `/transcribe`:

| | |
|---|---|
| Model load, from the cache | about 3 s, in the background at start |
| First transcription after the start | about 1.6 s for 10 s of audio |
| Later transcriptions | about 0.2 s for 10 s of audio, about 0.25 s for 25 s |

## Languages

The models support 14 languages: Arabic, Chinese, Dutch, English, French, German, Greek,
Italian, Japanese, Korean, Polish, Portuguese, Spanish, Vietnamese. The language of the
questions is `[agent.voice] language` (default `it`). A fixed language is more reliable on
short questions than `auto`, and with `auto` the MLX port does not say which language it
detected.

| Language | Code | Status | Notes |
|---|---|---|---|
| Italian | `it` | **works well** | the Italian samples of the model repository (10 s and 25 s) were transcribed almost word for word, with punctuation; one rare word was wrong ("rachide" heard as "arachide"). Questions recorded with the microphone in the UI work well |
| English | `en` | **works** | questions recorded with the microphone in the UI, by a non-native speaker, were transcribed correctly |
| the other 12 | | not tested | |

## Known limits

- The MLX port decodes one recording at a time, greedily (no beam search, no batching).
- A recording is at most `[agent.voice] max_seconds` long (default 30 s).
- A saved Hugging Face token that has expired makes the first download fail: run
  `hf auth logout` (or `hf auth login`). Once the model is in the cache, it only causes a
  warning at start.
- `scripts/start_agent_ui.sh` keeps the `voice` group installed (`uv sync --inexact`); a plain
  `uv sync` removes it, and the microphone disappears until `uv sync --group voice`.
- The microphone cannot be tested in browsers without one, such as embedded preview panes:
  use Chrome or Safari.

## Sources

- [Cohere Transcribe 2, Cohere blog](https://cohere.com/blog/transcribe-2)
- [mlx-audio](https://github.com/Blaizzy/mlx-audio), README of `mlx_audio/stt/models/cohere_asr_v2`
