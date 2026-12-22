# DragonBoard 410c on-device inference results

Benchmark record for December 11 and December 16, 2026 (US Central time). The measurements below were recovered from the original Android shell output, llama.cpp timing logs, and the saved headless server session. Four distinct GGUF checkpoints have verified CPU inference results on the board.

## Hardware and software

- Qualcomm Snapdragon 410, four ARM Cortex-A53 cores at up to 1.2 GHz.
- 1 GB LPDDR3 and 8 GB eMMC. Android reported 944,088 KiB (about 922 MiB) of total memory and 524,284 KiB of swap.
- Android 6.0.1, API 23, arm64-v8a. All recorded board inference used the CPU.
- December 11 used llama.cpp `b7898` with the Android NDK r27d and ARMv8-A target. The December 16 build used [commit c4b6890f8ae6051f1e6be32637de1319fc58fb61](https://github.com/ggml-org/llama.cpp/commit/c4b6890f8ae6051f1e6be32637de1319fc58fb61) with the same target and NDK.

## Model inventory

| Checkpoint | Quantization | GGUF bytes | Board run |
|---|---|---:|---|
| [SmolLM2-135M-Instruct](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF) | Q4_K_M | 105,454,432 | Android shell, RF prompts |
| [Qwen2.5-0.5B-Instruct](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF) | Q4_K_M | 397,808,192 | Android shell, weight-loading comparison, PA chat |
| [Qwen3-0.6B](https://huggingface.co/bartowski/Qwen_Qwen3-0.6B-GGUF) | IQ3_XXS | 345,867,680 | Android shell, thread and prompt comparison |
| [Qwen3.5-0.8B](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/tree/6ab461498e2023f6e3c1baea90a8f0fe38ab64d0) | Q4_0 | 507,154,688 | Headless `llama-bench` and persistent `llama-server` |

The Qwen3.5 Q4_0 file was verified against SHA-256 `444406ddd926550c724ec18d5120a9d40ded44908a063b0e66e9a7e5464c652c`. The model identified itself to llama-bench as 752.39 million parameters.

The development records also contain a 532,517,120-byte Qwen3.5-0.8B Q4_K_M checkpoint tested on the Mac CPU, with SHA-256 `bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517`. LFM2.5-350M, TinyLlama-1.1B, Llama-3.2-1B, Qwen2.5-1.5B, Qwen3.5-2B and BitNet-2B were considered during model selection. Their availability or estimated memory fit is recorded in the research, with board timings unavailable in the recovered logs.

## December 11 — matched RF questions

The two common questions were:

- Does a higher positive return loss mean more or less power is reflected? Expected answer: less reflected power.
- An S11 reading is −10 dB. What is the return loss and reflected power? Expected answer: 10 dB return loss and 10% reflected power.

Each prompt included a short RF note, used a new `llama-simple` process and a 32-token generation limit. The runner used its default thread setting and memory-mapped loading. Qwen3 used an empty thinking block in its prompt. The peak RSS is the highest sampled process `VmHWM`; this is a sampled lower bound on peak resident memory. The total time is llama.cpp's reported context total, containing model startup, prompt processing and generation.

| Model | Question | Prompt tok/s | Decode tok/s | Total (s) | Sampled peak RSS (KiB) | Result |
|---|---|---:|---:|---:|---:|---|
| SmolLM2 Q4_K_M | Return loss direction | 27.38 | 9.87 | 4.956 | 128,112 | Wrong direction |
| SmolLM2 Q4_K_M | Numeric | 27.69 | 10.73 | 6.032 | 128,956 | Wrong return-loss sign |
| Qwen2.5 Q4_K_M | Return loss direction | 6.74 | 0.34 | 46.878 | 383,752 | Correct |
| Qwen2.5 Q4_K_M | Numeric | 7.09 | 0.31 | 70.634 | 380,344 | Correct |
| Qwen3 IQ3_XXS | Return loss direction | 5.08 | 3.41 | 19.371 | 373,460 | Wrong direction |
| Qwen3 IQ3_XXS | Numeric | 5.53 | 3.43 | 23.213 | 408,504 | Correct |

The two-question scores were 0/2, 2/2, and 1/2 respectively. A small prompt change improved the SmolLM2 smoke test. With a worked example it generated "It indicates a better impedance match and less reflected power" in 5.050 s at 12.24 decode tok/s; a repeat took 5.033 s at 12.48 tok/s. The additional Qwen3 example prompt produced "It means more or less power is reflected" in 26.506 s at 3.20 decode tok/s, with 401,944 KiB sampled RSS and 3,657 major faults at the last live sample. Both guided runs used different prompts from the matched two-question set.

## December 11 — weight loading and thread tuning

The `llama-tune` runner applies the [instrumentation patch](../android-llama-tune.patch) to `b7898`. It measures process-start to first content token and end-to-end wall time. Each trial started a new process with a 24-token cap. The kernel's natural page cache was retained. Eager loading uses `--no-mmap`; the RSS and major-page-fault counters come from process `getrusage`.

| Model | Question | Loading | Threads | Prompt tok/s | Decode tok/s | First token (s) | Wall (s) | Peak RSS (KiB) | Major faults |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| Qwen2.5 Q4_K_M | Return loss direction | mmap | 4 | 7.27 | 0.34 | 14.447 | 47.145 | 386,256 | 5,612 |
| Qwen2.5 Q4_K_M | Return loss direction | eager | 4 | 8.26 | 4.78 | 12.247 | 14.578 | 432,480 | 30 |
| Qwen2.5 Q4_K_M | Numeric | eager | 4 | 8.81 | 4.42 | 14.283 | 18.182 | 434,712 | 43 |
| Qwen2.5 Q4_K_M | Numeric, compact facts | eager | 4 | 8.87 | — | 12.800 | 16.241 | 432,632 | 37 |
| Qwen3 IQ3_XXS | Numeric | mmap | 4 | 5.26 | 3.42 | 21.791 | 25.933 | 404,164 | 1,030 |
| Qwen3 IQ3_XXS | Numeric | mmap | 2 | 2.89 | 2.03 | 32.736 | 39.683 | 408,528 | 4 |
| Qwen3 IQ3_XXS | Numeric, compact facts | mmap | 4 | 5.20 | 2.66 | 13.539 | 19.612 | 406,552 | 194 |

Eager loading gave a 3.23× speedup in the matched return-loss direction test, at the cost of about 45 MiB of additional peak process RSS. The numeric tests also gave correct 10 dB and 10% answers. The compact prompt supplied the calculated values explicitly. In the Qwen2.5 compact streaming experiment, the client received first text at 13.05 s and the complete answer at 16.30 s over Wi-Fi ADB.

The recovered [matched RF runner](../board/bench-local-rf.sh) and [tuning runner](../board/tune-rf.sh) preserve the historical prompts and model options. Place them next to the corresponding GGUF files and the `b7898` executables in a board directory. Run one trial at a time from its shell:

```sh
sh bench-local-rf.sh smol loss
sh bench-local-rf.sh qwen numeric
sh bench-local-rf.sh qwen3 numeric
sh tune-rf.sh qwen mmap 4 loss
sh tune-rf.sh qwen eager 4 loss
```

## December 16 — Qwen3.5 headless benchmark

Qwen3.5-0.8B Q4_0 was run with Android's framework stopped. The [headless benchmark script](../board/bench-headless.sh) invokes `llama-bench -p 64 -n 32 -t THREADS -r 2 -lm none`. The synthetic throughput tests measure prompt processing of 64 tokens and generation of 32 tokens. Their rates should be interpreted with those workloads and the headless operating condition.

| Threads | pp64 (tok/s) | tg32 (tok/s) | Lowest sampled system MemFree (KiB) | Exit |
|---:|---:|---:|---:|---|
| 3 | 11.36 | 3.27 | 30,756 | 0 |
| 4 | 14.85 | 4.00 | 31,220 | 0 |

The model size reported by the benchmark was 473.21 MiB. The sampled system free-memory figures describe the whole system, so process peak RSS is unavailable for these runs. Android's framework was stopped to recover available memory. The first graphical-mode attempt froze, and an initial headless server request was terminated by Android's low-memory killer when file cache fell below its configured threshold.

### Persistent server and RF quality

The successful server used four threads, a 1,024-token context, one slot, eager loading, batch 256, microbatch 128, no prompt RAM cache, two context checkpoints and thinking disabled. See [board/serve.sh](../board/serve.sh) for the exact startup configuration. The script also adjusts the server's low-memory-killer score. It requires root and changes board system state, and the UI can be restored with Android's `start` command or a reboot.

A warm API test generated a correct answer to the return-loss direction question:

```text
No, a higher return loss indicates less reflected power rather than more.
prompt 70 tok 14.1 tok/s | gen 15 tok 3.97 tok/s
```

- HTTP client wall time after the server was ready: 8.657 s.
- Process RSS sampled after the request: 664,996 KiB (649.4 MiB). Peak RSS was not captured in this test.
- System MemFree after the request: 33,540 KiB; Cached: 81,188 KiB; SwapFree: 514,532 KiB.

The real `rf_lab.py --offline` CLI then issued seven RF questions through the board server over ADB forwarding. Thinking was disabled and board generation was capped at 32 tokens. The seventh question shared only a weak term with the notes and was gated before invoking the board model.

| Question | Route | End-to-end (s) | Observed outcome |
|---|---|---:|---|
| What is return loss? | board | 18.5 | Correct |
| What's the difference between S11 in dB and return loss? | board | 15.6 | Correct |
| What could cause a matching network to shift resonance? | board | 16.4 | Correct |
| Where should I calibrate my VNA? | notes | 15.0 | Board output hit token limit; direct note provided |
| How would I distinguish matching network parasitics from a moving fixture? | unanswered | 18.6 | Board output hit token limit |
| Does a higher return loss mean more reflected power? | board | 18.0 | Contradictory "Yes" followed by correct reasoning |
| What is the noise figure of a cascade of amplifiers with VSWR concerns? | unanswered | 0.1 | Weak evidence gate |

Three of the six questions that reached the model had clean, correct answers; one had a contradictory opening and two hit the output limit. The separate shorter warm API test answered the direction question correctly. The quality set and serving conditions differ from the two-question December 11 experiments.

### Replaying the recorded board experiments

For the December 16 build, use Android NDK r27d, API 23, arm64-v8a, static C++ and the following flags with CMake:

```sh
-DANDROID_STL=c++_static -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF \
  -DGGML_CPU_ARM_ARCH=armv8-a -DGGML_OPENMP=OFF -DGGML_LLAMAFILE=OFF
```

Build the `llama-bench` and `llama-server` targets at the recorded commit. With the verified GGUF, executables and scripts together on the board under `/data/local/tmp/rf-lab`, run the following commands from the Mac. The headless scripts stop the Android framework and need root access; have a recovery path to the board if Wi-Fi drops.

```sh
adb -s BOARD_IP:5555 shell "cd /data/local/tmp/rf-lab && sh bench-headless.sh qwen3.5-0.8b-q4_0.gguf 4"
adb -s BOARD_IP:5555 shell "sh /data/local/tmp/rf-lab/serve.sh"
adb -s BOARD_IP:5555 forward tcp:18080 tcp:8080
RF_LAB_BOARD_API_BASE_URL=http://127.0.0.1:18080/v1 \
  RF_LAB_BOARD_MODEL=qwen3.5-0.8b RF_LAB_BOARD_TIMEOUT=120 \
  python3 rf_lab.py --offline "What is return loss?"
```

## PA load-pull chat

The December 11 Qwen2.5-0.5B Q4_K_M build also powered the local PA chat. On the 2.45 GHz, −24 dBm, 1.2 V query with a −12 dBm output floor, the board's SQLite lookup took 0.26 s and the full lookup with Qwen explanation took 18.34 s, including model startup. The correct result came from source row 2004 of the simulated IHP sweep.

The local chat subsequently gained a missing-point fallback using the Falcomm ensemble and ngspice on the Mac. In two December 11 integration checks, an in-domain point used the ensemble-guided search in 11.73 s, and an out-of-domain point used direct ngspice in 12.62 s. Both cached subsequent board lookups took about 0.3 s without the optional explanation. These timings describe the application path with simulation and storage, separate from token-generation throughput.

## Coverage

This report uses historical measurements verified against the archived console output. The current board was unreachable over ADB when the report was prepared on December 22, so additional device-only logs could not be retrieved. The Mac-only Q4_K_M trial and the model candidates in the inventory have no verified board metrics in this record.
