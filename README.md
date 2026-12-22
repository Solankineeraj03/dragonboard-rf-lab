# DragonBoard RF bench assistant

Build an **RF bench assistant that runs on the DragonBoard**. The board owns RF calculations, notes, first-pass LLM generation and, in the sweep milestone, file import and comparison. It returns a direct note if its own model cannot explain a question the note answers. An unanswered question can go to the Mac and finally the RTX host when you configure those fallbacks.

## Measured results on the DragonBoard 410c

Four model checkpoints generated text on the board's Cortex-A53 CPU under Android 6.0.1 with 1 GB of installed RAM. The December 11 tests used short RF prompts and the December 16 Qwen3.5 test used a headless benchmark and a persistent server.

| Board model | GGUF size | Measured generation throughput | RF answer quality |
|---|---:|---|---|
| SmolLM2-135M-Instruct Q4_K_M | 105 MB | 9.87–10.73 tok/s | 0/2 matched questions |
| Qwen2.5-0.5B-Instruct Q4_K_M | 398 MB | 0.31–0.34 tok/s mmap; 4.42–4.78 tok/s eager | 2/2 matched questions |
| Qwen3-0.6B IQ3_XXS | 346 MB | 3.41–3.43 tok/s | 1/2 matched questions |
| Qwen3.5-0.8B Q4_0 | 507 MB | 4.00 tok/s headless `tg32`; 3.97 tok/s warm RF request | 3 clean correct answers on 6 model calls; seventh CLI question gated |

For Qwen2.5, eager weight loading reduced one matched answer from **47.15 s to 14.58 s**, with peak RSS increasing from 377 to 422 MiB. The Qwen3.5 persistent headless server processed a 64-token synthetic prompt at 14.85 tok/s using four threads. Its shorter warm RF request completed in 8.66 s after the server had loaded.

[Full benchmark report](benchmarks/dragonboard-410c.md) includes per-question throughput, latency, memory, page faults, failures, model provenance, and the replay commands. The figures describe different workloads and operating conditions.

## Project overview

The first milestone is a sourced LLM answer generated on the DragonBoard with the network disconnected. The first instrument milestone uses simulated or borrowed `.s1p` files. A physical VNA becomes useful once you want to measure a real device under test (DUT).

The PA load-pull demo connects the board to the Falcomm project. It selects a simulated load from a local dataset for a given frequency, drive, supply, and minimum output power. Qwen can explain the selection on the board.

```mermaid
flowchart LR
    EDGE[DragonBoard: RF math, notes and local LLM] -->|Still unanswered| MAC[Mac: fallback LLM]
    MAC -->|Still unanswered| GPU[RTX 3090: optional vLLM fallback]
```

## Web chat

