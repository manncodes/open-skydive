# Installation

Open Skydive runs on x86-64 Windows and Ubuntu. Use a host with a browser, **50 GB of free disk** and enough memory for a 5 GiB guest alongside the model and host OS. The virtual machine uses four virtual CPUs. The default setup downloads roughly 18 GB, including the compressed Ubuntu disk. Extra checkpoints need another 11 GB.

## Prerequisites

### Windows

Use Windows 11 with virtualization enabled, **Windows Hypervisor Platform** turned on and an NVIDIA driver compatible with CUDA 13.5. Restart if Windows requests it. The reference machine used an RTX 5070 Ti with 16 GB VRAM. Setup leaves Windows features and drivers unchanged.

Install [Git](https://git-scm.com/downloads/win) and [uv](https://docs.astral.sh/uv/getting-started/installation/). Open a new PowerShell window and continue to [Install and launch](#install-and-launch).

### Linux

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and the Ubuntu packages below.

```bash
sudo apt update
sudo apt install git curl qemu-system-x86 qemu-utils tesseract-ocr tesseract-ocr-eng
```

The model runs on the CPU by default. The VM uses KVM when your user can access `/dev/kvm` and software emulation otherwise. [Linux test coverage](experiment.md#linux-host-checks) includes one CPU prediction on Ubuntu 24.04 and 26.04. Full desktop timings are from Windows.

## Install and launch

Run the same two commands on either host. uv creates an isolated Python 3.12 environment.

```sh
uv tool install --python 3.12 git+https://github.com/manncodes/open-skydive
open-skydive
```

The first launch shows the data directory and asks before downloading the desktop. Choose **y** to continue. Keep the terminal open. Later launches reuse the installed files. You can run `open-skydive setup` separately to install without starting the VM or waiting for a prompt.

If the shell cannot find `open-skydive`, run `uv tool update-shell` and reopen your terminal. Use `open-skydive --no-browser` to start without opening a tab.

## First run

1. Wait for Ubuntu in [the dashboard](http://127.0.0.1:7861/). Select **Settings → Action pace → Review**.
2. Try [the first task](../README.md#your-first-task). Check the whole batch before approving it. The agent can run shell commands with guest administrator privileges. Avoid sensitive information and accounts.
3. Press **Esc** twice to stop a task. Closing the tab leaves the service running. **Reset desktop** and **Power off** discard guest files. [History and controls](controls.md)

### Where files live

| Host | Per-user data directory |
| --- | --- |
| Windows | `%LOCALAPPDATA%\Mage-VL-Cowork` |
| Linux | `${XDG_DATA_HOME:-$HOME/.local/share}/open-skydive` |

The launcher shares model files, settings and run history with source installations. On Linux use the same `XDG_DATA_HOME` for setup and launch. If startup fails, check `desktop/vm.log` for QEMU errors and `desktop/cuda.log` for model errors, including CPU runs.

## Model options

The installer fetches [two pinned GGUF files](https://huggingface.co/manncodes/Mage-VL-Cowork-GGUF/tree/814468ca7f5cfa27c6969a30e3a58c2a4f9de23f) and verifies their SHA-256 digests. The 3.16 GB language model generates actions. The 0.66 GB vision projector lets it read screenshots.

| Language weights | File size | Included |
| --- | ---: | --- |
| Q4_K_M | 2.72 GB | Optional |
| Q5_K_M | 3.16 GB | Default |
| Q6_K | 3.63 GB | Optional |
| Q8_0 | 4.69 GB | Optional |

These are different quantizations of the same weights. The number approximates the bits used per weight. File size excludes the shared projector, runtime memory and context cache. [Benchmark results](experiment.md#quantization)

To add all three optional checkpoints, power off the desktop first. After restarting, choose **Settings → Model** between tasks.

```sh
open-skydive setup --extra-quants
open-skydive
```

**Experimental Linux CUDA.** With a compatible NVIDIA driver, run `open-skydive setup --backend cuda` before launching. The Linux build targets CUDA 12.8. Include `--backend cuda` when adding checkpoints to keep CUDA active. An explicit Linux setup without that option selects the CPU build.

## From source

Use a checkout for development, tests and [benchmarks](experiment.md). To recalculate the published tables alone, run `python -m benchmarks` in the checkout with Python 3.10 or newer. No model, VM or third-party dependencies are required for that command.

```sh
git clone https://github.com/manncodes/open-skydive.git
cd open-skydive
```

| Host | Install and test | Launch |
| --- | --- | --- |
| Windows | `.\Install.cmd` | `.\Start.cmd` |
| Linux | `bash installer/linux.sh` | `.venv/bin/python -m open_skydive --open` |

Both setup scripts accept `--tests-only` to fetch just the agent and processor assets or `--extra-quants` for all checkpoints. Windows uses the environment under `%LOCALAPPDATA%\Mage-VL-Cowork\venv`. Linux uses `.venv` in the checkout. The [Linux checks](experiment.md#linux-host-checks) exercise QEMU, OCR and inference separately.

## Credits and scope

Open Skydive is independent of OpenAI and Microsoft. The pinned components are fetched on the user's computer. Their licenses and terms apply. The app imports downloaded Python code. Inspect the [asset manifest](../installer/assets.lock.json) and installer before running in a sensitive environment.

| Component | Upstream |
| --- | --- |
| Agent and processor | [Microsoft Mage](https://github.com/microsoft/Mage/tree/ebe8581c2b28581ee204e94685b23dc5f65b3437/mage_vl_cowork/osworld_eval) and [Mage-VL-Cowork](https://huggingface.co/microsoft/Mage-VL-Cowork/tree/6fbe7f91da477c1c73790dbb1f08d001b8626be1) |
| Checkpoints | [Open Skydive weights and checksums](https://huggingface.co/manncodes/Mage-VL-Cowork-GGUF) · [Rebuild instructions](https://huggingface.co/manncodes/Mage-VL-Cowork-GGUF#rebuild-q5-or-q6) |
| Inference | [Upstream GGUF conversion](https://huggingface.co/ggml-org/Mage-VL-Cowork-GGUF/tree/bd54c175044fb33eeb70fbb58242233c61f6a390) and [llama.cpp b13327](https://github.com/ggml-org/llama.cpp/releases/tag/b13327) |
| Virtual desktop | [OSWorld Ubuntu guest](https://huggingface.co/datasets/xlangai/ubuntu_osworld), [QEMU](https://www.qemu.org/), [Windows build](https://qemu.weilnetz.de/w64/), [7-Zip](https://www.7-zip.org/) |
| Display and text | [noVNC](https://github.com/novnc/noVNC), [Whisper tiny.en](https://huggingface.co/Systran/faster-whisper-tiny.en), [Tesseract](https://github.com/tesseract-ocr/tesseract) or Windows OCR |
