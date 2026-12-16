# Benchmark results

The desktop trials used Windows 11 and an RTX 5070 Ti. The [Linux checks](#linux-host-checks) cover the VM, display and a CPU model turn on two Ubuntu releases.

From a [source checkout](setup.md#from-source), run `python -m benchmarks` to recompute the timings from the published CSV files. For new trials, use the checkout's Python environment and power off the interactive desktop first.

[Model comparison](#quantization) · [100 decisions](#blue-hour) · [Click speed comparison](#click-speed-comparison) · [Run your own trial](#run-a-fresh-trial)

## Quantization

**What varies?** Each row uses a different [quantization](setup.md#model-options) of Mage-VL-Cowork. Q4 uses the least space and Q8 retains the most precision of the four. The five tasks open Files at Home, enter exact editor text, open Documents, create and check a file using Bash, and launch Calculator.

Each suite launches five fresh offline guests. The timer starts after boot and model startup. Checks inspect the resulting windows or files. Every profile uses the BF16 vision projector, direct screen capture, the initial observation in history and n-gram lookup. The runs are historical observations from the same tuning experiment, before later changes to the controller.

| Weights | Suite 1 | Suite 2 | Suite 3 | Median | Passed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Q4_K_M | 44.77 s | — | — | 44.77 s | 4/5 |
| Q5_K_M | 49.17 s | 55.61 s | 48.28 s | **49.17 s** | 15/15 |
| Q6_K | 67.53 s | — | — | 67.53 s | 5/5 |
| Q8_0 | 62.99 s | 75.69 s | 64.59 s | **64.59 s** | 15/15 |

Q5 saved 15.42 s at the median versus Q8, a 23.9% reduction. The prompt, number of model decisions and application timing all affect wall time. Q4's original exact-text check failed. Two isolated retries passed after the checker recognized both editor names. The data cannot establish that quantization caused the original failure. The [per-task CSV](../benchmarks/data/desktop.csv) labels these extra rows `recheck` and excludes them from the suite median.

To repeat Q5 and Q8, run the [source installer](setup.md#from-source) with `--extra-quants` and run the following from the repo root. Use the virtual environment under `.venv` on Linux or `%LOCALAPPDATA%\Mage-VL-Cowork\venv` on Windows.

```sh
python -m benchmarks.desktop --models Q5 Q8 --record-capture --lookup --rounds 3 --tag compare01
```

Use `--models Q4 Q6` to test the other two checkpoints. The published Q6 file was rebuilt after the original run from the same verified BF16 source using the same settings. The original Q6 file is no longer available for a byte-level comparison. Each command writes a new JSONL file under `desktop/trials`.

## Blue Hour

The separate 100-decision run used a single guest. Its [numeric trace](../benchmarks/data/blue-hour.csv) leaves out text, filenames, key values, commands, screenshots, user IDs and absolute timestamps. Times are integer milliseconds from the start of the recording.

| Task attempted | Decisions | End state in the log |
| --- | ---: | --- |
| Create the exhibition invitation and budget | 1–26 | Unverified |
| Make an Impress presentation | 27–49 | Unverified |
| Organize the photo folders | 50–68 | Agent reported success |
| Write and save the opening schedule | 69–90 | Agent reported success |
| Check framing costs and build a spreadsheet | 91–100 | Recording budget exhausted |

The 485-second video includes a short lead-in and tail. From the first task start through the final task end, 482.968 seconds elapsed. That includes pauses, retries and transitions between prompts. Speeding up playback changes none of the following numbers.

* **Decision rate** counts logged model proposals using either the GUI or shell tool. A proposal may contain a batch, request a screenshot or end a task. The 100 decisions include these turns. Formatting retries before an accepted proposal do not add decisions.
* **Input rate** counts 179 GUI calls with exit code zero. Each typed string, key combination or double-click counts once. The calculation excludes 15 waits, 9 shell calls with exit code zero and 16 failed calls (12 shell and 4 GUI). The denominator includes the time spent on all of them.
* **Click latency** selects proposals with exactly one click and one successful call. The clock starts when the observation is logged after capture. It stops when the guest command returns. That includes logging, prompt preparation, inference, parsing, dispatch and guest execution. It does not tell us the precise millisecond a pixel changed. The 23 samples have a mean of 3,115 ms and a median of 3,297 ms.

## Click speed comparison

The [README table](../README.md#skydive-and-chatgpt-cua) uses the [60-second test results](https://discuss.pytorch.kr/t/openai-mac-chatgpt-skydive-pro-business/12862) from [OpenAI’s demonstration](https://www.youtube.com/watch?v=suIHOhNhgao). The target moves after each hit. Dividing 12, 210 and 322 hits by 60 seconds gives 0.20, 3.50 and 5.37 hits per second. The mean reaction times are separate measurements. Dividing 4,656 ms by 276 ms and 178 ms gives the **17×** and **26×** improvements [OpenAI reports](https://openai.com/index/meet-skydive/) over ChatGPT computer use with GPT-6.1 Terra on Fast.

For local Q5, the [trace](../benchmarks/data/blue-hour.csv) gives 179 GUI inputs over 482.968 seconds (0.371 Hz) and 100 model decisions (0.207 Hz). One decision can produce several inputs. The 3,115 ms mean covers only the 23 single-click turns defined above. It excludes capture time and includes the wait for Ubuntu to return the command result.

Two rows in the comparison derive from mean click latency.

* **Estimated reaction rate** divides 1,000 by the mean click latency in milliseconds. For Q5, `1,000 / 3,115 ≈ 0.32 Hz`. The observed 0.37 Hz includes typing, shortcuts and batched inputs across the full session.
* **Reaction speed vs. Q5** divides Q5’s mean latency by each system’s mean latency. For Skydive Default, `3,115 / 276 ≈ 11.3×`. This describes the ratio of the reported means. A head-to-head speed test would require identical targets, timing boundaries and rules for counting misses.

The screen input row describes what the model sees. [Skydive streams video to the model](https://openai.com/index/meet-skydive/). Open Skydive streams the VM to the browser, while the model receives individual screenshots or shell output. After [setup](setup.md), local inference and tasks that use only guest applications can run without an internet connection.

## The second Writer click

The first Writer click returned at 15.405 s. The next observation at 17.468 s still showed Files. The first unambiguous frame of the open document in the original capture was at 19.875 s. The agent logged a second Writer click at 20.483 s. That puts the visible document about 0.61 s ahead of the decision. The video and host clocks are synchronized approximately. The frame time comes from reviewing the original 1× video, while [rows 4 and 5](../benchmarks/data/blue-hour.csv#L5-L6) provide the event times.

Across the 23 single-click turns, llama.cpp reported **4,214 output tokens in 22.656 seconds of decoding**, or 186.0 tokens/s in aggregate. This rate excludes prompt processing. Divide 985 ms of mean decode time by 3,115 ms of mean observed latency to get 31.6%. Doubling only that stage would save about 493 ms, assuming identical outputs and all other costs held fixed.

The CSV records server prefill and decode counters for the final generation of each decision. None of the selected 23 turns retried. The remaining 287 ms is the mean time from observation to decision minus those two counters. It includes work outside the server timers. The final 504 ms runs from logging the decision until the guest call returns.

![The stale observation on turn 5 and the mean timing of 23 single-click turns](figures/click-latency.png)

[Editable Excalidraw source](figures/click-latency.excalidraw)

## Linux host checks

The counts in this table describe the linked inference runs. [Current CI](https://github.com/manncodes/open-skydive/actions/workflows/checks.yml) also tests the packaged launcher and checkpoint selection.

On both Ubuntu runners, QEMU booted with a disposable empty disk using the app's launch flags. The test checked the VNC greeting, WebSocket listener, direct screen capture and the unchanged backing disk. A separate diskless QEMU instance supplied a 720 × 400 boot frame for OCR and one real CPU model turn. The model did not receive a scripted answer.

| Host | Tests passed / skipped | Q4 turn | Rejected proposals | Final proposal |
| --- | ---: | ---: | ---: | --- |
| [Ubuntu 24.04](https://github.com/manncodes/open-skydive/actions/runs/49711299037/job/153132217978) | 74 / 1 | 70.67 s | 0 | Request a screenshot |
| [Ubuntu 26.04](https://github.com/manncodes/open-skydive/actions/runs/49711299037/job/153132218310) | 74 / 1 | 98.33 s | 2 | Request a screenshot |

Both hosts skipped one Windows pipe race test. [Windows CI](https://github.com/manncodes/open-skydive/actions/runs/49711299037/job/153132218322) passed all 75. The [VM checks](https://github.com/manncodes/open-skydive/actions/runs/49711573343) used software emulation on Linux. The model test uses Q4_K_M, an 8K context and a BF16 projector. It times one prediction including any retries after loading the model. These are single observations on different shared runners. They cannot establish a distribution speed ranking.

**What failed on 26.04?** The [first harness](https://github.com/manncodes/open-skydive/actions/runs/49710692863/job/153130251437) called the model without the interactive controller's validation callback. The parser rejected an incomplete action batch. With the controller's normal streamed generation and retry logic enabled, the next run encountered malformed JSON, then an incomplete batch. It retried against the same frame and returned a valid screenshot request. Neither rejected proposal ran.

The Linux check verifies the observation-to-proposal path. The request asked the agent to describe the screen and finish. Requesting another screenshot left that goal incomplete. No input was dispatched. Full OSWorld task completion and NVIDIA inference on Linux remain untested.

To repeat on Linux, [install the system packages](setup.md#linux). From a clean clone use a separate data directory so the test cannot replace an existing inference backend.

```bash
export XDG_DATA_HOME="$(mktemp -d)"
bash installer/linux.sh --tests-only
.venv/bin/python -m tests.vm_boot
.venv/bin/python -m tests.linux_runtime --model
```

## Run a fresh trial

Complete the [host setup](setup.md) first. Power off the interactive instance after saving anything important outside the guest. Each trial starts its own VM. Use a new run name and a new export directory to avoid overwriting previous results.

### Linux

```bash
run="blue-$(date +%Y%m%d-%H%M%S)"
py=.venv/bin/python
"$py" -B -u -m benchmarks.record "$run" &&
"$py" -B -u -m benchmarks.export "$run" "exports/$run" 119 &&
"$py" -B -m benchmarks --from-export "exports/$run/Decisions.json" --write-csv "exports/$run/metrics.csv"
```

### Windows

```powershell
$py = Join-Path $env:LOCALAPPDATA 'Mage-VL-Cowork\venv\Scripts\python.exe'
$run = 'blue-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
$out = Join-Path 'exports' $run
& $py -B -X utf8 -u -m benchmarks.record $run
if ($LASTEXITCODE) { throw 'Recording failed' }
& $py -B -X utf8 -u -m benchmarks.export $run $out 119
if ($LASTEXITCODE) { throw 'Export failed' }
& $py -B -m benchmarks --from-export "$out\Decisions.json" --write-csv "$out\metrics.csv"
```

[The recorder](../benchmarks/record.py) queues the same prompts in order. It launches a clean offline guest, synchronizes the two clocks and starts a guest-only X11 recording. No input from a person was added to the reference run. It attempts up to 100 decisions across the queue with a 740-second task timeout. The number of prompts reached and the actual action sequence can change across runs. The normal dashboard has no default step limit.

The original experiment ran on an RTX 5070 Ti, Windows x64, 1920 × 1080 Ubuntu, Q5_K_M, BF16 vision, a 16,384-token context, prompt lookup, greedy first attempts and repetition checks off. Q5 was built from the pinned BF16 GGUF with llama.cpp b13327 using six quantization threads. The reference Q5 SHA-256 was `47992b8d8822e924adc9d2378e2e4ba3d8e11ae19ce68d0daf1e9764bdb5e635`. The installer downloads the [published checkpoint](https://huggingface.co/manncodes/Mage-VL-Cowork-GGUF) and verifies this digest. Hardware, scheduling, app state, retries and quantization can affect results.

The raw capture lives in `desktop/trials/<run>` under the [host data directory](setup.md). The exporter checks that the recording covers the decisions, decodes each output, and writes an original-speed MP4, an opening excerpt, a uniformly accelerated copy, timestamps and a detailed JSON trace. Review footage and logs before sharing. Only the numeric CSV is intended for distribution without inspecting free text.

## Shorter functional check

This runs a fresh guest, asks it to open Files and checks the window. Use a unique tag for each invocation.

```bash
.venv/bin/python -m benchmarks.desktop --models Q5 --cases files --record-capture --lookup --tag smoke01
```

```powershell
$py = Join-Path $env:LOCALAPPDATA 'Mage-VL-Cowork\venv\Scripts\python.exe'
& $py -B -X utf8 -m benchmarks.desktop --models Q5 --cases files --record-capture --lookup --tag smoke01
```

Look at `ok` in `desktop\trials\smoke01.jsonl` under the app data directory. A model's self-assessment is separate from this check. Other cases are listed in [the desktop suite](../benchmarks/desktop.py). The [loop suite](../benchmarks/loop.py) exercises failure handling. The [writing suite](../benchmarks/writing.py) uses synthetic inputs.
