"""Regression checks for follow-ups, verification and blocked predictions."""

import hashlib
import unittest
from unittest.mock import patch, Mock, MagicMock
from open_skydive.server import Session
from open_skydive.agent import Engine, new_agent, RejectedPrediction, run_task
from open_skydive.quality import (
    changed_file,
    editor_showing,
    open_request,
    repeated_text,
    verified_list,
    guided_task,
    LITERAL,
)
from benchmarks.quality import WRITE, FOLLOW, TEXT


class Quality(unittest.TestCase):
    def setUp(self):
        self.s = Session(False)
        self.vm = Mock(fast_frames=True)

    def test_file_context(self):
        self.assertEqual(changed_file({"a.txt": [1]}, {"a.txt": [2]}), "a.txt")
        self.assertIsNone(changed_file({}, {"a.txt": 1, "b.txt": 2}))
        self.assertIn("~/Desktop/notes.txt", guided_task(FOLLOW, "notes.txt"))
        self.assertEqual(guided_task(FOLLOW, None), FOLLOW)
        self.assertEqual(guided_task(FOLLOW, "../file.txt"), FOLLOW)
        self.assertEqual(open_request("Open file 'other.txt'.", "notes.txt"), "other.txt")
        self.assertIsNone(open_request("Open notes.txt and edit the title.", "notes.txt"))
        self.assertIsNone(open_request("Open /tmp/notes.txt.", "notes.txt"))
        self.assertEqual(
            guided_task('Type exactly "your capabilities"', None),
            'Type exactly "your capabilities"',
        )
        self.assertIsNone(LITERAL.fullmatch('Type "hi" and save to x.txt'))

    def test_loop(self):
        line = "- use the dock to launch apps"
        self.assertTrue(repeated_text((line + "\n") * 4, "Do not repeat lines"))
        self.assertTrue(repeated_text((line + "\\nOther tasks\\n") * 10, "Write a list"))
        self.assertTrue(repeated_text("\n".join(f"{i}. {line}" for i in range(5)), "Write a list"))
        self.assertFalse(repeated_text((line + "\n") * 10, "Repeat the line ten times"))
        self.assertFalse(repeated_text((line + "\n") * 4, line))
        self.assertFalse(repeated_text("}\n" * 50, "Write some code"))
        self.assertFalse(
            repeated_text("\n".join(f"Make row {i}" for i in range(50)), "Write a list")
        )

    def test_no_partial_actions(self):
        agent = new_agent(Engine(), 5)
        cmd = '<tool_call>{"name":"bash","arguments":{"command":"echo ok"}}</tool_call>'
        self.assertRaises(
            RejectedPrediction,
            agent.parse_response,
            cmd + "<tool_call>{}</tool_call>broken<tool_call>",
        )
        self.assertRaises(
            RejectedPrediction, agent.parse_response, cmd + "<tool_call>{bad}</tool_call>"
        )
        _, a = agent.parse_response(cmd + "</think>" + cmd)
        self.assertEqual(len(a), 1)

    def test_cutoff(self):
        a = new_agent(Engine(), 4)
        a.validate = Mock()
        a.engine.http = MagicMock()
        stream = a.engine.http.post.return_value.__enter__.return_value
        stream.iter_lines.return_value = [
            b'data: {"stop":true,"stop_type":"limit","content":"partial"}'
        ]
        self.assertRaises(RejectedPrediction, a.streamed_completion, {})

    def test_retry_before_any_write(self):
        s = self.s
        s.repetition_checks = True
        s.instruction = s.task = "Write a note"
        agent = Mock(tool_names=[], action_summaries=["type"], last_parsed_tool_name="bash")
        agent.predict.return_value = (
            "",
            [{"command": "cat <<'EOF'\n" + "- launch a local application\n" * 20 + "EOF"}],
        )
        with patch("open_skydive.agent.new_agent", return_value=agent):
            outcome = run_task(s.engine, self.vm, s.task, 10, s)
        self.assertIn("Stopped", outcome)
        self.assertEqual(agent.predict.call_count, 2)
        self.vm.run_bash_script.assert_not_called()
        self.vm.execute.assert_not_called()

    def test_repetition_across_completed_calls_is_blocked(self):
        s = self.s
        s.repetition_checks = True
        s.instruction = s.task = "Take notes about this page"
        agent = Mock(tool_names=[], action_summaries=["type"], last_parsed_tool_name="computer_use")
        call = '<tool_call>{"name":"computer_use","arguments":{"action":"type","text":"Same made up claim."}}</tool_call>'
        agent.predict.return_value = ("\n".join([call] * 4), ["type"] * 4)
        with patch("open_skydive.agent.new_agent", return_value=agent):
            outcome = run_task(s.engine, self.vm, s.task, 1, s)
        self.assertIn("Stopped", outcome)
        self.vm.execute.assert_not_called()

    def test_off_allows_duplicate_writes_until_limit(self):
        s = self.s
        s.instruction = s.task = "Take notes"
        s.stop.wait = Mock()
        vm = self.vm
        vm.execute.return_value = {"returncode": 0}
        gui = Mock(tool_names=[], action_summaries=["type"], last_parsed_tool_name="computer_use")
        raw = '<tool_call>{"name":"computer_use","arguments":{"action":"type","text":"One long line of test content."}}</tool_call>'
        gui.predict.return_value = ("\n".join([raw] * 4), ["type"] * 4)
        shell = Mock(tool_names=[], action_summaries=["append"], last_parsed_tool_name="bash")
        shell.predict.return_value = ("", [{"command": "echo example >> test.txt"}])
        shell.execute_bash_actions.return_value = [{"returncode": 0}]
        with (
            patch("open_skydive.agent.new_agent", side_effect=[gui, shell]),
            patch("open_skydive.agent.repeated_text") as detect,
        ):
            self.assertEqual(run_task(s.engine, vm, s.task, 5, s), "Step limit reached")
            self.assertEqual(vm.execute.call_count, 20)
            self.assertEqual(run_task(s.engine, vm, s.task, 5, s), "Step limit reached")
            self.assertEqual(shell.execute_bash_actions.call_count, 5)
            detect.assert_not_called()

    def test_review_literal(self):
        s = self.s
        s.instruction = s.task = (
            f'Type exactly "{TEXT}" into this blank document. Leave it unsaved.'
        )
        s.pace = "review"
        s.review = Mock()
        with patch("open_skydive.agent.text_matches", side_effect=[True, True]):
            self.assertEqual(run_task(s.engine, self.vm, s.task, 1, s), "Text verified")
        s.review.assert_called_once()
        self.assertIn(TEXT, s.review.call_args.args[1][0])
        self.vm.execute.assert_called_once()
        self.assertEqual(self.vm.execute.call_args.args[0][-2:], [TEXT, "insert"])

    def test_no_replay_unverified(self):
        s = self.s
        s.instruction = s.task = 'Type exactly "A&B"'
        with patch("open_skydive.agent.text_matches", side_effect=[True, False]):
            self.assertEqual(run_task(s.engine, self.vm, s.task, 15, s), "Text unverified")
        self.vm.execute.assert_called_once()

    def test_verified_window(self):
        self.vm.run_bash_script.return_value = {
            "output": 'WM_CLASS(STRING) = "gedit", "Gedit"\n_NET_WM_NAME(UTF8_STRING) = "notes.txt (~/Desktop) - gedit"'
        }
        self.assertTrue(editor_showing(self.vm, "notes.txt"))
        self.assertFalse(editor_showing(self.vm, "other.txt"))
        s = self.s
        s.instruction = s.task = FOLLOW
        s.recent_file = "notes.txt"
        self.assertEqual(run_task(s.engine, self.vm, s.task, 1, s), "File open")
        self.vm.screenshot.assert_not_called()
        self.vm.execute.assert_not_called()

    def test_verified_contents(self):
        body = "I can click, type, open apps, manage local files and take screenshots.\n"
        batch = [{"command": "cat > ~/Desktop/actions.txt <<'EOF'\n" + body + "EOF\n"}]
        self.vm.execute.return_value = {
            "returncode": 0,
            "output": hashlib.sha256(body.encode()).hexdigest() + "  path",
        }
        self.assertEqual(verified_list(self.vm, WRITE, batch), "actions.txt")
        self.assertIsNone(verified_list(self.vm, WRITE + " Then open it.", batch))
        self.vm.execute.return_value = {"returncode": 0, "output": "different hash"}
        self.assertIsNone(verified_list(self.vm, WRITE, batch))


if __name__ == "__main__":
    unittest.main()
