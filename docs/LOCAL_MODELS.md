# Local models

In local mode the whole demo runs on the demo machine: transcription, speech, the voice agent's
LLM and the one Hermes uses are containers with access to the GPU. [The README](../README.md)
explains how to start it, and how to use OpenAI-compatible APIs instead.

Measured on 14 and 15 December 2026. "Hosted API" in the comparisons is NaN's
(https://api.nan.builders), with the same or similar open models.

## Hardware

| | |
|---|---|
| GPU | NVIDIA GeForce RTX 5060 Laptop, 8 GB, Blackwell (`sm_120`), driver 620.85 (CUDA 13) |
| CPU | AMD Ryzen 9 270, 16 threads |
| RAM | 60 GB |
| Docker | 29, with the NVIDIA Container Toolkit 1.20 and CDI (`nvidia-ctk cdi generate`) |

With CDI, containers ask for the GPU with `devices: [nvidia.com/gpu=all]`. There is no Docker
runtime to configure and no need to restart Docker.

## What runs where

| Service | What it is | GPU memory | RAM |
|---|---|---|---|
| `jarvis-speech` (`speech/`) | faster-whisper `large-v3-turbo` int8 + Kokoro-82M (ONNX Runtime CUDA) behind `/v1/audio/transcriptions` and `/v1/audio/speech` | 2.6 GB | 1.5 GB |
| `jarvis-llama` | `llama-server` (official `server-cuda` image, b13258) with Qwen4-35B-A3B | 4.4 GB | 14.3 GB locked + up to 4 GB of prompt cache; n-gram table on disk |
| `jarvis-llm` (`llm/`) | priority gate in front of `llama-server`: what the clients call "the LLM" | — | ~50 MB |

The voice agent and Hermes share one `llama-server` with two slots. llama.cpp has no priorities,
so a gate stands in front of it (`llm/gate.py`): the voice comes in through `/v1` and always goes
ahead, while Hermes comes in through `/background/v1` and yields the model whenever the voice
needs it (see [Voice priority](#voice-priority)).

Besides the websites Hermes visits, one thing still goes out to the internet: its `web_search` and
`web_extract` tools, which without keys use the free tiers of search services (Exa, Keenable,
Firecrawl, Parallel). Most of the time Hermes browses with the visible Chromium, which is local.
Replacing them with our own SearXNG was postponed.

Files: `scripts/models.sh` downloads Kokoro and the LLM into `.models/` (38 GB with Qwen4). The
speech service downloads Whisper into a volume on its first start.

## Does it fit?

`scripts/check-local.sh` decides, and `scripts/demo.sh up local` and `scripts/models.sh` run it
first. It is strict on purpose. With less memory `llama-server` would still start, with more of the
model on the CPU, and Jarvis would be slow with nothing to say why.

**GPU memory: 7000 MiB free.** Less free memory was simulated by raising the margin `--fit` leaves
(15 December, with other workloads on the machine, so these figures are a little lower than in the
rest of this document):

| Free GPU memory | Prompt processing | Generation | First voice sentence |
|---|---|---|---|
| 7688 MiB (all this card has free) | 710 tokens/s | 27 tokens/s | — |
| 7388 MiB | 688 tokens/s | 26 tokens/s | 0.98 s |
| 7088 MiB | 667 tokens/s | 24 tokens/s | 0.87 s |
| **limit: 7000 MiB** | | | |
| 6788 MiB | 603 tokens/s | 20 tokens/s | 0.99 s |
| 6488 MiB | 584 tokens/s | 18 tokens/s | 1.09 s |
| 6088 MiB | 556 tokens/s | 15 tokens/s | 1.27 s |

**RAM: 23 GB available.** Starting the demo took the available memory from 46.8 to 24.5 GB. Most of
it is the model, locked in RAM; the agent takes 1.9 GB, the speech service 1.5 GB and the sandbox
0.8 GB. Qwen3.6 asks for 25 GB because its file is 2 GB bigger (an estimate, not measured).

What a demo that is already running uses counts as free, so `up` can be run again.

## Qwen4-35B-A3B by ISTA-DASLab

[ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF)
is a non-uniform quantization made with GSQ (learned scalar quantization) and RCO (which assigns a
type to each tensor within a size budget). We use IQ3_XXS: 3.25 bits per weight, 15.5 GB and,
according to its model card, 100.2% of the base model's average in their benchmarks.

- A mixture of experts with 35B parameters, 3B of them active per token, 256 experts per layer and
  hybrid attention (30 Gated DeltaNet layers and 10 with sparse attention).
- It also has an n-gram embedding table with 20B parameters (21.8 GB in Q8_0), passed with `--ple`.
  It is read from the SSD, one row per token. llama.cpp keeps it out of resident RAM
  (`--lazy-mode auto`) and never puts it on the GPU.
- `llama-server --fit` puts attention and as many experts as fit on the GPU, and the rest on the CPU.

### Qwen4 against Qwen3.6

Same conditions: speech service loaded, `--fit` with a 1 GB margin and two slots.

| | Qwen4-35B-A3B GSQ-RCO IQ3_XXS | Qwen3.6-35B-A3B UD-IQ4_XS |
|---|---|---|
| File | 15.5 GB + 21.8 GB of n-grams | 17.7 GB |
| Voice: first token / first sentence (p50) | 0.38 s / 0.89 s | 0.48 s / 0.84 s |
| Voice: tools (`llm_bench.py --check-tools`) | 8/8 | 8/8 |
| Generation | ~25 tokens/s | ~27 tokens/s |
| Hermes: "main headline of openvidu.io" | 3 steps, 16–19 s, right | 13 steps, 75 s, **wrong answer** (OpenVidu Meet's headline) |
| Hermes: "latest version of LiveKit Agents" | 6 steps, 36 s, right | — |

They are equivalent for the voice. Running tasks in Hermes, Qwen4 is clearly better, so it is the
default (`JARVIS_LOCAL_LLM=qwen4`). `JARVIS_LOCAL_LLM=qwen3.6` is still available.

Speculative decoding with Qwen4's MTP layer (`--spec-type draft-mtp`) makes things worse here. It
accepts 37% of the drafts and, with the experts on the CPU, checking them costs more than they save
(first sentence in 1.05 s, against 0.89 s without it).

## Measured latency

`tests/e2e/latency_bench.sh` (five short questions through OpenVidu), two runs:

| Stage | Hosted API | Local |
|---|---|---|
| Transcription (includes 0.35 s of silence for the VAD) | 0.7–1.3 s, peaks of 3–5 s | 0.6 s |
| LLM, first token | 0.3–0.6 s, with peaks | 0.5–0.7 s |
| LLM, first sentence | 0.5–0.9 s | 0.9–1.9 s |
| Voice, first audio | 0.25–0.35 s | 0.1–0.26 s |
| **Median the user hears** | **2.0–2.5 s, tails of 4–6 s** | **2.3–2.4 s, no tails** |

After tuning `llama-server` (see below): first token in 0.4–0.56 s, first sentence in 0.8–1.5 s and
a **median of 2.0–2.1 s**.

While Hermes worked, voice turns took 3–4 s and, when it was processing a long page, 7–22 s with
retries. With the priority gate: 1.6–2.3 s.

Hermes tasks: 10–36 s for the ones tested (open a website and read its headline, look up a version on
DuckDuckGo and PyPI, read the title of LiveKit's documentation). Now and then it takes a detour: the
same headline once took 11 steps and 56 s.

## Voice priority

In real use the demo felt slow at times: turns of 7–22 s and requests that ran into the 10 s timeout,
always while Hermes was working. llama.cpp batches the requests of all its slots together and has no
priorities. While Hermes processes the prompt of a page it has just read (4,000–21,000 tokens), the
voice request waits for it to finish. Measured with `tests/e2e/llm_priority.py` (a short question
while a 9,000-token prompt is being processed):

| | First token of the voice |
|---|---|
| Without the gate | 11.8 s |
| With the gate | 1.8–3.3 s (what is left of the batch in progress) |
| With the gate and the "user is talking" signal | 1.3 s in the test |

The gate (`llm/gate.py`):

- Holds Hermes' requests while a voice request is running, and for 2 s after it.
- If a voice request arrives while one of Hermes' has not returned a single byte yet (it is
  processing its prompt), it drops that connection. `llama-server` cancels the request and keeps what
  it had processed, and the gate sends it again once the voice is done. Hermes only notices that it
  takes longer.
- The agent tells the gate (`POST /gate/hold`) as soon as the user starts talking, so Hermes frees the
  GPU while the user talks and the audio is transcribed, not when the question has already reached the
  model.

When the user leaves, the agent also cancels their Hermes tasks: nobody is going to hear the result,
and they would keep the GPU busy during the next session.

## Tuning `llama-server`

With experts on the CPU, llama.cpp copies them to the GPU for every batch of prompt tokens, so the
batch size decides how fast prompts are processed. But the batch buffers take GPU memory, and `--fit`
makes up for it by moving experts, or whole layers, off the GPU:

| `-ub` | Margin (`--fit-target`) | Prompt processing | Generation | First voice sentence |
|---|---|---|---|---|
| 512 (default) | 1 GB | 276 tokens/s | ~27 tokens/s | 0.86 s |
| 4096 | 1 GB | 734 tokens/s | 19 tokens/s | 1.17 s |
| 4096 | 512 MB | 875 tokens/s | 31 tokens/s | 0.79 s, but Whisper runs out of memory |
| 4096 | 768 MB | 738 tokens/s | 21 tokens/s | 1.11 s |
| **2048** | **768 MB** | **~700 tokens/s** | **33 tokens/s** | **0.78 s** |

- With 2048, prompts are processed 2.5 times faster and generation improves too. A Hermes task that
  reads a page blocks the GPU for a third of the time it used to.
- KV cache in `q8_0`: half the memory, on the GPU and in RAM for each saved prompt.
- `--cache-ram 4096`: `llama-server` keeps in RAM the state of the prompts that leave a slot, and
  brings it back when they return. After a Hermes step, the next voice turn only processes 30–100
  tokens. With 2 GB, Hermes' prompts did not fit (up to 2.6 GB with the KV cache in f16: "exceeds cache
  size limit, skipping") and 11,000–21,000 tokens had to be processed again (45–86 s). With 6 GB the
  machine, which runs other services, ended up swapping.
- The 768 MB margin is not arbitrary. Whisper asks for ~160 MB in each transcription, and
  `llama-server`'s pool grows ~220 MB with long prompts. With 512 MB, a test with everything at once (a
  long prompt, a generation, 3 syntheses and 2 transcriptions) left Whisper without memory. With
  768 MB, three rounds went through without errors.

The speech service also runs one inference at a time per model (two simultaneous Kokoro syntheses needed
a second set of buffers). If CUDA fails, the process exits so that Docker restarts it in ~15 s; before,
Whisper stayed broken until it was restarted by hand.

## What had to be solved

- **The start order shares out the GPU.** `--fit` takes all the free GPU memory except its margin, so the
  speech service starts first and the LLM after it (`depends_on: service_healthy`). On startup the
  speech service also synthesizes a text that fills a whole Kokoro batch (510 phonemes): ONNX Runtime
  then reserves its peak (~0.6 GB more), and a long sentence later does not run out of memory.
- **Experts in RAM, locked.** With plain `mmap`, the kernel evicted pages of the experts when memory was
  short, and a reply went from 1 s to 20 s or more (21,000 major page faults in three requests). With
  `--load-mode mmap+mlock` (and `ulimits: memlock: -1`), 14.3 GB stay locked and there were 44 page faults.
  The n-gram table is not locked: it is read from disk on demand.
- **Warm up instead of waiting.**
  - The speech service used to take 65 s to start: CUDA compiles for `sm_120` the kernels that the ONNX
    Runtime 1.22 wheels do not bring precompiled. CUDA's kernel cache (`CUDA_CACHE_PATH`) now lives in a
    volume, and it starts in 15 s.
  - At the start of each session, while it greets the user, the agent sends its system prompt and its
    tools (`max_tokens: 1`). The first turn then only processes the user's words.
  - On startup the sandbox runs a Hermes task nobody sees. Hermes' prompt (~12,000 tokens of system prompt
    and tools) takes 30–65 s cold and then stays in `llama-server`'s cache. The first real task goes from
    69 s to 16 s. API mode skips this: it would only be billed.
- **No background work in Hermes.** After each task Hermes reviewed itself (it replays the whole task,
  ~24,000 tokens) and generated a title, with the same model. On a single GPU that delayed the next task by
  almost three minutes. In the sandbox the review, the titles, the persistent memory and the curator are
  off. Each task stands alone and the prompt does not change between tasks, so its cache always works.
- **Reasoning off.** `llama-server -rea off`, and Hermes with `agent.reasoning_effort: none`. Qwen4's
  template only accepts the levels `xhigh`, `high`, `low` and `off`, and answers with a 500 error any
  request to reason when the server has it `off` (by default Hermes turned its `medium` into `high`). The
  voice agent does not send `reasoning_effort` to llama.cpp.
- **Context: 65,536 tokens.** Shared by the two slots (`-kvu`): the voice uses 1–2k and a Hermes task
  12–25k. Doubling it to 131,072 costs a third of the speed (17 tokens/s instead of 27, first sentence in
  1.34 s instead of 0.86 s): the KV cache takes GPU memory and `--fit` moves experts to the CPU. Hermes gets
  the same figure (`model.context_length`) and compresses its history at half of it. Asking the server only
  works if it is already up, and Hermes then caches the answer even if it changes.
- **Whisper repeats its prompt when it hears noise.** The prompt ("Jarvis is a voice assistant built on
  OpenVidu.") is what makes it spell "OpenVidu" right; without it, it writes "Open Vidoo". But given a click,
  a breath or a blip of someone else's voice, it returned "OpenVidu." as if the user had said it. Without the
  prompt it returns "Thank you.", so the prompt is not the cause. The VAD now ignores sounds with less than
  0.15 s of voice (`vad_min_speech`; Silero's default is 0.05 s), which keeps short words such as "yes" and
  "no". Longer noises can still get through.
- **`hide_screen` says when not to use it.** With the screen already shared and only "Stop sharing Jarvis'
  computer screen" as its description, Qwen4 called it instead of `start_task` in 3 of 60 requests to create
  a program (the three with the same sentence, tried 20 times). Saying that it is only for when the user
  asks, and never to prepare a task, left it at 0 of 60.
- **Announcing a task must not use tools.** When a task finished, the model sometimes hid the screen instead
  of telling the result. That reply is now generated with `tool_choice="none"`.

## Earlier measurements (native binaries, before the containers)

### STT: faster-whisper `large-v3-turbo`

| Precision | Time per sentence | GPU memory |
|---|---|---|
| float16 | 0.32–0.38 s | ~1.6 GB |
| int8_float16 | 0.26–0.30 s | ~1 GB |

Perfect transcripts in English and Spanish, "Jarvis" and "OpenVidu" included.

### TTS: Kokoro-82M (ONNX)

| Where | 2.6 s sentence | 5.5 s sentence |
|---|---|---|
| CPU (16 threads) | 0.46–0.62 s | 1.1–1.4 s |
| GPU (ONNX Runtime 1.22, CUDA 12) | 0.09–0.10 s | 0.16–0.18 s |

ONNX Runtime 1.32 requires CUDA 13; with the CUDA 12 wheels, 1.22 has to be pinned.

### Other LLMs

| Model | How | GPU memory | First sentence (p50) | Tools |
|---|---|---|---|---|
| Gemma 4 E4B Q4_K_M | all on the GPU | 3.4 GB | 0.30 s | 6/8: does not hand searches over to `start_task`, and sometimes says its reasoning aloud |
| Qwen3.6-35B-A3B UD-IQ4_XS | experts on the CPU (`--cpu-moe`) | 2.9 GB | 0.92 s | 7/8 |

## Pending

- Measure the n-gram table in BF16 (41 GB, the one ISTA-DASLab recommends; the model card has not
  benchmarked the Q8_0 one we use).
- With more GPU memory, more experts on the GPU: generation is now what weighs most in the first
  sentence.

## For the blog

OpenVidu 3.9 added NVIDIA Nemotron 3.5 to Live Captions (Sherpa provider, OpenVidu PRO): 40 languages in a
single local model, designed for GPUs (https://openvidu.io/blog/2026/09/30/release-390/). It fits the
message of "everything on your own infrastructure".
