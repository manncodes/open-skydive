"""Microsoft MAGEHybridAgent for a single interactive OSWorld VM."""

import os
import sys
import time
import secrets
import subprocess
import threading
import logging
import json
import re
import requests
from open_skydive.grammar import GUI_GRAMMAR, BASH_GRAMMAR, FRESH_GUI, FRESH_FILE
from open_skydive.context import Context, settle, editor_feedback
from open_skydive.runtime import HOME, DESK, HIDDEN, WINDOWS, llama
from open_skydive.vm import free_port, local_session
from open_skydive.quality import (
    LITERAL,
    WRITING,
    REPETITION,
    capability_list,
    changed_file,
    desktop_files,
    editor_command,
    editor_showing,
    guided_task,
    open_request,
    repeated_text,
    text_matches,
    verified_list,
)

os.environ.update(
    HF_HOME=str(HOME / "hf"),
    HF_HUB_OFFLINE="1",
    TOKENIZERS_PARALLELISM="false",
    OPENAI_API_KEY="EMPTY",
    NO_PROXY="127.0.0.1,localhost",
    SGLANG_BASE_URL="http://127.0.0.1:30001",
)
sys.path.insert(0, str(DESK / "osworld_eval"))
from mm_agents.mage_hybrid_agent import (
    MAGEHybridAgent,
    _extract_hybrid_tool_calls,
    _render_prompt_with_processor,
    _extract_image_base64_list,
)

logging.getLogger("desktopenv.mage_gui_agent").disabled = True
LOOKUP = (
    "--spec-type",
    "ngram-simple",
    "--spec-ngram-simple-size-n",
    "4",
    "--spec-ngram-simple-size-m",
    "12",
)
FORMATS = {"Q8": "Q8_0", "Q4": "Q4_K_M", "Q5": "Q5_K_M", "Q6": "Q6_K", "BF16": "BF16"}


def weights(quant):
    return DESK / f"Mage-VL-Cowork-{FORMATS[quant]}.gguf"


def interactive_engine(official=False, quant=None):
    if official:
        return Engine(True)
    if quant is None:
        quant = "Q5" if weights("Q5").is_file() else "Q8"
    return Engine(quant=quant, cuda_options=LOOKUP, record_capture=True)


def load_processor():
    from transformers import AutoProcessor
    from mm_agents import mage_hybrid_agent as microsoft

    folder = str(HOME / "model")
    if folder not in microsoft._PROCESSOR_CACHE:
        microsoft._PROCESSOR_CACHE[folder] = AutoProcessor.from_pretrained(
            folder, trust_remote_code=True, local_files_only=True, fix_mistral_regex=False
        )


