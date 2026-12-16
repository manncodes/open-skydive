# Open Skydive

Watch a local vision model use an Ubuntu desktop. Pause it, take the mouse, or pick up from a saved run. The controller and model run on the host. Clicks, typing and shell commands run in a disposable VM.

[Install](docs/setup.md) · [Controls](docs/controls.md) · [Reproduce results](docs/experiment.md) · [Linux tests](docs/experiment.md#linux-host-checks)

## Quick start

Clone this repo and install [uv](https://docs.astral.sh/uv/). The full setup downloads over 20 GB. For the tables alone, run **`python -m benchmarks`** from the repo root with Python 3.10+.

| Host | Install once | Launch |
| --- | --- | --- |
| [Ubuntu x86-64](docs/setup.md#linux) | `bash installer/linux.sh` | `.venv/bin/python -m open_skydive --open` |
| [Windows 11](docs/setup.md#windows) | `.\Install.cmd` | `.\Start.cmd` |

Linux defaults to CPU inference and uses KVM when available. Linux CUDA is experimental. Windows uses CUDA and WHPX. Start in **Review** mode to check commands. Powering off discards guest files. [Local run history](docs/controls.md) survives the reset.

## Tested configurations

| Host | Unit tests | Runtime evidence |
| --- | ---: | --- |
| Windows 11 | 75 passed | Full Ubuntu desktop, RTX 5070 Ti, Q5 |
| Ubuntu 24.04 | 74 passed, 1 skipped | QEMU, VNC, OCR, Q4 CPU prediction on first attempt |
| Ubuntu 26.04 | 74 passed, 1 skipped | Same checks, Q4 CPU prediction after two retries |

Linux skipped the Windows named-pipe test. The Linux jobs used a QEMU boot screen. The full desktop timings below are from Windows. [Model logs](https://github.com/manncodes/open-skydive/actions/runs/49711299037) · [VM checks](https://github.com/manncodes/open-skydive/actions/runs/49711573343)

## Q5 vs. Q8

Five tasks on an RTX 5070 Ti, each in a fresh Ubuntu guest. Q5 finished the suite **24% sooner** than Q8 at the median. Both passed all 15 checks.

| Weights | Complete suites | Median suite time | Checks passed |
| --- | ---: | ---: | ---: |
| Q4_K_M | 1 | 44.77 s | 4 / 5 |
| **Q5_K_M** | **3** | **49.17 s** | **15 / 15** |
| Q6_K | 1 | 67.53 s | 5 / 5 |
| Q8_0 | 3 | 64.59 s | 15 / 15 |

Q4's editor check was inconclusive. Two isolated retests passed after the checker was updated. These samples are too small to establish an accuracy difference. [Tasks and raw measurements](docs/experiment.md#quantization)

## Why did it click twice?

In a separate run I watched the agent launch Writer twice. The blank document was already on my screen. The model was still looking at a screenshot of Files.

![Turn 5, from the stale screenshot to the repeated launch, and mean latency across 23 single-click turns](docs/figures/click-latency.png)

Across the 23 single-click turns, the model decoded **186 tokens/s**. Generating tokens took 32% of the time. Processing the prompt took 43%. Doubling only decode speed would save about half a second per click.

| Blue Hour session | Result |
| --- | ---: |
| Five prompts, one desktop | 482.97 s |
| Model decisions | 100 · 0.207 Hz |
| GUI inputs | 179 · 0.371 Hz |
| Single-click latency | 3.115 s mean · 3.297 s median |

Two tasks ended in self-reported success, two were unverified and the last hit the recording limit. The agent used the shell despite GUI-only instructions. [Method and trace](docs/experiment.md)

## How it works

![Browser, Python agent loop, local inference, QEMU desktop and saved history](docs/figures/architecture.png)

[Agent loop](open_skydive/agent.py) · [VM driver](open_skydive/vm.py) · [Run history](open_skydive/history.py) · [Editable diagrams](docs/figures)

An independent project inspired by [OpenAI’s Skydive](https://openai.com/index/meet-skydive/) and built on [Mage-VL-Cowork](https://huggingface.co/microsoft/Mage-VL-Cowork). No affiliation with either company. [Credits and dependencies](docs/setup.md#credits-and-scope).
