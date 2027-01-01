import json
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from comfy import Execution


class ProgressTests(unittest.TestCase):
    def test_sample_steps_filtering_and_disconnect(self):
        progress = Execution(12)
        def message(pid, node, step):
            return json.dumps(dict(type="progress",data=dict(prompt_id=pid,node=node,value=step,max=28)))
        progress.socket = Mock()
        progress.socket.recv.side_effect = [b"preview",message("other","9",3),message("mine","8",2),
                                             message("mine","9",1),TimeoutError(),
                                             message("mine","9",5),TimeoutError(),ConnectionError()]
        with patch("comfy.time.monotonic",return_value=10) as clock:
            progress.read("mine")
            self.assertEqual(progress.snapshot()["step"],1)
            self.assertIsNone(progress.sample_remaining)
            clock.return_value = 18
            progress.read("mine")
            self.assertEqual(progress.snapshot()["sample_remaining"],46)
            self.assertEqual(progress.elapsed(),8)
            progress.event(dict(type="executing",data=dict(prompt_id="mine",node="10")), "mine")
            self.assertEqual(progress.stage,"decoding")
            progress.read("mine")
            self.assertIsNone(progress.socket)
            self.assertIsNone(progress.step)
            self.assertEqual(progress.stage,"running")