class Engine:
    def __init__(
        self,
        official=False,
        quant="Q8",
        *,
        cuda_options=(),
        vision="BF16",
        record_capture=False,
        context_size=None,
        log_path=None,
        gpu_layers="all",
    ):
        self.context_size = context_size
        self.cpu = (
            not WINDOWS
            and (DESK / "llama/backend").is_file()
            and (DESK / "llama/backend").read_text().strip() == "cpu"
        )
        self.gpu_layers = "0" if self.cpu else str(gpu_layers)
        self.log_path = log_path or DESK / "cuda.log"
        self.official = official
        self.cuda_options = tuple(cuda_options)
        self.vision = vision
        self.record_capture = record_capture
        self.quant = "BF16" if official else quant
        self.name = "SGLang · BF16" if official else ("CPU · " if self.cpu else "CUDA · ") + quant
        self.ready = False
        self.status = "Loading model"
        self.error = ""
        self.child = None
        self.http = local_session()
        self.done = threading.Event()
        self.key = secrets.token_hex(24)
        self.url = os.environ["SGLANG_BASE_URL"] if official else f"http://127.0.0.1:{free_port()}"

    def start(self):
        try:
            if not self.official:
                model = weights(self.quant).name
                projector = {
                    "BF16": "mmproj-Mage-VL-Cowork-BF16.gguf",
                    "Q8": "mmproj-Mage-VL-Cowork-Q8_0.gguf",
                }[self.vision]
                if not all((DESK / name).exists() for name in (model, projector)):
                    raise RuntimeError("Fast model files are missing or still downloading.")
                ctx = str(self.context_size or (16384 if self.quant == "BF16" else 32768))
                args = [
                    str(llama("llama-server")),
                    "-m",
                    model,
                    "--mmproj",
                    projector,
                    "-ngl",
                    self.gpu_layers,
                    "-fa",
                    "on",
                    "-np",
                    "1",
                    "-c",
                    ctx,
                    "--cache-ram",
                    "512",
                    "--no-webui",
                    "--offline",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    self.url.split(":")[-1],
                    "--api-key",
                    self.key,
                    "--alias",
                    "Mage-VL-Cowork",
                    *self.cuda_options,
                ]
                if self.cpu:
                    args += ["--no-mmproj-offload"]
                with self.log_path.open("wb") as log:
                    self.child = subprocess.Popen(
                        args, cwd=DESK, stdout=log, stderr=log, creationflags=HIDDEN
                    )
                self.http.headers["Authorization"] = "Bearer " + self.key
            deadline = time.monotonic() + (1800 if self.official else 120)
            while time.monotonic() < deadline and not self.done.is_set():
                if self.child and self.child.poll() is not None:
                    raise RuntimeError("Inference engine stopped. Check desktop/cuda.log.")
                try:
                    if self.http.get(self.url + "/health", timeout=(0.25, 2)).status_code == 200:
                        if not self.official:
                            res = self.http.get(self.url + "/props", timeout=5)
                            res.raise_for_status()
                            props = res.json()
                            self.marker = props["media_marker"]
                            if not props["modalities"]["vision"]:
                                raise RuntimeError("Image encoder is missing.")
                        load_processor()
                        self.ready = True
                        self.status = "Ready"
                        return
                except (requests.ConnectionError, requests.Timeout):
                    pass
                self.done.wait(1 if self.official else 0.25)
            if not self.done.is_set():
                raise RuntimeError("Model startup timed out.")
        except Exception as e:
            self.error = str(e)
            self.status = "Model error"
            logging.exception("Startup")

    def close(self):
        self.done.set()
        self.ready = False
        if self.child and self.child.poll() is None:
            self.child.terminate()
            self.child.wait(timeout=8)
        if self.official:
            subprocess.run(
                [
                    "wsl.exe",
                    "-d",
                    "MageRuntime",
                    "-u",
                    "root",
                    "--",
                    "docker",
                    "stop",
                    "--time",
                    "4",
                    "mage-vl-cowork",
                ],
                timeout=30,
                creationflags=HIDDEN,
            )


class RejectedPrediction(Exception):
    """A complete new prediction is required before dispatch."""


class InvalidBatch(RejectedPrediction):
    """Format error before dispatch. No action in this proposal has run."""


def repeating_in_progress(body, task):
    """Check just the unfinished text or command, never the protocol around it."""
    _, tag, call = body.rpartition("<tool_call>")
    if not tag or "</tool_call>" in call:
        return False
    # JSON strings can still be open while streaming. Only check one field.
    # _drive checks the complete, decoded batch before any action runs.
    field = re.search(r'"(?:text|command)"\s*:\s*"((?:[^"\\]|\\.)*)', call)
    return bool(field and repeated_text(field[1], task))


def batch_error(answer):
    """Diagnose malformed calls without logging their contents or salvaging a subset."""
    count = answer.count("<tool_call>")
    if count != answer.count("</tool_call>"):
        return "Incomplete tool instructions (unclosed or unmatched tag)"
    if count > 15:
        return "Too many actions in one batch"
    if not count and ("<tool_call" in answer or "</tool_call" in answer):
        return "Malformed tool tags"
    for i, part in enumerate(answer.split("<tool_call>")[1:], 1):
        raw, sep, tail = part.partition("</tool_call>")
        if not sep:
            return f"Unclosed action {i}"
        if tail.strip():
            return f"Unexpected text after action {i} of {count}"
        try:
            obj = json.loads(raw.strip())
        except json.JSONDecodeError as e:
            return f"Invalid JSON in action {i} of {count} at character {e.pos + 1} ({e.msg})"
        if not isinstance(obj, dict) or not isinstance(obj.get("arguments"), dict):
            return f"Invalid arguments in action {i} of {count}"


