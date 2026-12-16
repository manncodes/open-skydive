# Using the desktop

Run [`open-skydive`](setup.md) and open the [dashboard](http://127.0.0.1:7861/). The browser shows the Ubuntu guest. The agent can use a mouse, keyboard and guest shell. Use **Review** for the first run.

| Control | Effect |
| --- | --- |
| Enter / Shift+Enter | Submit an instruction / add a line |
| New instruction during a task | Steer the agent and invalidate the previous prediction |
| Pause / Resume | Hold future actions / observe the guest again |
| Take control | Pause the agent and route mouse and keyboard input to Ubuntu |
| Ctrl+Space | Release direct control and focus the prompt, or fold a focused prompt |
| Esc twice within a second | Cancel the task. An in-flight command may still finish. |
| Reset desktop / Power off | Discard changes to the guest disk. Power off also stops inference. |

## Run settings

* **Review** shows the batch before it runs. Inspect the whole batch. A single proposal can include several commands. Screenshot requests and completion reports proceed automatically.
* **Fast** shortens the delay after input. **Follow along** previews pointer targets. Zoom follows the first target of a step.
* **Microphone** pauses work for local English dictation. Tap again to finish, edit the transcript and press Enter to send it. This is turn-based dictation.
* **Step limit** defaults to unlimited. Use a positive integer to bound the run. Repetition checks are off by default. Turn them on to catch duplicate writes, repeated actions and some repetitive text.
* **Internet** starts off on new installations. Enabling it gives guest apps and commands network access. The setting persists. Host file and clipboard sharing stay disabled. A guest administrator can change guest network rules.
* **Model** switches between [installed versions of the model](setup.md#model-options) without resetting Ubuntu. Q5 is the default. After installing the optional weights, you can select Q4, Q6 or Q8 between tasks.

## Understand a result

Open **Activity → Saved runs**. A decision shows what the agent proposed. Execution events show which calls actually ran. A zero exit code alone cannot confirm the result. **Agent reported success** is the model's assessment. **Result unverified** can appear if it declares success after a failed action. Check the desktop and any output files yourself.

The controller can retry malformed proposals on the same observation, up to three generations in total. A failed action skips the rest of its batch. For reading tasks, OCR can retain short excerpts from the foreground guest browser using Windows OCR or Tesseract. Check copied text and numbers.

## Resume and privacy

**Resume run** starts a continuation using selected history and the current guest. It reads a fresh observation and up to five recent action summaries. It never restores an earlier disk state or automatically replays commands or approvals. Inspect the live desktop first.

Settings → Local run history offers **Steps + images**, **Steps**, or **Off**. Saved tasks can include prompts, corrections, summaries, screenshots and private text. The recorder defaults to images and retains up to 30 runs or 256 MB. Disabling recording leaves saved runs intact. Use **Delete run** to remove a specific entry.

The archive is under `desktop/trajectories` in the [host data directory](setup.md). Run `python -m open_skydive.history --list` with the installed Python environment to list saved tasks, or pass `--run ID` for the timeline.
