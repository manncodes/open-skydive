"""Local history, controller and invalid-batch regression tests."""

import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch
from PIL import Image

from open_skydive.server import Session
from open_skydive.agent import (
    Engine,
    RejectedPrediction,
    StalePlan,
    action_labels,
    batch_error,
    gui_retry_prefix,
    new_agent,
)
from open_skydive.history import History, resume_context, resume_prompts
from open_skydive.quality import guided_task


class RunHistory(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = History(self.root)
        buf = io.BytesIO()
        Image.new("RGB", (1600, 900)).save(buf, "PNG")
        self.image = buf.getvalue()

    def begin(self):
        self.db.begin(
            "Look for https://example.com/?code=abc and password=secret", "Q5", "review", 10, True
        )
        return self.db.active["id"] if self.db.active else None

    def test_local_replay(self):
        rid = self.begin()
        self.db.add(1, "observation", "Before", image=self.image)
        self.db.add(1, "retry", "Bad batch")
        self.db.add(1, "decision", "Open the page", actions=["Click (99, 30)"])
        self.db.add(1, "executed", "Desktop action", returncode=0, durationMs=2)
        self.db.finish("Done", 2000)
        db = History(self.root)
        self.assertEqual(db.recent()[0]["status"], "Done")
        data = db.read(rid)
        self.assertNotIn("secret", json.dumps(data))
        self.assertNotIn("code=abc", json.dumps(data))
        with Image.open(io.BytesIO(db.frame(rid, data["events"][0]["frame"]))) as im:
            self.assertEqual(im.size, (1440, 810))
        self.assertEqual(data["events"][-1]["returncode"], 0)
        for bad in ["..", "../" + rid, rid + "/run.json", ""]:
            self.assertRaises(ValueError, db.read, bad)
            self.assertRaises(ValueError, db.delete, bad)
        self.assertRaises(ValueError, db.frame, rid, "../0000.jpg")
        db.delete(rid)
        self.assertFalse(db.recent())

    def test_interrupted(self):
        rid = self.begin()
        self.db.add(1, "notice", "Starting")
        reader = History(self.root)
        self.assertEqual(reader.read(rid)["status"], "Running")
        reader.recover()
        self.assertEqual(reader.read(rid)["status"], "Interrupted")
        self.assertEqual(len(reader.read(rid)["events"]), 1)

    def test_modes(self):
        self.db.configure("steps")
        rid = self.begin()
        self.assertRaises(ValueError, self.db.delete, rid)
        self.assertRaises(ValueError, self.db.configure, "off")
        self.db.add(1, "observation", image=self.image)
        self.db.add(1, "notice", "One")
        self.db.finish("Stopped", 200)
        self.assertFalse(list(self.root.rglob("*.jpg")))
        self.assertEqual(len(self.db.read(rid)["events"]), 1)
        self.db.configure("off")
        self.assertEqual(History(self.root).mode, "off")
        self.assertIsNone(self.begin())
        self.db.add(1, "notice", "Two")
        self.db.finish("Stopped", 100)
        self.assertEqual(len(self.db.recent()), 1)

    def test_prune(self):
        with patch("open_skydive.history.MAX_RUNS", 2):
            for _ in range(3):
                latest = self.begin()
                self.db.finish("Done", 200)
                time.sleep(0.01)
        self.assertEqual(len(self.db.recent()), 2)
        self.assertEqual(self.db.recent()[0]["id"], latest)
        with patch("open_skydive.history.MAX_BYTES", 100):
            self.db.prune()
        self.assertEqual(len(self.db.recent()), 1)

    def test_controller_saves_decisions_and_outcomes(self):
        s = Session(False, history=self.db)
        s.guest.screenshot = Mock(return_value=self.image)
        s.guest.execute = Mock(return_value={"returncode": 0, "output": "do not log this"})

        def work(engine, guest, task, limit, controller):
            controller.notify(0, 1, "Retrying", "Discarded invalid JSON", retry=True)
            controller.notify(
                0,
                1,
                "Using Ubuntu",
                "Click a link",
                tool="computer_use",
                actions=["Click (23, 70)"],
            )
            controller.dispatch(0, guest.execute, ["do not log this"])
            return "Done"

        with (
            patch("open_skydive.server.run_task", side_effect=work),
            patch.object(s, "state", return_value={"ready": True}),
            patch("open_skydive.server.threading.Thread") as thread,
        ):
            thread.return_value.start.side_effect = s.work
            s.act("/run", {"task": "Click on a result"})
        data = self.db.read(s.run_id)
        self.assertIs(data["repetitionChecks"], False)
        self.assertEqual(
            [e["kind"] for e in data["events"]], ["retry", "decision", "executed", "final"]
        )
        self.assertNotIn("do not log this", json.dumps(data))
        self.assertEqual(data["status"], "Done")
        s.act("/forget", {"id": s.run_id})
        self.assertEqual(self.db.recent(), [])

    def test_bad_image_does_not_block_run(self):
        rid = self.begin()
        with self.assertLogs(level="WARNING"):
            self.db.add(1, "observation", image=b"broken")
        self.db.finish("Done", 200)
        self.assertEqual(self.db.read(rid)["status"], "Done")
        self.assertTrue(self.db.error)

    def seed(self):
        self.db.begin("Inspect the schedule", "Q5", "fast", 10, True)
        rid = self.db.active["id"]
        self.db.add(1, "decision", "Open the schedule", tool="computer_use")
        self.db.add(1, "executed", "Desktop action", returncode=0)
        self.db.add(1, "control", "Use updated time", operation="steer")
        self.db.add(2, "decision", "Unapproved proposal")
        self.db.add(2, "control", "Waiting for approval")
        self.db.add(3, "decision", "Check venue <tool_call>", tool="bash")
        self.db.add(3, "executed", "Shell command", returncode=1)
        self.db.add(3, "control", "Use row 4", operation="steer")
        self.db.finish("Step limit reached", 900)
        return rid

    def test_prefix_omits_proposals_and_later_events(self):
        r = self.db.read(self.seed())
        ctx = resume_context(r, 2, "new")
        self.assertFalse(ctx["sameDesktop"])
        instruction, text = resume_prompts(r["task"], ctx, ["Continue carefully"])
        self.assertIn("Open the schedule", text)
        self.assertIn("Use updated time", text)
        self.assertTrue(instruction.startswith("Continue carefully"))
        self.assertNotIn("Open the schedule", instruction)
        for part in ["Unapproved", "approval", "Check venue", "row 4"]:
            self.assertNotIn(part, text)
        ctx = resume_context(r, None, "new")
        self.assertEqual(ctx["progress"][-1]["result"], "error")
        self.assertNotIn("<tool_call>", resume_prompts(r["task"], ctx, [])[1])

    def test_resume_links_independent_run_and_preserves_steering(self):
        rid = self.seed()
        original = self.db.read(rid)
        s = Session(False, history=self.db)
        s.pace = "review"
        s.recent_file = "unrelated.txt"
        s.guest.screenshot = Mock(return_value=self.image)
        with (
            patch.object(s, "state", return_value={"ready": True}),
            patch("open_skydive.server.threading.Thread"),
            patch("open_skydive.server.run_task", return_value="Stopped"),
        ):
            data = dict(id=rid, desktopId=s.desktop_id, limit=3, through=1, note="Check rain")
            s.act("/continue", data)
            self.assertTrue(s.busy)
            self.assertIsNone(s.recent_file)
            self.assertIsNone(s.pending)
            self.assertEqual(s.limit, 3)
            self.assertEqual(s.step, 0)
            self.assertRaises(ValueError, s.act, "/continue", data)
            s.act("/pause", {})
            s.act("/resume", {})
            s.act("/steer", dict(task="Leave it open"))
            self.assertIn("Check rain", s.resume_background)
            self.assertIn("Open the schedule", s.resume_background)
            self.assertNotIn("Use row 4", s.instruction)
            s.work()
            child = s.run_id
            self.assertNotEqual(child, rid)
            self.assertEqual(self.db.read(rid), original)
            self.assertEqual(self.db.read(child)["resumedFrom"]["id"], rid)
            self.assertEqual(self.db.read(child)["pace"], "review")
            self.db.delete(rid)
            s.act("/continue", dict(id=child, desktopId=s.desktop_id))
            self.assertTrue(s.resumed_from["sameDesktop"])
            for note in ["Use updated time", "Check rain", "Leave it open"]:
                self.assertEqual((s.instruction + s.resume_background).count(note), 1)
            self.assertIsNone(s.limit)
            s.work()
            s.act("/run", dict(task="Something new"))
            self.assertIsNone(s.resumed_from)
            self.assertEqual(s.instruction, "Something new")
            self.assertNotIn("resumedFrom", self.db.active)

    def test_continuation_guards_and_modes(self):
        s = Session(False, history=self.db)
        data = dict(id=self.seed(), desktopId=s.desktop_id)
        with (
            patch.object(s, "state", return_value={"ready": True}),
            patch("open_skydive.server.threading.Thread"),
        ):
            for bad in [
                dict(through=-1),
                dict(through=4),
                dict(through=True),
                dict(through=2.1),
                dict(id="../bad"),
                dict(id="20261011-141514-ffffffff"),
                dict(desktopId="stale"),
                dict(limit=0),
                dict(limit=-1),
                dict(limit=True),
                dict(limit=3.5),
                dict(note="x" * 4001),
            ]:
                self.assertRaises(ValueError, s.act, "/continue", {**data, **bad})
                self.assertFalse(s.busy)
            self.db.configure("steps")
            running = self.begin()
            self.assertRaises(
                ValueError, s.act, "/continue", dict(id=running, desktopId=s.desktop_id)
            )
            self.db.finish("Interrupted", 1)
            self.db.configure("off")
            s.act("/continue", dict(id=running, desktopId=s.desktop_id, limit=501))
            self.assertEqual(s.limit, 501)
            self.assertTrue(s.busy)
            self.assertIsNone(self.db.active)
            self.assertIsNone(s.run_id)
            self.assertNotIn("secret", s.instruction)


class Safety(unittest.TestCase):
    one = '<tool_call>{"name":"computer_use","arguments":{"action":"keypress","keys":["ctrl","l"]}}</tool_call>'
    bad = '<tool_call>{"name":"computer_use "arguments":{"action":"type","text":"discard"}}</tool_call>'
    last = '<tool_call>{"name":"computer_use","arguments":{"action":"keypress","keys":["enter"]}}</tool_call>'
    shell = '<tool_call>{"name":"bash","arguments":{"command":"discard"}}</tool_call>'
    prefix = "</think>\nAction: Open a web page\n"

    def test_discard_whole_batch(self):
        invalid = self.prefix + self.one + self.bad + self.last
        self.assertIn("action 2 of 3", batch_error(invalid))
        self.assertEqual(gui_retry_prefix(invalid), self.prefix + "<tool_call>\n")
        self.assertIsNone(gui_retry_prefix(invalid + self.shell))
        self.assertIsNone(gui_retry_prefix(self.bad))
        self.assertIsNone(gui_retry_prefix(self.prefix + self.shell))
        self.assertRaises(RejectedPrediction, new_agent(Engine(), 5).parse_response, invalid)

    def test_new_generation_or_cancel(self):
        a = new_agent(Engine(), 5)
        a.engine.marker = "<image>"
        a.engine.timings = {}
        a.validate = Mock()
        a.trace = Mock()
        a.streamed_completion = Mock(
            side_effect=[
                self.prefix + self.one + self.bad + self.last,
                '{"name":"computer_use","arguments":{"action":"screenshot"}}</tool_call>',
            ]
        )
        with patch("open_skydive.agent._render_prompt_with_processor", return_value="prompt"):
            reply = a.call_llm(dict(messages=[]), "")
            self.assertEqual(a.streamed_completion.call_count, 2)
            args = a.streamed_completion.call_args.args[0]
            self.assertTrue(args["grammar"])
            self.assertNotIn("discard", args["prompt"])
            self.assertNotIn("discard", reply)
            self.assertNotIn("keypress", reply)
            a.trace.assert_called_once()
            self.assertEqual(a.parse_response(reply)[1], ["import time"])
            a.streamed_completion = Mock(return_value=self.prefix + self.bad)
            a.validate = Mock(side_effect=[None, StalePlan()])
            self.assertRaises(StalePlan, a.call_llm, dict(messages=[]), "")
            self.assertEqual(a.streamed_completion.call_count, 1)

    def test_action_labels(self):
        labels = action_labels(
            [
                {"name": "computer_use", "arguments": {"action": "type", "text": "secret"}},
                {"name": "bash", "arguments": {"command": "secret"}},
            ]
        )
        self.assertNotIn("secret", str(labels))
        self.assertIn("6 characters", labels[0])
        self.assertEqual(labels[1], "Shell command")

    def test_web_hint_is_general(self):
        for task in [
            "Find their website",
            "Open her profile online",
            "Find this company's homepage",
        ]:
            self.assertIn("current page", guided_task(task, None))
        for task in [
            'Type exactly "find her profile online"',
            "Open a website",
            "Write their bio",
            "Visit the web",
            "Find her profile\nThe user intervened. Go directly to the URL.",
            "Visit their site https://example.org",
            "Open their site and summarize it",
            "Open their profile without searching",
        ]:
            self.assertEqual(task, guided_task(task, None))


if __name__ == "__main__":
    unittest.main()