def gui_retry_prefix(reply):
    """Keep context up to the first GUI call, discarding the entire proposed batch."""
    if reply.count("</think>") != 1:
        return None
    _, end, answer = reply.rpartition("</think>")
    lead, sep, rest = answer.partition("<tool_call>")
    if not (end and sep and lead.strip().startswith("Action:")):
        return None
    pieces = rest.split("<tool_call>")
    if len(pieces) > 6 or not all(
        re.match(r'\s*\{\s*"name"\s*:\s*"computer_use\b', s) for s in pieces
    ):
        return None
    if re.search(r'"name"\s*:\s*"bash\b|"command"\s*:', rest):
        return None
    return reply[: len(reply) - len(answer)] + lead + sep + "\n"


def repair_format(reply):
    if reply.count("</think>") != 1:
        return None, None
    prefix = gui_retry_prefix(reply)
    if prefix:
        return prefix, GUI_GRAMMAR
    _, end, answer = reply.rpartition("</think>")
    lead, sep, rest = answer.partition("<tool_call>")
    if (
        end
        and sep
        and lead.strip().startswith("Action:")
        and "<tool_call>" not in rest
        and re.match(r'\s*\{\s*"name"\s*:\s*"bash"', rest)
        and not re.search(r'"(?:name|action)"\s*:', rest.split('"bash"', 1)[1])
    ):
        return reply[: len(reply) - len(answer)] + lead + sep + "\n", BASH_GRAMMAR
    return None, None


class CoworkAgent(MAGEHybridAgent):
    resume_background = ""

    def _instruction_context(self, instruction, previous_actions, *, tool):
        if self.resume_background:
            previous_actions = self.resume_background + "\nCurrent run:\n" + previous_actions
        return super()._instruction_context(instruction, previous_actions, tool=tool)

    def predict(self, instruction, obs):
        # Keep the model's rolling context separate from the full timeline on disk.
        # Drop old image buffers after the last turn that could include them.
        result = super().predict(instruction, obs)
        n = len(self.responses)
        if n > self.history_n:
            self.step_inputs[n - self.history_n - 1] = {}
        if n >= 48:
            for sequence in (
                self.step_inputs,
                self.responses,
                self.action_summaries,
                self.actions,
                self.tool_names,
            ):
                del sequence[:16]
        return result


