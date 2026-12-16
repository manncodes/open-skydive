# Setup and dependencies

## Run it on Windows

The tested setup uses Windows 11 x64, Windows Hypervisor Platform (WHPX), hardware virtualization, an RTX 5070 Ti with 16 GB VRAM and an NVIDIA driver compatible with the CUDA 13.5 build of llama.cpp. The guest uses four virtual CPUs and 5 GiB of RAM. Allow about **60 GB free** on the local app data drive for installation, including the compressed image and the quantization source. This is a planning estimate.

1. Install Git and [uv](https://docs.astral.sh/uv/). Check that **Windows Hypervisor Platform** is enabled under Windows Features. Restart if Windows requests it. The installer leaves Windows features and drivers alone.
2. Open PowerShell and run the following. The first install downloads over 20 GB, creates a Python 3.12 environment under `%LOCALAPPDATA%\Mage-VL-Cowork`, builds Q5 from BF16 and runs the tests. Close any older instance before installing.

```powershell
git clone https://github.com/manncodes/open-skydive.git
Set-Location open-skydive
.\Install.cmd
if ($LASTEXITCODE -eq 0) { & '.\Start Open Skydive.cmd' }
```

3. Wait for [the local dashboard](http://127.0.0.1:7861/) to show Ubuntu. Keep the launcher console open. Try **Open Text Editor. Type exactly "Hello from Ubuntu". Leave the document unsaved.** Use the **Review** pace to inspect action batches before they run.
4. Press **Esc twice** to stop a task. **Power off** stops the model and VM. **Reset** and **Power off** both discard changes inside Ubuntu. Closing the browser leaves the service running.

For the unit tests alone, run `.\Install.cmd --tests-only` after cloning. This downloads Python dependencies, Microsoft's agent modules and processor assets. It skips the VM, inference weights, speech model and CUDA runtime. Run the full installer later to use the desktop. Add `--extra-quants` to a full install for Q4 and Q8.

### What runs where

* **Windows** serves the page over loopback. The speech button uses local Whisper dictation. The viewer follows the guest through noVNC. The model receives discrete observations, even when the live display looks fluid.
* **The local model** uses [Mage-VL-Cowork](https://huggingface.co/microsoft/Mage-VL-Cowork) with Q5_K_M weights, a BF16 vision projector and [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13327). The interactive context is 32K. The recorded experiment used 16K.
* **Ubuntu** runs the GUI and shell calls inside QEMU. The guest starts offline on a new install. Internet access is optional and the setting persists. The agent can run arbitrary guest commands, including commands with guest administrator privileges. Keep secrets and personal accounts out of the VM. Use Review and a finite step limit for unfamiliar tasks.
* **History** stores prompts, summaries and guest screenshots locally by default. Change this in Settings. Resuming uses selected history and the current desktop. It does not restore a disk snapshot. [More on intervention and retention](controls.md).

### Troubleshooting

If Ubuntu fails to start, check WHPX and `desktop\vm.log` under the app data directory. For a model startup error, check the NVIDIA driver, available VRAM and `desktop\cuda.log`. If the web page only shows startup help, launch the CMD file and open the loopback URL. A failed download can be retried by running the installer again. Verified files are reused.

## Credits and scope

This is an independent experiment inspired by [OpenAI's Skydive](https://openai.com/index/meet-skydive/). It uses a different model and control loop. There is no affiliation with OpenAI or Microsoft.

The installer downloads [Microsoft's hybrid agent](https://github.com/microsoft/Mage/tree/ebe8581c2b28581ee204e94685b23dc5f65b3437/mage_vl_cowork/osworld_eval), [processor files](https://huggingface.co/microsoft/Mage-VL-Cowork/tree/6fbe7f91da477c1c73790dbb1f08d001b8626be1), [GGUF assets](https://huggingface.co/ggml-org/Mage-VL-Cowork-GGUF/tree/bd54c175044fb33eeb70fbb58242233c61f6a390), the [OSWorld guest](https://huggingface.co/datasets/xlangai/ubuntu_osworld), [QEMU](https://qemu.weilnetz.de/w64/), [7-Zip](https://www.7-zip.org/), [noVNC](https://github.com/novnc/noVNC) and [Whisper tiny.en](https://huggingface.co/Systran/faster-whisper-tiny.en). These projects retain their own licenses and terms. The installer verifies pinned assets before use. Review the Python code it downloads before running in sensitive environments.
