"""Offline regression checks for in-flight changes. No VM, GPU or microphone needed."""

import threading
import json
import unittest
from unittest.mock import Mock, patch
from open_skydive.server import Session
from open_skydive.agent import (
    Engine,
    RejectedPrediction,
    StalePlan,
    target_point,
    NativeAgent,
    new_agent,
    load_processor,
    interactive_engine,
    LOOKUP,
)
from open_skydive.frames import FrameReader
from open_skydive.vm import Guest
import io
import os
from PIL import Image


class TestControls(unittest.TestCase):
    def test_repetition_default_persistence_and_busy(self):
        from open_skydive.server import saved_repetition_checks
        from tempfile import TemporaryDirectory
        from pathlib import Path

        with (
            TemporaryDirectory() as folder,
            patch("open_skydive.server.REPETITION_PREF", Path(folder) / "mode"),
        ):
            s = Session(False)
            self.assertFalse(saved_repetition_checks())
            self.assertIs(s.state()["repetitionChecks"], False)
            self.assertRaises(ValueError, s.act, "/repetition", {"enabled": "false"})
            for enabled in (True, False):
                s.act("/repetition", {"enabled": enabled})
                self.assertIs(s.state()["repetitionChecks"], enabled)
                s.busy = True
                self.assertRaises(ValueError, s.act, "/repetition", {"enabled": not enabled})
                self.assertIs(saved_repetition_checks(), enabled)
                s.busy = False

    def test_network_offline_by_default(self):
        self.assertIsNone(self.s.guest.want_internet)
        with self.assertRaises(ValueError):
            self.s.act("/network", {"enabled": True})
        vm = Guest(internet=True)
        vm.run_bash_script = Mock(return_value={"returncode": 1})
        vm.qmp = Mock()
        with self.assertLogs(level="ERROR"):
            vm.prepare_network()
        vm.qmp.assert_not_called()
        self.assertIsNone(vm.internet)
        self.assertTrue(vm.network_error)

    def test_network_switch_and_persistence(self):
        from open_skydive.server import interactive_network
        from tempfile import TemporaryDirectory
        from pathlib import Path

        with (
            TemporaryDirectory() as folder,
            patch("open_skydive.server.NETWORK_PREF", Path(folder) / "mode"),
        ):
            self.assertFalse(interactive_network())
            s = Session(False, internet=True)
            vm = s.guest
            vm.run_bash_script = Mock(return_value={"returncode": 0})
            vm.qmp = Mock()
            vm.prepare_network()
            vm.qmp.assert_called_once_with("set_link", name="wan0", up=True)
            vm.ready = True
            self.assertRaises(ValueError, s.act, "/network", {"enabled": "false"})
            for enabled in [False, True]:
                s.act("/network", {"enabled": enabled})
                vm.qmp.assert_called_with("set_link", name="wan0", up=enabled)
                self.assertIs(vm.internet, enabled)
                self.assertIs(interactive_network(), enabled)
                self.assertIs(s.guest, vm)

    def setUp(self):
        self.s = Session(False)
        self.s.busy = True
        self.s.task = self.s.instruction = "Write a note"

    def test_intervention(self):
        rev, _, _ = self.s.next_plan()
        self.s.act("/pause", {})
        self.s.act("/resume", {})
        fn = Mock()
        self.assertRaises(StalePlan, self.s.dispatch, rev, fn)
        fn.assert_not_called()
        self.s.act("/steer", {"task": "Make it shorter"})
        self.assertIn("Make it shorter", self.s.next_plan()[1])

    def test_review(self):
        s = self.s
        rev, _, _ = s.next_plan()
        seen = threading.Event()

        def gated():
            s.review(rev, ["echo test"])
            s.dispatch(rev, seen.set)

        thread = threading.Thread(target=gated, daemon=True)
        thread.start()
        for _ in range(100):
            if s.pending:
                break
            seen.wait(0.01)
        self.assertFalse(seen.is_set())
        self.assertRaises(ValueError, s.act, "/approve", {"id": "stale"})
        approval = {"id": s.pending["id"]}
        s.act("/approve", approval)
        self.assertTrue(seen.wait(2))
        self.assertRaises(ValueError, s.act, "/approve", approval)

    def test_interrupt_prediction(self):
        started = threading.Event()
        release = threading.Event()
        predictions = []
        s = self.s

        def fake_predict(instruction, obs):
            predictions.append(instruction)
            started.set()
            release.wait(3)
            return "", ["DONE"] if len(predictions) > 1 else ["old plan"]

        agent = Mock(tool_names=[], action_summaries=["test"], last_parsed_tool_name="computer_use")
        agent.predict.side_effect = fake_predict
        s.guest = Mock()
        with patch("open_skydive.agent.new_agent", return_value=agent):
            thread = threading.Thread(target=s.work, daemon=True)
            thread.start()
            self.assertTrue(started.wait(2))
            s.act("/steer", {"task": "Change it"})
            release.set()
            thread.join(3)
            s.guest.execute.assert_not_called()
            self.assertEqual(s.status, "Agent reported success")
            self.assertEqual(s.guest.screenshot.call_count, 2)
            self.assertIn("Change it", predictions[-1])

    def test_stop_paused(self):
        self.s.act("/pause", {})
        self.s.act("/stop", {})
        self.assertIsNone(self.s.next_plan())

    def test_targets(self):
        def target(xy):
            return target_point([{"arguments": {"coordinate": xy}}])

        self.assertIsNone(target([2000, 20]))
        self.assertEqual(target([2, 999]), [2, 999])

    @unittest.skipUnless(os.name == "nt", "Windows named pipe race")
    def test_memory_pipe_writer_finishes_first(self):
        import _winapi

        original = _winapi.ConnectNamedPipe
        closed = threading.Event()

        def late_connect(*args):
            if not closed.wait(1):
                raise TimeoutError()
            return original(*args)

        def send(op, filename):
            with open(filename, "wb", buffering=0) as pipe:
                pipe.write(b"P6\n1 1\n255\nabc")
            closed.set()

        vm = Mock()
        vm.qmp.side_effect = send
        with patch("open_skydive.frames._winapi.ConnectNamedPipe", side_effect=late_connect):
            result = FrameReader(vm).capture()
        with Image.open(io.BytesIO(result)) as image:
            self.assertEqual(image.tobytes(), b"abc")

    def test_memory_pipe_repeated(self):
        def send(op, filename):
            self.assertEqual(op, "screendump")
            pipe = os.open(filename, os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
            try:
                os.write(pipe, b"P6\n3 2\n255\n" + bytes(range(18)))
            finally:
                os.close(pipe)

        vm = Mock()
        vm.qmp.side_effect = send
        for i in range(10):
            result = FrameReader(vm).capture()
            with Image.open(io.BytesIO(result)) as image:
                self.assertEqual(image.size, (3, 2))
                self.assertEqual(image.tobytes(), bytes(range(18)))

    def test_capture_falls_back_once(self):
        vm = Guest()
        vm.fast_frames = True
        vm.check = Mock()
        vm.qmp = Mock(side_effect=RuntimeError("not supported"))
        image = io.BytesIO()
        Image.new("RGB", (2, 2)).save(image, "PNG")
        vm.http = Mock()
        vm.http.get.return_value.content = image.getvalue()
        with self.assertLogs(level="WARNING"):
            self.assertEqual(vm.screenshot(), image.getvalue())
        self.assertEqual(vm.screenshot(), image.getvalue())
        vm.qmp.assert_called_once()
        self.assertFalse(vm.fast_frames)

    def streaming_agent(self, events):
        agent = NativeAgent.__new__(NativeAgent)
        agent.engine = Mock(url="http://127.0.0.1")
        agent.validate = Mock()
        stream = agent.engine.http.post.return_value
        stream.__enter__ = Mock(return_value=stream)
        stream.__exit__ = Mock(return_value=False)
        stream.iter_lines.return_value = events
        return agent

    def test_cancelled_and_incomplete_streams(self):
        partial = b'data: {"content":"partial","stop":false}'
        agent = self.streaming_agent([partial])
        self.assertRaises(RuntimeError, agent.streamed_completion, {})
        agent.validate.side_effect = StalePlan
        self.assertRaises(StalePlan, agent.streamed_completion, {})
        self.assertEqual(agent.engine.http.post.return_value.__exit__.call_count, 2)

    def test_complete_stream(self):
        agent = self.streaming_agent(
            [
                b'data: {"content":"a","stop":false}',
                b"",
                b'data: {"content":"b","stop":true,"timings":{"predicted_n":2}}',
            ]
        )
        self.assertEqual(agent.streamed_completion({}), "ab")
        self.assertEqual(agent.engine.timings["predicted_n"], 2)

    def check_stream(self, body, checks=True):
        # Land on a streaming check with a group of actions already present.
        events = [b'data: {"content":" "}'] * 95
        events.append(b"data: " + json.dumps({"content": body, "stop": False}).encode())
        events.append(b'data: {"stop":true}')
        agent = self.streaming_agent(events)
        agent.repetition_checks = checks
        agent.task = "Take notes about this page"
        return agent.streamed_completion({}).strip()

    def test_distinct_notes_with_repeated_tool_tags(self):
        calls = []
        for fact in ("Date of publication", "Authors and affiliations", "Most important result"):
            for arg in (dict(action="type", text=fact), dict(action="keypress", keys=["enter"])):
                raw = json.dumps({"name": "computer_use", "arguments": arg})
                calls.append("<tool_call>\n" + raw + "\n</tool_call>")
        batch = "\n".join(calls)
        self.assertEqual(self.check_stream(batch), batch)
        self.assertEqual(self.check_stream(batch[:-16]), batch[:-16])

    def test_repetition_inside_unfinished_fields(self):
        for key in ("text", "command"):
            value = json.dumps("A short introduction\n" + ('This line has "quoted" text.\n' * 6))[
                :-1
            ]
            body = '<tool_call>\n{"arguments":{"' + key + '":' + value
            with patch("open_skydive.agent.repeating_in_progress") as detect:
                self.assertEqual(self.check_stream(body, checks=False), body)
                detect.assert_not_called()
            with self.assertRaisesRegex(RejectedPrediction, "Repeated lines"):
                self.check_stream(body)

    def test_official_transport(self):
        # Check the installed Microsoft processor and request format without
        # running the WSL server or sending the synthetic frame off this PC.
        e = Engine(official=True)
        load_processor()
        agent = new_agent(e, 15)
        self.assertNotIsInstance(agent, NativeAgent)
        output = io.BytesIO()
        Image.new("RGB", (640, 360)).save(output, "PNG")
        with patch("requests.post") as post:
            post.return_value.json.return_value = {
                "text": "Action: Observe the screen.\n<tool_call>\n"
                '{"name":"computer_use","arguments":{"action":"screenshot"}}\n</tool_call>'
            }
            agent.predict("Look at the desktop.", {"screenshot": output.getvalue()})
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], "http://127.0.0.1:30001/generate")
        req = post.call_args.kwargs["json"]
        self.assertIn("<|vision_start|><|image_pad|><|vision_end|>", req["text"])
        self.assertEqual(len(req["image_data"]), 1)
        self.assertEqual(req["sampling_params"]["max_new_tokens"], 4096)
        self.assertEqual(agent.last_parsed_tool_name, "computer_use")

    def test_capture_note(self):
        agent = new_agent(Engine(record_capture=True), 15)
        context = agent._instruction_context
        self.assertIn("Step 1: Take a screenshot", context("Do it", "None", tool="computer_use"))
        self.assertNotIn("Step 1: Take a screenshot", context("Do it", "None", tool="bash"))
        self.assertNotIn("Take a screenshot", context("Do it", "Click", tool="computer_use"))

    def test_profiles(self):
        with patch("open_skydive.agent.weights") as path:
            path.return_value.is_file.return_value = True
            local = interactive_engine()
            self.assertEqual(local.quant, "Q5")
            self.assertEqual(local.cuda_options, LOOKUP)
            self.assertTrue(local.record_capture)
            path.return_value.is_file.return_value = False
            self.assertEqual(interactive_engine().quant, "Q8")
        official = interactive_engine(True)
        self.assertFalse(official.record_capture)
        self.assertEqual(official.cuda_options, ())
        self.assertEqual(official.quant, "BF16")


if __name__ == "__main__":
    unittest.main()
