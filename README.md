# Open Skydive

A local computer-use agent you can watch, interrupt and debug. It runs [Mage-VL-Cowork](https://huggingface.co/microsoft/Mage-VL-Cowork) on a Windows PC and works inside a disposable Ubuntu VM.

[Install on Windows](docs/setup.md) · [Reproduce the run](docs/experiment.md) · [Take control or resume](docs/controls.md)

## 186 tokens per second. Three seconds for a click.

I watched the agent click LibreOffice Writer twice. By the time it decided to click again, the document had been on screen for about **600 ms**. The screenshot it was working from still showed the file manager.

I pulled the 23 single-click turns from that run. Decoding took **32%** of the time. Processing the prompt took longer. Even doubling decode speed would save only about half a second per click if everything else stayed fixed.

![Turn 5 and a measured breakdown of average single-click latency](docs/click-latency.png)

The run started on a blank desktop with five prompts to organize a photo show. On one RTX 5070 Ti, the agent made **100 decisions and 179 GUI inputs in 8 minutes**. It also used the shell despite GUI-only instructions. Two tasks ended in self-reported success, two were unverified and one hit the recording limit.

### Check the math in seconds

Run this from the clone with Python 3.10+ on any OS. No GPU or dependencies needed.

```sh
python timings.py
```

[Numeric trace](examples/blue-hour.csv) · [Method and limitations](docs/experiment.md) · [Editable timing diagram](docs/click-latency.excalidraw)

## How it works

The browser streams the desktop through noVNC. The model sees a screenshot or command output at each turn. That difference explains how you can see a window open while the model is still deciding to launch it.

![The host controller sends observations to llama.cpp, validates action batches and dispatches them inside the Ubuntu guest.](docs/architecture.png)

[Editable architecture diagram](docs/architecture.excalidraw) · [Agent loop](cowork_agent.py) · [VM driver](desktop_vm.py) · [Run history](cowork_history.py)

## Try it

The tested setup uses Windows 11, an NVIDIA GPU, Windows Hypervisor Platform and [uv](https://docs.astral.sh/uv/). Plan for 60 GB of free space. [Check the prerequisites](docs/setup.md) before the first download.

```powershell
git clone https://github.com/manncodes/open-skydive.git
Set-Location open-skydive
.\Install.cmd
if ($LASTEXITCODE -eq 0) { & '.\Start Open Skydive.cmd' }
```

Start with **Review** to inspect actions before they run. The agent can execute commands inside Ubuntu. The guest starts offline. Resetting it discards guest files. Recorded prompts and screenshots stay on the host by default.

Independent project inspired by [OpenAI's Skydive](https://openai.com/index/meet-skydive/). No affiliation with OpenAI or Microsoft. [Dependencies and credits](docs/setup.md#credits-and-scope).