The project site replays two verified results so visitors can try a load-pull query in the browser. For live answers, connect ADB to a DragonBoard with the PA demo files installed, then start the local web server from the project checkout. [Open the browser demo](https://solankineeraj03.github.io/dragonboard-rf-lab/)

```sh
adb devices
python3 serve_rf_chat.py --board BOARD_IP:5555
```

Open **http://127.0.0.1:8765** and try **Find a matching load**. The Python server forwards the four numeric query fields to the existing board script. SQLite selects the load on the board, and the optional Qwen explanation also runs there. The server binds to loopback. The GitHub Pages version uses the recorded cases and runs entirely in the visitor's browser.

To automatically fill missing operating points, start the local server with a Falcomm checkout that has the IHP dataset, Python environment, ngspice build, and pinned model files installed:

```sh
python3 serve_rf_chat.py --board BOARD_IP:5555 --falcomm-root "$HOME/Falcomm"
```

The board checks its saved data first. On a missing point, the Mac simulates a set of loads using ngspice and the same IHP testbench as the saved sweep. The Falcomm ensemble can guide candidate selection within its training domain. Outside that domain the search goes directly to ngspice. The simulator determines the ranking inputs in both cases. The new converged rows and their provenance go into the board's SQLite cache, and the board reruns the lookup and optional explanation. Subsequent questions at that operating point can use those rows immediately.

## 1. Mac · verify the CLI before deployment

```sh
cd /path/to/dragonboard-rf-lab
python3 --version
python3 -B -m unittest -v
python3 rf_lab.py 'An S11 reading is −10 dB. What percentage of incident power is reflected?'
python3 rf_lab.py --offline 'What’s the difference between S11 in dB and return loss?'
python3 rf_lab.py --offline 'What could cause a matching network to shift resonance?'
python3 rf_lab.py --return-loss-db 20
```

Python 3.7 or newer is sufficient and the CLI uses only the standard library. The −10 dB example returns **10% reflected power**, **10 dB return loss**, and **1.92495:1 VSWR**. For signed S11 log magnitude `d = 20 log10(|S11|)`, the reflected power fraction is `10^(d/10)` and return loss is `−d`. Its domain is finite measurements of passive devices, with signed S11 at or below 0 dB and positive-convention return loss at or above 0 dB. Use `--s11-db=-10` or `--return-loss-db=10` for unambiguous numeric input. Natural-language calculation routing recognizes one named measurement with a dB unit and a supported calculation question. [Keysight reflection measurements](https://helpfiles.keysight.com/csg/m9485a/tutorials/reflection_measurements.htm)

Questions with relevant notes can use the board model for a short explanation. If it abstains or fails, any directly matching note answers the question locally. For remaining questions, the CLI tries configured Mac and GPU endpoints in that order. A timeout, invalid or truncated response, or `INSUFFICIENT_EVIDENCE` reply advances the route. Each model gets the question and at most two relevant notes. `--offline` permits only the loopback board endpoint. The CLI prints `route=` on stderr and exits `1` if it remains unanswered or `2` for invalid arguments or calculation inputs. The tests use a temporary loopback mock to exercise routing and failures.

## 2. DragonBoard · first power-on and OS check

1. With the board disconnected, check the Security-01 adapter label and assemble the planned 4.8 × 1.7 mm tip. The board calls for an EIAJ-3 **4.75 × 1.7 mm, center-positive** plug and recommends **12 V DC, 2 A**. Put the multimeter in DC-voltage mode, red probe on the tip's inner contact and black on the outer barrel, keeping the probes from touching each other. Read approximately **+12 V**. Also verify the physical fit without forcing it. The kit's printed size alone leaves the fit and actual polarity unverified. [96Boards power adapter guide](https://www.96boards.org/documentation/consumer/dragonboard/dragonboard410c/getting-started/power-adapter.md.html)
2. With power still disconnected, put all four S6 switches in their normal `0000` positions. Connect HDMI and the USB keyboard, select the HDMI input on the monitor, and leave the micro-USB OTG cable disconnected. Plug the verified supply into the barrel jack. The board powers on when you attach power. Initial Android setup can take several minutes. [96Boards hardware manual](https://www.96boards.org/documentation/consumer/dragonboard/dragonboard410c/hardware-docs/hardware-user-manual.md.html)
3. At a Linux terminal, run the checks below. If you see Android, record the software shown under **Settings → About** and see the installation branch below. If the screen stays blank, check input, cable, switch positions and power first. The board's UART console is an option if you have a compatible **1.8 V logic** adapter. [96Boards UART console](https://production.96boards.org/documentation/consumer/dragonboard/dragonboard410c/guides/uart-serial-console.md.html)

```sh
cat /etc/os-release
uname -m
getconf LONG_BIT
python3 --version
free -h
df -h /
id -un
ip -4 addr show
```

`/etc/os-release` identifies the distro. `aarch64` and `64` confirm the kernel architecture and userspace bitness. `free` and `df` show RAM and root filesystem headroom. `id` gives the login name. `ip` shows the addresses the board has obtained. On Debian, `dpkg --print-architecture` is an additional check for `arm64`. Match native executables to the installed OS and its userspace ABI, even when the Mac and DragonBoard both use ARM64.

### If it boots Android or the installed Linux is unusable

**Verified on this DragonBoard on December 11, 2026.** The installed OS is Android 6.0.1 with `arm64-v8a` support and a working ADB shell over Wi-Fi. SmolLM2-135M-Instruct Q4_K_M generated text locally using a CPU-only `llama-simple` build from llama.cpp `b7898`. The build used Android NDK r27d, Android API 23, and the ARMv8-A baseline. The upstream Android binary inspected for this test targets API 28. [llama.cpp release](https://github.com/ggml-org/llama.cpp/releases/tag/b7898), [Android NDK release](https://github.com/android/ndk/releases/tag/r27d), [model and checksum](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/blob/main/SmolLM2-135M-Instruct-Q4_K_M.gguf)

From the Android shell, rerun the deployed check with `sh /data/local/tmp/rf-lab-smoke-0MgKfr/describe-return-loss.sh`. A prompt with one worked example produced “It indicates a better impedance match and less reflected power.” llama.cpp reported 12.24 generated tokens per second and 5.05 seconds total for that run. Simpler prompts produced factual errors, including a flipped return-loss sign, so the calculator remains the source for exact values. Wi-Fi carried the ADB commands during the test. On December 16, the full CLI was exercised against a persistent Qwen3.5 Android server through ADB forwarding. [RF note source](https://helpfiles.keysight.com/csg/m9485a/tutorials/reflection_measurements.htm)

#### Quantized Qwen results on Android

I ran two matched note-grounded RF questions with a 256-token context and up to 32 output tokens. Qwen3 used its non-thinking prompt format. These are short CPU-only runs on this DragonBoard. File size is decimal MB, resident memory is the highest sampled `VmHWM` for the model process, and total time includes prompt processing and generation as reported by llama.cpp. [Qwen2.5 checkpoint](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF/blob/main/Qwen2.5-0.5B-Instruct-Q4_K_M.gguf), [Qwen3 checkpoint](https://huggingface.co/bartowski/Qwen_Qwen3-0.6B-GGUF/blob/main/Qwen_Qwen3-0.6B-IQ3_XXS.gguf), [Qwen3 prompt format](https://huggingface.co/Qwen/Qwen3-0.6B)

| Model | File size | Correct | Decode tokens/sec | Total time | Sampled peak RSS |
|---|---:|---:|---:|---:|---:|
| SmolLM2-135M Q4_K_M | 105 MB | 0/2 | 9.87–10.73 | 4.96–6.03 s | 125–126 MiB |
| Qwen2.5-0.5B Q4_K_M | 398 MB | 2/2 | 0.31–0.34 | 46.88–70.63 s | 371–375 MiB |
| Qwen3-0.6B IQ3_XXS | 346 MB | 1/2 | 3.41–3.43 | 19.37–23.21 s | 365–399 MiB |

Qwen2.5 spent time in disk sleep during the numeric run, and the process incurred 290 additional major page faults between two nearby samples. Qwen3 produced roughly ten times as many tokens per second in these runs. Its tighter quantization leaves a smaller weight file, while its compute buffers and tokenizer still contribute to resident memory. The benchmark changed both the model and the quantization format. On an extra Qwen3 run, adding a worked example made it repeat both possible answers to the conceptual question. That run took 26.51 seconds and recorded 3,657 major faults at the last sample.

From the DragonBoard's Android shell, repeat the local Qwen3 numeric check with `sh /data/local/tmp/rf-lab-smoke-0MgKfr/bench-local-rf.sh qwen3 numeric`. The script also accepts `qwen` or `smol` as the first argument and `loss` for the conceptual question. The model files are already on the DragonBoard's storage. The Mac used a temporary LAN transfer for deployment and ADB to capture results.

#### Weight loading and CPU tuning on Android

The on-board `llama-tune` runner uses the same CPU-only llama.cpp build with flags for eager weight loading and thread count. Both loading modes read the local GGUF from eMMC. The `--no-mmap` flag loads the weights into process memory at startup. Each benchmark launched a new process, used a 24-token output cap and left Android's filesystem cache in its natural state. First-token time and total time include model startup. [llama.cpp b7898 loading options](https://github.com/ggml-org/llama.cpp/blob/b7898/tools/server/README.md)

To rebuild the runner, apply [the example patch](android-llama-tune.patch) to llama.cpp `b7898` and build the `llama-simple` target with the Android NDK r27d CMake toolchain. Set `ANDROID_PLATFORM=android-23`, `ANDROID_ABI=arm64-v8a`, `ANDROID_STL=c++_static`, `BUILD_SHARED_LIBS=OFF`, `GGML_NATIVE=OFF`, `GGML_CPU_ARM_ARCH=armv8-a`, `GGML_OPENMP=OFF`, and `GGML_LLAMAFILE=OFF`. Copy the resulting executable to the board as `llama-tune`. [llama.cpp Android build guide](https://github.com/ggml-org/llama.cpp/blob/b7898/docs/android.md)

| Model and question | Loading | Threads | First token | Total | Peak RSS | Major faults |
|---|---|---:|---:|---:|---:|---:|
| Qwen2.5, return-loss direction | mmap | 4 | 14.45 s | 47.15 s | 377 MiB | 5,612 |
| Qwen2.5, return-loss direction | eager | 4 | 12.25 s | 14.58 s | 422 MiB | 30 |
| Qwen2.5, numeric | eager | 4 | 14.28 s | 18.18 s | 425 MiB | 43 |
| Qwen2.5, numeric with precomputed facts | eager | 4 | 12.80 s | 16.24 s | 422 MiB | 37 |
| Qwen3, numeric | mmap | 4 | 21.79 s | 25.93 s | 395 MiB | 1,030 |
| Qwen3, numeric | mmap | 2 | 32.74 s | 39.68 s | 399 MiB | 4 |
| Qwen3, numeric with precomputed facts | mmap | 4 | 13.54 s | 19.61 s | 397 MiB | 194 |

Both Qwen2.5 loading modes gave the same correct direction answer. Eager loading cut 32.57 seconds from that run and used about 45 MiB more peak process memory. Qwen2.5 also returned the correct numeric answer in eager mode. Qwen3 correctly answered the numeric question at both thread counts. Asking it to summarize precomputed facts reduced input from 87 to 59 tokens and prompt processing from 16.54 to 11.34 seconds with four threads. The shorter prompt gives the model the result directly and tests its ability to explain those facts.

From the Mac, repeat the two Qwen2.5 loading runs and stream an answer over Wi-Fi ADB. In the streaming test, the Mac displayed the first text at 13.05 seconds and received the full correct sentence at 16.30 seconds. The DragonBoard performed all inference.

```sh
board=BOARD_IP:5555
runner=/data/local/tmp/rf-lab-smoke-0MgKfr/tune-rf.sh
adb -s "$board" shell sh "$runner" qwen mmap 4 loss
adb -s "$board" shell sh "$runner" qwen eager 4 loss
adb -s "$board" shell "RF_TUNE_LIVE=1 sh '$runner' qwen eager 4 compact"
```

#### Headless Qwen3.5-0.8B Q4_0

On December 16, a newer llama.cpp build at `c4b6890` ran Qwen3.5-0.8B Q4_0 (507 MB) with Android's framework stopped. With eager loading, the synthetic `pp64` and `tg32` tests measured 11.36 and 3.27 tok/s with three threads, and 14.85 and 4.00 tok/s with four threads. A persistent four-thread server also returned a correct 15-token RF explanation in an 8.66-second warm request at 3.97 decode tok/s. Its sampled RSS after that request was about 649 MiB.

The [headless benchmark](board/bench-headless.sh) and [server startup](board/serve.sh) scripts record the working configuration. Stopping the framework frees memory, and the server adjusts its low-memory-killer score after an earlier request was killed. These scripts require root and alter Android's running state. The [full benchmark report](benchmarks/dragonboard-410c.md#december-16--qwen35-headless-benchmark) records the observed failures, throughput, seven-question CLI check, and recovery and replay instructions.

#### Falcomm PA load-pull demo

At **2.45 GHz**, **−24 dBm input**, and **1.2 V supply**, ask for the highest power-added efficiency (PAE) with output of at least **−12 dBm**. The Falcomm IHP ngspice sweep has 48 loads at this operating point. Thirteen meet the requirement. The DragonBoard selected **200 + j0 Ω**, with **8.0550% PAE**, **−8.0339 dBm output**, and **15.9661 dB gain**. This is source row **2004**. The base lookup took **0.26 seconds** on the board, including the shell and SQLite. The same lookup with Qwen's explanation took **18.34 seconds**, including model startup.

From the Mac, run the deployed demo. Omit `--explain` for the database result alone.

```sh
adb -s BOARD_IP:5555 shell sh /data/local/tmp/rf-lab-smoke-0MgKfr/pa_load_pull.sh 2.45 -24 1.2 -12 --explain
```

To rebuild and deploy the data from Falcomm, start in the DragonBoard project directory. The exporter uses Falcomm's validated HDF5 loader and its existing Python environment. The board uses its installed SQLite command and reads the SQLite export locally. The optional explanation uses the existing `llama-tune` executable and Qwen2.5 GGUF in the same board directory.

```sh
falcomm="$HOME/Falcomm"
board=BOARD_IP:5555
board_dir=/data/local/tmp/rf-lab-smoke-0MgKfr
scratch=$(mktemp -d)
PYTHONPATH="$falcomm" "$falcomm/.venv/bin/python" -B export_pa_load_pull.py \
  "$falcomm/pa_load_pull/results/ihp_load_pull.h5" "$scratch/ihp_load_pull.sqlite"
adb -s "$board" push "$scratch/ihp_load_pull.sqlite" "$board_dir/ihp_load_pull.sqlite"
adb -s "$board" push pa_load_pull.sh "$board_dir/pa_load_pull.sh"
```

The export contains 2,880 converged simulation rows, a dataset ID, and the original point IDs. The lookup accepts sampled operating points and ranks eligible loads by PAE, then output power and point ID for ties. It reports separately when a point is absent and when no sampled load clears the output requirement. Its numerical results come directly from the stored simulation. Off-grid PA prediction and verification of a physical amplifier are separate milestones.

The historical board-specific Debian route is Linaro **21.12**, a Debian sid snapshot with an SD installer. The official download location was inaccessible during research, and the public mirror I inspected lacks a complete install image. A University of Maine lab reports getting Debian Trixie running after installing Linaro 21.12 and doing a separate kernel bring-up. Trixie packages contain DragonBoard 410c U-Boot binaries and the `apq8016-sbc.dtb` device tree. Those are components for a manual port. A first-time install still needs a complete DragonBoard 410c image or a verified board-specific boot and rootfs path. [Historical release location](https://builds.96boards.org/dragonboard410c/linaro/debian/21.12/), [archive assets](https://github.com/boardport/linaro-releases/releases/expanded_assets/db410c-debian-21.12), [Trixie bring-up report](https://web.eece.maine.edu/~vweaver/projects/coresight/), [Debian bootloader files](https://packages.debian.org/trixie/arm64/u-boot-qcom/filelist), [Debian kernel device trees](https://packages.debian.org/trixie/arm64/linux-image-6.12.86%2Bdeb13-arm64/filelist)

If the distro is flexible, **Nura v26.06** (formerly postmarketOS) lists `arrow-db410c` in Testing and its build index records a December 4 console build. I could verify the publisher's build listing. The artifact and its checksum were inaccessible during research. Before writing any disk, verify a complete image against its publisher's digest and confirm the board-specific install and recovery instructions for the partition layout you have. A microSD card and reader are needed for a route that uses SD media. [Nura installer listing](https://nura.eco/install/), [build index](https://build.nura.eco/), [pinned console artifact directory](https://images.nura.eco/bpo/v26.06/arrow-db410c/console/20261204-0200)

### DragonBoard · connect the network and enable SSH

Connect to a 2.4 GHz lab Wi-Fi network through the desktop controls if available. On a terminal with NetworkManager, use the commands below and substitute your SSID. A USB Ethernet adapter is an alternative when the OS has a driver for it. The board has no built-in Ethernet. The Mac, board and GPU host need a LAN path that permits devices to reach each other. [96Boards kit and networking](https://production.96boards.org/documentation/consumer/dragonboard/dragonboard410c/getting-started/aws-kit/)

```sh
nmcli device wifi list
nmcli --ask device wifi connect 'YOUR_2_4_GHZ_SSID'
ip -4 addr show
```

On Debian with working package sources and systemd, install the tools below and start SSH. If the installed image uses a default account password, change it locally with `passwd` before enabling remote login. Record the ED25519 fingerprint from the local console to verify the identity of the board on your Mac.

```sh
sudo apt-get update
sudo apt-get install --no-install-recommends python3 openssh-server ca-certificates curl
sudo systemctl enable --now ssh
sudo ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

### Mac · verify SSH and deploy the two files

Replace the target with the board username and IP from the console. At the first SSH prompt, compare the displayed host fingerprint to the one from the board.

```sh
cd /path/to/dragonboard-rf-lab
board_target='YOUR_BOARD_USER@YOUR_BOARD_IP'
ssh "$board_target" 'mkdir -p ~/rf-lab && python3 --version'
scp rf_lab.py rf_notes.json "$board_target:rf-lab/"
ssh "$board_target"
```

### DragonBoard · prove the offline path

```sh
cd ~/rf-lab
python3 rf_lab.py --offline --s11-db=-10
python3 rf_lab.py --offline 'What could cause a matching network to shift resonance?'
```

## 3. DragonBoard · run the first LLM entirely on the board

On 64-bit Debian with working package sources, build llama.cpp for the Cortex-A53 baseline. The single compile job limits peak RAM. If the installed distro lacks a compatible compiler or the build exceeds available RAM, build the same target in a Linux AArch64 environment compatible with the board's userspace and copy the runtime back to the board. [llama.cpp build guide](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md), [pinned llama.cpp release](https://github.com/ggml-org/llama.cpp/releases/tag/b13034)

```sh
cd ~/rf-lab
sudo apt-get install --no-install-recommends build-essential cmake git libssl-dev time
git clone --depth 1 --branch b13034 https://github.com/ggml-org/llama.cpp.git
cmake -S llama.cpp -B llama.cpp/build -DCMAKE_BUILD_TYPE=Release \
  -DGGML_NATIVE=OFF -DGGML_CPU_ARM_ARCH=armv8-a
cmake --build llama.cpp/build --target llama-server llama-bench --parallel 1
```

Download the 105 MB SmolLM2-135M-Instruct Q4_K_M GGUF and verify it before starting the server. The same GGUF can also be downloaded on the Mac and copied via `scp` if the board has trouble downloading it. The port, context size, slot count, batch size and thread count below are initial test parameters. [GGUF file and SHA-256](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/blob/main/SmolLM2-135M-Instruct-Q4_K_M.gguf), [llama-server options](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)

```sh
cd ~/rf-lab
curl -fL -o smollm2.gguf \
  'https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/resolve/d255afaffd3441b95abca9b5cc4c819b93f66936/SmolLM2-135M-Instruct-Q4_K_M.gguf' &&
  printf '%s  %s\n' 2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d smollm2.gguf | sha256sum -c -
```

After the checksum passes, start the server on the board and keep this terminal open.

```sh
cd ~/rf-lab
llama.cpp/build/bin/llama-server -m smollm2.gguf --alias smollm2 \
  --host 127.0.0.1 --port 8080 -ngl 0 -c 512 -np 1 -b 64 -ub 64 -t 2
```

From a second DragonBoard terminal, verify the model ID and request a one-sentence explanation. Repeat from the board's local console with the network disconnected. **Milestone 1 passes when you see `route=board` and the generated answer preserves the note's facts**, including the sign convention for return loss. Then confirm an exact calculation still gives `route=calculation`.

```sh
cd ~/rf-lab
export RF_LAB_BOARD_API_BASE_URL='http://127.0.0.1:8080/v1'
curl -fsS "$RF_LAB_BOARD_API_BASE_URL/models"
python3 rf_lab.py --offline 'What is return loss?'
python3 rf_lab.py --offline --s11-db=-10
```

If the generation times out, the board model request allows 60 seconds by default. Set `RF_LAB_BOARD_TIMEOUT` to a larger value for a cold diagnostic run and measure it. The CLI caps local generation at 32 tokens. Keep the initial workload to short, testable RF answers and use the direct passage as the baseline for factual accuracy.

## 4. Mac · first fallback for unanswered questions

Use a larger local model on the Mac once you have measured what the board can handle. On the Apple Silicon Mac, start with Qwen3-4B-Instruct-2507 Q4_K_M via llama.cpp. In a second Mac terminal establish a reverse SSH tunnel so the board can reach the Mac's loopback listener. Keep both terminals open. [Homebrew llama.cpp](https://formulae.brew.sh/formula/llama.cpp), [Qwen3 4B GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF)

```sh
brew install llama.cpp
llama-server -hf unsloth/Qwen3-4B-Instruct-2507-GGUF:Q4_K_M \
  --alias rf-lab-mac --host 127.0.0.1 --port 8081 -c 4096 -np 1 -ngl 99
```

```sh
ssh -N -o ExitOnForwardFailure=yes \
  -R 127.0.0.1:8081:127.0.0.1:8081 YOUR_BOARD_USER@YOUR_BOARD_IP
```

On the DragonBoard, enable the Mac and test an RF question outside the current note topics. A board answer still wins whenever available.

```sh
cd ~/rf-lab
export RF_LAB_MAC_API_BASE_URL='http://127.0.0.1:8081/v1'
curl -fsS "$RF_LAB_MAC_API_BASE_URL/models"
python3 rf_lab.py 'How do I estimate the noise figure of a cascade of amplifier stages?'
```

## 5. RTX host · optional final fallback

These commands assume Linux with a working NVIDIA driver and a shell where vLLM is installed. If needed, use an isolated Python environment and install via `uv venv --python 3.12`, `. .venv/bin/activate`, and `uv pip install vllm --torch-backend=auto`. Record the installed vLLM, CUDA/driver and model revision when you start comparing performance. [vLLM installation quickstart](https://docs.vllm.ai/en/stable/getting_started/quickstart/)

```sh
nvidia-smi -L
nvidia-smi topo -m
vllm --version
CUDA_VISIBLE_DEVICES=0 vllm serve Qwen/Qwen2.5-1.5B-Instruct \
  --served-model-name rf-lab --host 127.0.0.1 --port 8000 \
  --dtype bfloat16 --max-model-len 4096 --max-num-seqs 4 \
  --gpu-memory-utilization 0.75
```

In a second terminal on the GPU host, wait for the first download and server startup, then verify that `/v1/models` lists `rf-lab`. If you already have an OpenAI-compatible vLLM server, use its existing model ID and endpoint in the board commands. [vLLM OpenAI-compatible API](https://docs.vllm.ai/en/stable/serving/openai_compatible_server/)

```sh
curl -fsS http://127.0.0.1:8000/v1/models
```

### DragonBoard · enable the RTX fallback over the LAN

From a board terminal, use an SSH account on the GPU host to open a loopback port on the board. This lets the API stay on GPU host loopback. Keep this terminal open. If you choose a direct private-LAN endpoint, bind the server to the specific private IP, limit inbound traffic to the board in the host firewall, and set `VLLM_API_KEY` on the GPU host and `RF_LAB_API_KEY` on the board. Substitute the private endpoint URL in the second block. vLLM's API key covers selected endpoints, so the firewall or tunnel still matters. [vLLM network security](https://docs.vllm.ai/en/stable/usage/security/)

```sh
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:8000:127.0.0.1:8000 YOUR_GPU_USER@YOUR_GPU_LAN_IP
```

In a second DragonBoard terminal, run:

```sh
cd ~/rf-lab
export RF_LAB_API_BASE_URL='http://127.0.0.1:8000/v1'
export RF_LAB_MODEL='rf-lab'
export RF_LAB_TIMEOUT=15
curl -fsS "$RF_LAB_API_BASE_URL/models"
python3 rf_lab.py 'How do I estimate the noise figure of a cascade of amplifier stages?'
```

Base URLs end in `/v1`. Set `RF_LAB_BOARD_MODEL`, `RF_LAB_MAC_MODEL`, or `RF_LAB_MODEL` to match a custom server alias. Timeouts and bearer keys use the same prefixes as the base URLs. For a keyed GPU endpoint add `-H "Authorization: Bearer $RF_LAB_API_KEY"` to the `curl` check. To verify priority, run the noise-figure question with both fallback tunnels open and look for `route=mac`. Close the Mac tunnel and repeat to see `route=gpu`. `--offline` keeps both fallbacks out of the request.

## 6. Board-first roadmap

| Stage | Build or compare | Exit condition |
|---|---|---|
| 1. Board-generated answer | Run SmolLM2-135M on the DragonBoard and generate a short explanation from the local notes. | The answer preserves the facts and reports `route=board` with the network disconnected. |
| 2. Maximize local work | Measure the board at 1, 2 and 4 threads. Compare a larger small model if memory and latency allow. Parse and compare simple one-port sweeps on the board. | Record the board answer rate, peak RAM, latency and unsupported cases. Recover a known simulated sweep shift within the grid resolution. |
| 3. Real bench validation | Borrow a VNA and calibration standards. Capture repeat sweeps of a known load and one passive DUT before and after a controlled change. | The board reports the change and flags results near the measured repeatability or sweep spacing. |
| 4. Mac fallback | Serve the quantized 4B model and use the Mac for larger analyses or formats the board cannot yet process. | The Mac answers an unresolved question and receives no request for a board answer. |
| 5. RTX fallback if needed | Test stronger models on cases the Mac also leaves unanswered. | Log the incremental quality on those cases and how often a request actually needs the RTX host. |

### The first bench experiment

Generate two simulated one-port sweeps on an 80–120 MHz grid at 100 kHz spacing. Use a series RLC with `R = 50 Ω`, `L = 100 nH`, and `C = 25.33 pF` for the baseline and `C = 30 pF` for the changed circuit. Set `Z0 = 50 Ω`. The expected ideal best-match frequencies are approximately **100.0 and 91.9 MHz**. Calculate `Z = R + j(2πfL − 1/(2πfC))`, then `S11 = (Z − Z0)/(Z + Z0)`. Retain complex S11 and label the input and results as simulated. [ngspice AC analysis](https://nmg.gitlab.io/ngspice-manual/analysesandoutputcontrol_batchmode/analyses/ac_small-signalacanalysis.html), [Keysight reflection and impedance](https://helpfiles.keysight.com/csg/m9485a/tutorials/reflection_measurements.htm)

- **DragonBoard** starts with a small reader for one-port Touchstone in one known format, such as `# MHz S RI R 50`. Keep the original complex samples and store the raw file hash, DUT ID, reference impedance, calibration plane, grid, settings and timestamp. Use `scikit-rf` on the Mac to verify the board's results or convert formats the board cannot yet parse. [IBIS Touchstone 2.1](https://ibis.org/touchstone_ver2.1/), [scikit-rf Touchstone and units](https://scikit-rf.readthedocs.io/en/latest/tutorials/Frequency_units.html)
- **DragonBoard** compares minimum sampled S11 and its frequency, differences in frequency and depth, and the contiguous frequency band around the minimum that sits below a stated threshold such as −10 dB. Preserve the sign of each delta. Flag different configurations, a missing crossing at a band edge, and minima at the boundaries. Describe the minimum as the best sampled match. An electrical-resonance claim needs accompanying measurements such as complex impedance or reactance. [Tektronix antenna matching measurements](https://www.tek.com/en/blog/antenna-matching-vector-network-analyzer)
- **VNA** supplies the real measurement. For a cable-connected passive DUT, run a one-port short/open/load calibration at the DUT end of the test cable, check a known 50 Ω load, and repeat the baseline before changing one variable. Compare the shift against repeatability and sweep resolution. Keep cable routing and reference plane fixed. [Rohde & Schwarz calibration methods](https://www.rohde-schwarz.com/us/products/test-and-measurement/essentials-test-equipment/spectrum-analyzers/vna-calibration-methods-and-standards_258187.html), [Keysight calibration verification](https://helpfiles.keysight.com/csg/B_Series_FieldFox_WebHelp/Chapter_6_Calibration_for_NA%2C_CAT%2C_and_VVM_Modes.htm)
- **Board model** uses the computed values and a relevant note to explain the change. For unresolved diagnoses, ask the configured fallback for a plausible cause, a competing hypothesis and one measurement that could distinguish them. Keep hypotheses linked to sweep and note IDs.

Borrow an instrument before committing to a band and accuracy requirement. NanoRFE advertises **50 kHz–4.4 GHz** for the NanoVNA V2 Plus4, with dynamic range dependent on frequency and averaging. Verify instrument-specific limits and data export on your Mac before buying. NanoVNA-Saver supports Touchstone exports. A receive-only SDR is an optional project for local spectrum occupancy. At 2.4 MS/s with 8-bit I and 8-bit Q, raw capture is about **17.3 GB/hour**. The board's two USB-A ports share one USB 2.0 upstream connection. For that experiment, measure dropped samples, save bounded captures to external storage, and send FFT or occupancy summaries over the network. USB Ethernet can help isolate 2.4 GHz measurements from the board's Wi-Fi traffic. [NanoRFE specifications](https://nanorfe.com/nanovna-v2.html), [NanoVNA-Saver](https://github.com/NanoVNA-Saver/nanovna-saver), [RTL-SDR V4 guide](https://www.rtl-sdr.com/V4/), [DragonBoard hardware manual](https://www.96boards.org/documentation/consumer/dragonboard/dragonboard410c/hardware-docs/hardware-user-manual.md.html)

### Model selection and future experiments

| Role | Model | Why try it |
|---|---|---|
| DragonBoard baseline | [SmolLM2-135M-Instruct Q4_K_M](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/blob/main/SmolLM2-135M-Instruct-Q4_K_M.gguf) | 105 MB GGUF from a third-party quantizer. Start with short answers grounded in a supplied note. |
| DragonBoard PA chat | [Qwen2.5-0.5B-Instruct Q4_K_M](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF) | Measured 4.42–4.78 decode tok/s with eager loading and correct answers to both matched RF prompts. |
| DragonBoard lower-bit experiment | [Qwen3-0.6B IQ3_XXS](https://huggingface.co/bartowski/Qwen_Qwen3-0.6B-GGUF) | Measured 3.41–3.43 decode tok/s and one correct answer out of two matched RF questions. |
| DragonBoard persistent server | [Qwen3.5-0.8B Q4_0](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/tree/6ab461498e2023f6e3c1baea90a8f0fe38ab64d0) | Verified with the Android framework stopped, at 4.00 tok/s in the four-thread generation benchmark. |
| DragonBoard challenger | [LFM2.5-350M Q4_0](https://huggingface.co/LiquidAI/LFM2.5-350M-GGUF) | Test whether the larger model answers a greater share of local questions while staying within the measured working-memory and latency budgets. |
| Mac fallback | [Qwen3-4B-Instruct-2507 Q4_K_M](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | Use the direct-answer model for the longer or less structured questions the board leaves unanswered. |
| Optional RTX API smoke test | [Qwen2.5-1.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct) | Quick way to validate vLLM routing if you enable the RTX tier. |
| Optional RTX quality fallback | [Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B) | Roughly 18 GB of BF16 weights by parameter count before runtime overhead. Test short text-only serving on one 24 GB GPU and measure the cases the Mac misses. |
| Optional different-model comparison | [Gemma 4 12B W4A16 QAT](https://huggingface.co/google/gemma-4-12B-it-qat-w4a16-ct) or [gpt-oss-20b](https://github.com/openai/gpt-oss) | Try a different model family if both Qwens make similar errors. Verify the [Gemma](https://docs.vllm.ai/projects/recipes/en/stable/Google/Gemma4.html) or [gpt-oss](https://github.com/vllm-project/recipes/blob/main/OpenAI/GPT-OSS.md) vLLM backend on your stack. |

For the Qwen3.5 challenger, keep GPU 0 serving at port 8000 and start a second endpoint on the GPU host. This is a starting configuration to test on your host. If BF16 does not start within GPU memory headroom, test a compatible weight-only quantized checkpoint with the same scoring set. Forward port 8001 separately from the board and set `RF_LAB_MODEL=rf-lab-9b` when testing it. [Qwen3.5 serving instructions](https://huggingface.co/Qwen/Qwen3.5-9B), [vLLM serve arguments](https://docs.vllm.ai/en/stable/cli/serve/), [vLLM quantization hardware matrix](https://docs.vllm.ai/en/stable/features/quantization/)

```sh
CUDA_VISIBLE_DEVICES=1 vllm serve Qwen/Qwen3.5-9B \
  --served-model-name rf-lab-9b --host 127.0.0.1 --port 8001 \
  --dtype bfloat16 --language-model-only --max-model-len 4096 \
  --max-num-seqs 2 --gpu-memory-utilization 0.90 \
  --reasoning-parser qwen3 --default-chat-template-kwargs '{"enable_thinking":false}'
```

### Where tuning is likely to pay off

1. **Tune the board before increasing model size.** Use the A53 CPU and compare 1, 2 and 4 threads. Try headless operation after setup to make more RAM available. SmolLM2's 512-token FP16 KV payload is about 11.25 MiB by architecture, in addition to weights, runtime buffers and the OS. Record `MemAvailable`, peak RSS and latency on the board itself. Mesa's documented Turnip Vulkan support starts with Adreno 6xx, and llama.cpp's documented Snapdragon backend lists newer Hexagon HTP generations. [Qualcomm board specs](https://www.qualcomm.com/processors/application-processors/products/dragonboard-410c), [Mesa Freedreno](https://docs.mesa3d.org/drivers/freedreno.html), [llama.cpp Snapdragon backend](https://github.com/ggml-org/llama.cpp/blob/master/docs/backend/snapdragon/developer.md), [SmolLM2 config](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/blob/main/config.json)
2. **Improve local evidence for the questions that fall through.** Keep units and measured conditions in short excerpts. If a common question gets a poor local answer, compare a clearer note and direct retrieval before increasing the context. SQLite FTS5/BM25 is an upgrade if measured misses justify a larger local corpus. [SQLite FTS5](https://www.sqlite.org/fts5.html)
3. **Use one 3090 if you reach the RTX tier.** Each card has 24 GB and Ampere SM 8.6. Check topology before sharding. If a vetted model needs two GPUs, compare `--tensor-parallel-size 2` against a one-GPU weight-only checkpoint. [NVIDIA RTX 3090 specs](https://www.nvidia.com/en-us/geforce/graphics-cards/30-series/rtx-3090-3090ti/), [CUDA compute capability](https://developer.nvidia.com/cuda/gpus), [vLLM parallelism](https://docs.vllm.ai/en/stable/serving/parallelism_scaling/)

From `~/rf-lab` on the board, stop the server before timing `llama.cpp/build/bin/llama-bench -m smollm2.gguf -ngl 0 -p 128 -n 32 -t 1,2,4 -r 5` to compare prompt processing and generation. Use `/usr/bin/time -v` for peak process RSS and a streaming client for user-visible time to first token. [llama-bench options](https://github.com/ggml-org/llama.cpp/blob/master/tools/llama-bench/README.md)

### What to measure

Start with a set of questions that have an exact RF calculation or a known answer in the notes. Record correct board-generated answers, direct note answers, local misses and the frequency of Mac and RTX escalation. Once sweep comparison is implemented, expand to 40 cases with 12 calculations, 12 note questions, 8 sweep comparisons and 8 cases with insufficient evidence. Track signed units, factual support, unsupported diagnoses and correct abstentions. Use the same cases when comparing models and label the machine that ran each one.

Measure p50 and p95 end-to-end latency with warm and cold runs labeled, plus peak board RSS, GPU memory and throughput. On the GPU host, `nvidia-smi --query-gpu=index,memory.used,temperature.gpu,power.draw,utilization.gpu --format=csv -l 1` can log both cards during sustained runs. Add streamed time to first **content** token in the benchmark. The milestone CLI reads the complete response, so it can only measure total request latency. Label measured board results, model file sizes and calculated memory estimates with their provenance. [vLLM metrics](https://docs.vllm.ai/en/latest/design/metrics/), [vLLM serving benchmark](https://docs.vllm.ai/en/stable/cli/bench/serve/), [NVIDIA SMI reference](https://docs.nvidia.com/deploy/nvidia-smi/index.html)

## Verification status

The physical DragonBoard boot, Wi-Fi ADB connection and four local LLM checkpoints have recorded hardware results. Live PA chat and the December 16 headless Qwen3.5 CLI were verified through the board's Android runtime over ADB. The PA chat also exercised the ensemble-guided and direct ngspice searches on the Mac, followed by on-board caching. The CLI's board → Mac → RTX routing and offline behavior were exercised with loopback HTTP mocks on the Mac. See the [benchmark report](benchmarks/dragonboard-410c.md) for the measured configurations and remaining evidence gaps.
