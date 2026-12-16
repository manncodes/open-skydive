# Installation

Choose [Linux](#linux) or [Windows](#windows). Both paths use Python 3.12, a local llama.cpp server, a BF16 vision projector and Q5_K_M language weights built from the pinned BF16 source. The dashboard binds to [127.0.0.1:7861](http://127.0.0.1:7861/).

| What you want to run | Requirements |
| --- | --- |
| Recalculate the published tables | Any OS, Python 3.10+, `python -m benchmarks` |
| Unit tests | Git, [uv](https://docs.astral.sh/uv/), curl, internet for first setup |
| Full interactive desktop | x86-64, 4 guest vCPUs, 5 GiB guest RAM plus host and model memory, roughly 60 GB free disk during installation |

The full installation downloads over 20 GB. Close existing instances before rerunning it. Verified files are reused. No cloud inference key is needed.

## Linux

On Ubuntu x86-64 install the system packages and [uv](https://docs.astral.sh/uv/). QEMU uses KVM when your user can access `/dev/kvm`. Software emulation is slower.

```bash
sudo apt-get update
sudo apt-get install -y git curl qemu-system-x86 qemu-utils tesseract-ocr tesseract-ocr-eng
git clone https://github.com/manncodes/open-skydive.git
cd open-skydive
bash installer/linux.sh
.venv/bin/python -m open_skydive --open
```

* **CPU** is the default. Inference can take much longer than the GPU measurements in the README.
* **NVIDIA** is optional. Use `bash installer/linux.sh --backend cuda` with a driver compatible with CUDA 12.8. This backend is experimental. The CPU and CUDA distributions are separate. The installer selects the active distribution.
* **Tests only** use `bash installer/linux.sh --tests-only`. With the system packages installed, `.venv/bin/python -m tests.linux_runtime` also starts a diskless QEMU instance, captures its VGA output through QMP, runs OCR and checks the CPU llama.cpp executable. Add `--model` for one Q4 prediction on that frame. This downloads about 3.4 GB. Run the smoke test in a separate data directory to leave an existing CUDA setup alone.

The virtual environment is `.venv/` in the clone. Assets and history are under `${XDG_DATA_HOME:-$HOME/.local/share}/open-skydive`. Choose the same data directory when installing and running. Run `.venv/bin/python -m tests.vm_boot` to test the launch settings with a temporary 32 MiB disk, VNC and direct screen capture. The host needs a graphical browser to use the dashboard. A physical display is unnecessary for the VM.

## Windows

The original desktop run used Windows 11 x64 and an RTX 5070 Ti with 16 GB VRAM. Install Git and [uv](https://docs.astral.sh/uv/). Enable hardware virtualization and **Windows Hypervisor Platform** (WHPX). Restart if Windows requests it. The CUDA 13.5 build needs a compatible NVIDIA driver. The installer leaves drivers and Windows features unchanged.

```powershell
git clone https://github.com/manncodes/open-skydive.git
Set-Location open-skydive
.\Install.cmd
if ($LASTEXITCODE -eq 0) { .\Start.cmd }
```

For tests alone, run `.\Install.cmd --tests-only`. The existing per-user data path `%LOCALAPPDATA%\Mage-VL-Cowork` is preserved for earlier installations. That directory contains the Python environment, model and guest disk.

## First run

1. Wait for the [dashboard](http://127.0.0.1:7861/) to show Ubuntu. Keep the launcher running.
2. Select **Review** and give the agent a short instruction. For example, **Open Text Editor and type exactly "Hello from Ubuntu". Leave it unsaved.**
3. Inspect each proposed batch. The agent can run shell commands with guest administrator privileges. New installations start offline. Avoid sensitive information and accounts.
4. Press **Esc twice** to stop a task. Reset and Power off both discard changes to the guest disk. Closing the browser leaves the service running. [History and controls](controls.md)

For Q4 and Q8 comparisons, add `--extra-quants` to either full installation command. If startup fails, check `desktop/vm.log` for QEMU errors and `desktop/cuda.log` for model errors under the data directory. The same log name is used on CPU.

## Credits and scope

Open Skydive is independent of OpenAI and Microsoft. The pinned components are fetched on the user's computer. Their licenses and terms apply. The app imports downloaded Python code. Inspect the [asset manifest](../installer/assets.lock.json) and installer before running in a sensitive environment.

| Component | Upstream |
| --- | --- |
| Agent and processor | [Microsoft Mage](https://github.com/microsoft/Mage/tree/ebe8581c2b28581ee204e94685b23dc5f65b3437/mage_vl_cowork/osworld_eval) and [Mage-VL-Cowork](https://huggingface.co/microsoft/Mage-VL-Cowork/tree/6fbe7f91da477c1c73790dbb1f08d001b8626be1) |
| Inference | [GGUF assets](https://huggingface.co/ggml-org/Mage-VL-Cowork-GGUF/tree/bd54c175044fb33eeb70fbb58242233c61f6a390) and [llama.cpp b13327](https://github.com/ggml-org/llama.cpp/releases/tag/b13327) |
| Virtual desktop | [OSWorld Ubuntu guest](https://huggingface.co/datasets/xlangai/ubuntu_osworld), [QEMU](https://www.qemu.org/), [Windows build](https://qemu.weilnetz.de/w64/), [7-Zip](https://www.7-zip.org/) |
| Display and text | [noVNC](https://github.com/novnc/noVNC), [Whisper tiny.en](https://huggingface.co/Systran/faster-whisper-tiny.en), [Tesseract](https://github.com/tesseract-ocr/tesseract) or Windows OCR |
