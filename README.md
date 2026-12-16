<h1 align="center">Open Skydive</h1>

<p align="center">A local computer-use agent with a live Ubuntu desktop.</p>

<p align="center">
  <a href="#installation">Install</a> ·
  <a href="docs/controls.md">User guide</a> ·
  <a href="https://huggingface.co/collections/manncodes/open-skydive-6b2209f245a46c6bd8ed1a0c">Models</a> ·
  <a href="docs/experiment.md">Benchmarks</a> ·
  <a href="#architecture">Architecture</a>
</p>

Give Open Skydive a task in your browser and watch it use a mouse, keyboard and terminal inside a virtual machine. You can pause, take control or correct the agent mid-task.

[Mage-VL-Cowork](https://huggingface.co/microsoft/Mage-VL-Cowork) runs on your computer. The guest starts offline. You don't need an API key.

## Installation

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Git](https://git-scm.com/downloads). Allow **50 GB of free disk space** for the model, Ubuntu image and setup files.

- **[Windows 11](docs/setup.md#windows)** requires an NVIDIA GPU and Windows Hypervisor Platform.
- **[Ubuntu x86-64](docs/setup.md#linux)** requires QEMU and Tesseract. Inference runs on the CPU by default.

Run these commands in PowerShell or a Linux terminal.

```sh
uv tool install --python 3.12 git+https://github.com/manncodes/open-skydive
open-skydive
```

The first launch asks before downloading the desktop and model. After setup, run `open-skydive` from any folder. [Installation guide](docs/setup.md)

## Your first task

Open [the dashboard](http://127.0.0.1:7861/), choose **Settings → Action pace → Review**, and try this prompt.

> Open Text Editor, type exactly “Hello from Ubuntu” on one line, and leave the document open.

Check the proposed actions before selecting **Run this step**. Press **Esc** twice to stop. Open **Activity** to compare what the model proposed with what actually ran.

**Reset** and **Power off** discard guest files. [Saved runs](docs/controls.md#resume-and-privacy) keep a local history of the task.

## Model weights

Open Skydive installs **Q5** by default. Q4, Q5, Q6 and Q8 are compressed versions of the same model. This compression, called *quantization*, trades numerical precision for lower memory use. The number is roughly how many bits each weight uses. All four share the same vision component for reading screenshots.

[Download the weights](https://huggingface.co/manncodes/Mage-VL-Cowork-GGUF) · [Switch models](docs/setup.md#model-options)

## Performance

### Five desktop tasks

We timed five desktop tasks on a Windows 11 host with an RTX 5070 Ti. Each task started in a fresh Ubuntu guest. Across three runs, **Q5 cut median suite time by 24%** compared with Q8.

| Model | Weight file | Median time for five tasks | Checks passed |
| --- | ---: | ---: | ---: |
| Q5 · default | 3.16 GB | **49.17 s** | 15 / 15 |
| Q8 | 4.69 GB | 64.59 s | 15 / 15 |

This small test cannot establish an accuracy difference. [All four models, tasks and raw results](docs/experiment.md#quantization) · [Linux validation](docs/experiment.md#linux-host-checks)

### Skydive and ChatGPT CUA

[OpenAI](https://openai.com/index/meet-skydive/) tested ChatGPT computer use (CUA) and Skydive on a moving target. We timed 23 single-click turns during [five desktop tasks](docs/experiment.md#blue-hour). The speed ratios are approximate because the workloads and timing methods differ.

| Metric | ChatGPT CUA (Fast) | **Open Skydive Q5** | Skydive Default | Skydive Fastest |
| --- | --- | --- | --- | --- |
| Model | GPT-6.1 Terra | **Mage-VL-Cowork** | GPT-6.1 Terra | GPT-6.1 Terra |
| Mean click latency | 4,656 ms | **3,115 ms** | 276 ms | 178 ms |
| Est. reaction rate | 0.21 Hz | **0.32 Hz** | 3.62 Hz | 5.62 Hz |
| Reaction speed vs. Q5 | 0.67× | **1×** | 11.3× | 17.5× |
| Observed input rate | 0.20 Hz | **0.37 Hz** | 3.50 Hz | 5.37 Hz |
| Screen input | Screenshots | **Screenshots** | Continuous video | Continuous video |
| Inference | Cloud | **Local RTX 5070 Ti** | Cloud | Cloud |
| Works offline | No | **Yes, after setup** | No | No |

**Reaction rate** is the inverse of mean click latency. **Observed input rate** counts actual inputs per second. OpenAI counted target hits. We counted 179 GUI inputs in 483 seconds, including clicks, typing and shortcuts. [Sources and calculations](docs/experiment.md#click-speed-comparison)

## Architecture

The browser streams the desktop continuously. The [agent](open_skydive/agent.py) sees a screenshot or command output at each turn. The [controller](open_skydive/server.py) checks the proposed actions before the [VM driver](open_skydive/vm.py) executes them in Ubuntu.

![The browser, controller, local model, action checks, Ubuntu VM and saved history on the GPU configuration](docs/figures/architecture.png)

[Editable diagrams](docs/figures) · [Development setup](docs/setup.md#from-source) · [Reproduce the benchmarks](docs/experiment.md)

## Acknowledgments

Open Skydive is an independent project inspired by [OpenAI’s Skydive](https://openai.com/index/meet-skydive/). It builds on [Mage](https://github.com/microsoft/Mage), [llama.cpp](https://github.com/ggml-org/llama.cpp) and the [OSWorld](https://github.com/xlang-ai/OSWorld) desktop. [Component credits and licenses](docs/setup.md#credits-and-scope)