class NativeAgent(CoworkAgent):
    """Local llama.cpp transport for the hybrid agent."""

    validate = None
    trace = None
    task = ""
    repetition_checks = False

    def predict(self, instruction, obs):
        if not self.validate:
            return super().predict(instruction, obs)
        # Microsoft consumes pending shell output when constructing a turn.
        # Retain it for one local retry. Never re-run the command that produced it.
        shell_output = self._pending_bash_output if self._has_pending_bash_output else None
        previous_count = len(self.responses)
        # At most two normal generations plus one constrained replacement,
        # even if only the second answer has a recognizable tool family.
        self.allow_repair = True
        self.gui_seen = False
        for attempt in range(3):
            self.validate()
            self.fresh_format = attempt == 2
            try:
                return super().predict(instruction, obs)
            except InvalidBatch as exc:
                if (
                    attempt == 2
                    or (attempt and not self.allow_repair)
                    or len(self.responses) != previous_count
                ):
                    raise
                if shell_output is not None:
                    self.record_bash_output(shell_output)
                if self.trace:
                    self.trace(
                        "retry",
                        f"{exc}. Nothing ran. Retrying this step with the same observation.",
                    )
                if not attempt:
                    instruction += (
                        "\nYour last proposed batch was invalid and did not run. "
                        "Use the current observation. Give one complete tool call with valid JSON. "
                        "Keep previous successful actions intact."
                    )

    def _make_current_step_input(self, obs):
        if not self.responses and obs.get("desktop_directory"):
            return {"kind": "bash", "data": obs["desktop_directory"]}
        return super()._make_current_step_input(obs)

    def parse_response(self, response, *args, **kwargs):
        # Never execute examples from planning or a valid subset of a broken batch.
        if response.count("</think>") > 1:
            raise InvalidBatch("Multiple answers in a single turn")
        answer = response.rsplit("</think>", 1)[-1]
        reason = batch_error(answer)
        if reason:
            raise InvalidBatch(reason)
        calls = _extract_hybrid_tool_calls(answer)
        if answer.count("<tool_call>") != answer.count("</tool_call>") or (
            answer.count("<tool_call>") and answer.count("<tool_call>") != len(calls)
        ):
            raise InvalidBatch("Incomplete tool instructions")
        if not calls or len({str(c.get("name")) for c in calls}) != 1:
            raise InvalidBatch("Missing actions or mixed tools")
        if any(not isinstance(c.get("arguments"), dict) for c in calls):
            raise InvalidBatch("Invalid tool arguments")
        if not answer.count("<tool_call>"):
            # The upstream parser also accepts bare JSON lines. Do not let it
            # execute valid lines from an otherwise broken response.
            try:
                single = json.loads(answer.strip())
            except ValueError:
                raise InvalidBatch("Missing tool tags") from None
            if calls != [single]:
                raise InvalidBatch("Ambiguous tool batch")
        result = super().parse_response(answer, *args, **kwargs)
        if not result[1] or len(result[1]) != len(calls):
            raise InvalidBatch("Incomplete action batch")
        if any(a in ("DONE", "FAIL") for a in result[1]) and len(result[1]) > 1:
            raise InvalidBatch("Actions mixed with a completion report")
        return result

    def _instruction_context(self, instruction, previous_actions, *, tool):
        # On the first image, record the observation the driver already took.
        # Preserve it on cached turns until Microsoft folds the first step.
        if self.engine.record_capture and previous_actions == "None" and tool == "computer_use":
            previous_actions = "Step 1: Take a screenshot of the current desktop."
        return super()._instruction_context(instruction, previous_actions, tool=tool)

    def streamed_completion(self, data):
        """Keep partial predictions private. Closing the HTTP stream cancels stale work."""
        parts = []
        data["stream"] = True
        with self.engine.http.post(
            self.engine.url + "/completion",
            json=data,
            stream=True,
            timeout=150,
            allow_redirects=False,
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines(chunk_size=1024):
                self.validate()
                if not line.startswith(b"data:"):
                    continue
                payload = line[5:].strip()
                if payload == b"[DONE]":
                    break
                event = json.loads(payload)
                if "error" in event:
                    raise RuntimeError("Inference stream failed.")
                parts.append(event.get("content", ""))
                if (
                    self.repetition_checks
                    and self.task
                    and len(parts) % 48 == 0
                    and len(parts) >= 96
                ):
                    body = "".join(parts).rsplit("</think>", 1)[-1]
                    if repeating_in_progress(body, self.task):
                        raise RejectedPrediction("Repeated lines in the generated text or command")
                if event.get("stop"):
                    self.engine.timings = event.get("timings", {})
                    if (
                        event.get("stop_type") == "limit"
                        or event.get("stopped_limit")
                        or event.get("truncated")
                    ):
                        raise InvalidBatch("Output cut off at the token limit")
                    return "".join(parts)
        raise RuntimeError("Incomplete inference stream. No partial action was executed.")

    def call_llm(self, payload, model):
        messages = payload["messages"]
        prompt = _render_prompt_with_processor(
            messages,
            processor_model_name=self.processor_model_name,
            enable_thinking=self.enable_thinking,
        )
        images = _extract_image_base64_list(messages)
        marker = "<|vision_start|><|image_pad|><|vision_end|>"
        prompt = prompt.replace(marker, self.engine.marker)
        if prompt.count(self.engine.marker) != len(images):
            raise ValueError("Invalid image placeholder.")
        data = dict(
            prompt={"prompt_string": prompt, "multimodal_data": images} if images else prompt,
            n_predict=self.max_tokens,
            temperature=self.temperature,
            top_p=self.top_p,
            cache_prompt=True,
            stop=["<|im_end|>"],
            stream=False,
        )
        if self.validate:
            self.validate()
            if getattr(self, "fresh_format", False):
                # A whole new answer. No prefix, text or commands from the
                # invalid answers are submitted for this generation.
                files = not self.gui_seen and re.search(
                    r"~/|/home/|\b(?:bash|shell|command)\b", self.task, re.I
                )
                prefix = "\n</think>\n\nAction: "
                fresh = prompt + prefix
                data.update(
                    grammar=FRESH_FILE if files else FRESH_GUI,
                    temperature=0,
                    prompt={"prompt_string": fresh, "multimodal_data": images} if images else fresh,
                )
                return prefix + self.streamed_completion(data)
            reply = self.streamed_completion(data)
            if "computer_use" in reply.rsplit("</think>", 1)[-1]:
                self.gui_seen = True
            reason = batch_error(reply.rsplit("</think>", 1)[-1])
            if not reason:
                return reply
            prefix, grammar = repair_format(reply)
            if not prefix or not getattr(self, "allow_repair", True):
                raise InvalidBatch(reason)
            if hasattr(self, "allow_repair"):
                self.allow_repair = False
            if self.trace:
                self.trace(
                    "retry",
                    reason
                    + ". Discarded the batch and requested fresh, format-constrained actions.",
                    tokens=self.engine.timings.get("predicted_n", 0),
                )
            self.validate()
            retry_prompt = prompt + prefix
            retry = dict(
                data,
                grammar=grammar,
                temperature=0,
                prompt={"prompt_string": retry_prompt, "multimodal_data": images}
                if images
                else retry_prompt,
            )
            return prefix + self.streamed_completion(retry)
        out = self.engine.http.post(
            self.engine.url + "/completion", json=data, timeout=150, allow_redirects=False
        )
        if not out.ok:
            raise RuntimeError("Inference failed: " + out.text[:240])
        result = out.json()
        self.engine.timings = result.get("timings", {})
        return result["content"]


def new_agent(engine, steps):
    cls = CoworkAgent if engine.official else NativeAgent
    agent = cls(
        processor_model_name=str(HOME / "model"),
        max_steps=steps,
        history_n=3,
        images_to_keep=3,
        temperature=0.7 if engine.official else 0.0,
        max_tokens=4096 if engine.official else 1536,
        top_p=0.8,
        bootstrap_python_deps=False,
        bash_timeout=90,
        request_timeout=180,
    )
    agent.engine = engine
    agent.reset()
    return agent


class StalePlan(Exception):
    pass


def target_point(calls):
    for c in calls:
        args = c.get("arguments")
        if isinstance(args, dict):
            xy = args.get("coordinate") or args.get("start")
            if (
                isinstance(xy, list)
                and len(xy) == 2
                and all(isinstance(n, (int, float)) and 0 <= n <= 999 for n in xy)
            ):
                return xy


def action_labels(calls):
    """Describe proposed actions without copying command bodies or typed text."""
    labels = []
    for c in calls:
        args = c.get("arguments")
        if not isinstance(args, dict):
            continue
        if c.get("name") == "bash":
            labels.append("Shell command")
            continue
        name = str(args.get("action", ""))
        if not re.fullmatch(r"[a-z_]{1,20}", name):
            continue
        label = name.replace("_", " ").capitalize()
        point = target_point([c])
        if point:
            label += f" ({point[0]}, {point[1]})"
        if name == "type":
            label += f" · {len(str(args.get('text', '')))} characters"
        if name == "keypress":
            keys = args.get("keys")
            if (
                isinstance(keys, list)
                and len(keys) <= 4
                and all(
                    isinstance(k, str)
                    and re.fullmatch(
                        r"(?i)(ctrl|alt|shift|super|enter|space|tab|esc|backspace|delete|home|end|up|down|left|right|f\d{1,2})",
                        k,
                    )
                    for k in keys
                )
            ):
                label += " " + "+".join(keys)
            elif (
                isinstance(keys, list)
                and len(keys) == 2
                and str(keys[0]).lower() in ("ctrl", "alt", "super")
                and re.fullmatch("[a-zA-Z]", str(keys[1]))
            ):
                label += " " + "+".join(keys)
        labels.append(label)
    return labels


def run_task(engine, vm, task, limit, control):
    recent = control.recent_file
    target = open_request(task, recent)
    track = WRITING.search(task) and any(
        word in task.lower() for word in ("file", "desktop", ".txt", ".md", ".csv", ".log")
    )
    before = desktop_files(vm) if track else None
    control.recent_file = None
    result = _drive(engine, vm, task, limit, control, recent)
    if not control.stop.is_set():
        if before is not None:
            control.recent_file = changed_file(before, desktop_files(vm))
        elif target and result == "File open":
            control.recent_file = target
    return result


def shell_batch(agent, actions, control, revision, vm):
    """Let the upstream driver record results, but never send a dependent
    command after a failure. Unknown transport outcomes still abort the turn."""

    class Controller:
        failed = None
        skipped = 0

        def run_bash_script(self, *args, **kwargs):
            if self.failed is not None:
                self.skipped += 1
                return dict(
                    returncode=1,
                    output="",
                    error="Not executed because the preceding command failed.",
                )
            result = control.dispatch(revision, vm.run_bash_script, *args, **kwargs)
            if isinstance(result, dict) and result.get("returncode"):
                self.failed = result["returncode"]
            return result

    controller = Controller()
    results = agent.execute_bash_actions(controller, actions)
    if controller.failed is not None and isinstance(agent, NativeAgent):
        info = f"Command failed with exit code {controller.failed}. Skipped {controller.skipped} subsequent commands."
        agent.record_bash_output(
            info
            + " Inspect the result before continuing. Do not repeat completed work.\n"
            + agent._pending_bash_output
        )
    return results, controller.skipped


def _drive(engine, vm, task, limit, control, recent):
    # A new revision invalidates even a prediction already running on the GPU.
    check_repeats = control.repetition_checks
    previous = None
    step = 0
    unconfirmed = False
    while limit is None or step < limit:
        plan = control.next_plan()
        if plan is None:
            return "Stopped"
        revision, instruction, pace = plan
        if revision != previous:
            agent = new_agent(engine, None if limit is None else limit - step)
            agent.resume_background = getattr(control, "resume_background", "")
            previous = revision
            repeated, last, empty = 0, None, 0
            rejected = 0
            feedback = ""
            last_typed = None
            continuing = bool(getattr(control, "resumed_from", None))
            target = None if continuing else open_request(instruction, recent)
            prompt = (
                instruction if engine.official or continuing else guided_task(instruction, recent)
            )
            memory = Context(instruction)
            literal = LITERAL.fullmatch(instruction)

        def valid():
            if not control.current(revision):
                raise StalePlan

        def report(phase, text=None, **meta):
            control.notify(revision, step + 1, phase, text, **meta)

        try:
            if target and editor_showing(vm, target):
                report("File open", f"{target} is open in Text Editor.", tool="verified")
                return "File open"
            if literal and step == 0 and not engine.official and text_matches(vm, ""):
                # Quoted text is data. Keep it out of model generation, keyboard
                # layout conversions and the clipboard. The guest checks focus
                # and emptiness again inside the approved operation.
                text = literal[1]
                report(
                    "Using Ubuntu",
                    "Insert the quoted text into the blank editor.",
                    tool="computer_use",
                )
                if pace == "review":
                    control.review(
                        revision, ["Insert into the focused blank Text Editor document:\n" + text]
                    )
                valid()
                control.dispatch(revision, vm.execute, editor_command(text, insert=True), timeout=4)
                if text_matches(vm, text):
                    report(
                        "Text verified", "The editor matches your text exactly.", tool="verified"
                    )
                    return "Text verified"
                report("Stopped", "Could not verify the editor text. No second copy was attempted.")
                return "Text unverified"
            start = time.monotonic()
            shell = bool(agent.tool_names and agent.tool_names[-1] == "bash")
            report("Reading output" if shell else "Looking at Ubuntu")
            obs = {}
            if (
                isinstance(agent, NativeAgent)
                and not continuing
                and not step
                and capability_list(instruction)
                and "desktop" in instruction.lower()
                and ".txt" in instruction.lower()
                and not any(t in instruction.lower() for t in ("editor", "click", "screen", "gui"))
            ):
                directory = vm.execute(["xdg-user-dir", "DESKTOP"], timeout=3)
                if directory.get("output", "").strip() == "/home/user/Desktop":
                    obs["desktop_directory"] = directory["output"]
                    shell = True
            if not shell:
                obs["screenshot"] = vm.screenshot()
            valid()
            history = getattr(control, "history", None)
            if history:
                if shell:
                    history.add(step + 1, "observation", "Reading command output")
                else:
                    history.add(step + 1, "observation", "Before decision", image=obs["screenshot"])
            infer = time.monotonic()
            report("Thinking")
            if isinstance(agent, NativeAgent):
                agent.validate = valid
                agent.task = instruction
                agent.repetition_checks = check_repeats
                agent.trace = lambda kind, text, **meta: report(
                    "Retrying", text, retry=True, **meta
                )
                if not shell:
                    note = memory.observe(vm, obs["screenshot"])
                    valid()
                    if note:
                        report("Reading page", note)
                else:
                    memory.app = ""
            request = memory.prompt(prompt, step) if isinstance(agent, NativeAgent) else prompt
            response, actions = agent.predict(request + feedback, obs)
            valid()
            # An application can finish opening during inference. Recheck the
            # active window before dispatching a second click on a stale screen.
            if target and step and editor_showing(vm, target):
                report("File open", f"{target} is open in Text Editor.", tool="verified")
                return "File open"
            if not actions:
                empty += 1
                if empty > 2:
                    return "No usable action"
                agent.temperature = 0.7
                report("Retrying", "No action returned. Retrying.")
                step += 1
                continue
            empty = 0
            calls = _extract_hybrid_tool_calls(response.split("</think>")[-1])
            args = [c["arguments"] for c in calls if isinstance(c.get("arguments"), dict)]
            typed = [
                a.get("text")
                for a in args
                if a.get("action") == "type" and isinstance(a.get("text"), str)
            ]
            if literal and typed and typed != [literal[1]]:
                raise RejectedPrediction("Text differs from your exact wording")
            if check_repeats:
                repeated = repeated + 1 if actions == last else 0
                last = actions
                if repeated >= 3:
                    return "Stopped after repeated actions"
                commands = [a["command"] for a in actions if isinstance(a, dict)]
                payload = "\n".join(typed + commands)
                if repeated_text(payload, instruction):
                    raise RejectedPrediction("Repeated lines in the proposed text or command")
                if (
                    repeated
                    and any(">>" in cmd for cmd in commands)
                    and not REPETITION.search(instruction)
                ):
                    raise RejectedPrediction("Duplicate append command")
                if (
                    typed
                    and typed == last_typed
                    and (literal or len(payload) >= 24)
                    and not REPETITION.search(instruction)
                ):
                    report("Stopped", "Blocked a second copy of the same text.")
                    return "Stopped before duplicate text"
            summary = agent.action_summaries[-1]
            message = next(
                (
                    c["arguments"].get("msg_to_user")
                    for c in calls
                    if isinstance(c.get("arguments"), dict) and c["arguments"].get("msg_to_user")
                ),
                None,
            )
            tool = agent.last_parsed_tool_name
            point = target_point(calls) if tool == "computer_use" else None
            now = time.monotonic()
            timings = getattr(engine, "timings", {})
            report(
                "Using Ubuntu" if tool == "computer_use" else "Running command",
                str(message or summary)[:1500],
                tool=tool,
                seconds=round(now - infer, 2),
                actions=action_labels(calls),
                observation="shell" if shell else ("QEMU" if vm.fast_frames else "OSWorld"),
                decision=round(now - start, 3),
                point=point,
                capture=round(1000 * (infer - start)),
                prefill=round(timings.get("prompt_ms", 0)),
                decode=round(timings.get("predicted_ms", 0)),
                tokens=timings.get("predicted_n", 0),
                cache=timings.get("cache_n", 0),
                tps=round(timings.get("predicted_per_second", 0)),
            )
            if pace == "review":
                preview = [
                    a["command"] if isinstance(a, dict) else a
                    for a in actions
                    if a not in ("import time", "WAIT", "DONE", "FAIL")
                ]
                if preview:
                    control.review(revision, preview)
            elif point and pace == "follow":
                control.stop.wait(0.36)
            valid()
            if tool == "bash":
                results, skipped = shell_batch(agent, actions, control, revision, vm)
                valid()
                if isinstance(agent, NativeAgent):
                    memory.remember_output(results, step)
                feedback = ""
                unconfirmed = any(item.get("returncode") for item in results)
                if unconfirmed:
                    message = "The guest reported a command error."
                    if skipped:
                        message += f" Skipped {skipped} following commands."
                    report("Reading output", message)
                else:
                    saved = verified_list(vm, instruction, actions)
                    if saved:
                        report(
                            "File verified",
                            f"Saved {saved} on the Desktop and checked its contents.",
                            tool="verified",
                        )
                        return "File verified"
            elif tool == "computer_use":
                feedback = ""
                for index, action in enumerate(actions):
                    valid()
                    if action == "DONE":
                        if unconfirmed:
                            report(
                                "Unverified",
                                "The agent reported success after a failed action. Check the result.",
                            )
                            return "Result unverified"
                        return "Agent reported success"
                    if action == "FAIL":
                        return "Agent reported failure"
                    if action == "WAIT":
                        control.stop.wait(1)
                    elif action != "import time":
                        result = control.dispatch(revision, vm.execute, ["python3", "-c", action])
                        unconfirmed = result.get("returncode", 0) != 0
                        if unconfirmed:
                            if not isinstance(agent, NativeAgent):
                                raise RuntimeError("Guest GUI action failed")
                            message = (
                                f"Desktop action {index + 1} failed. Skipped {len(actions) - index - 1} following actions. "
                                "Check what changed before continuing."
                            )
                            feedback = "\n" + message
                            report("Rechecking desktop", message)
                            break
                if feedback:
                    step += 1
                    continue
                if check_repeats and typed:
                    last_typed = typed
                # A screenshot-only turn has nothing to settle.
                if actions != ["import time"]:
                    if isinstance(agent, NativeAgent):
                        settle(vm, control, valid, obs.get("screenshot"), args, pace)
                    else:
                        control.stop.wait(0.23 if pace == "fast" else 0.65)
                if literal and typed and text_matches(vm, literal[1]):
                    report(
                        "Text verified",
                        "The text in the editor matches your request.",
                        tool="verified",
                    )
                    return "Text verified"
                if typed and isinstance(agent, NativeAgent) and (memory.enabled or memory.target):
                    valid()
                    feedback = editor_feedback(vm, args)
                    if feedback:
                        report(
                            "Checking document",
                            "Editor text matches what was typed. Checking task completion.",
                        )
                if target and any(a.get("action") == "double_click" for a in args):
                    for _ in range(12):
                        valid()
                        if editor_showing(vm, target):
                            report(
                                "File open", f"{target} is open in Text Editor.", tool="verified"
                            )
                            return "File open"
                        control.stop.wait(0.16)
            else:
                raise RuntimeError("Unsupported action type")
            step += 1
        except StalePlan:
            continue
        except RejectedPrediction as exc:
            if not control.current(revision):
                continue
            rejected += 1
            # Start fresh only if nothing has happened. Never replay earlier edits.
            retry = (
                not isinstance(exc, InvalidBatch)
                and rejected == 1
                and step == 0
                and (limit is None or limit > 1)
            )
            try:
                report(
                    "Retrying" if retry else "Stopped",
                    f"{exc}. This batch was blocked." + (" Trying once more." if retry else ""),
                )
            except StalePlan:
                continue
            if not retry:
                return "Stopped before execution"
            agent = new_agent(engine, None if limit is None else limit - 1)
            agent.resume_background = getattr(control, "resume_background", "")
            prompt = (
                "Give one complete action. Keep any new prose concise and distinct. "
                "Preserve literal text exactly.\n" + prompt
            )
            step += 1
    return "Step limit reached"
