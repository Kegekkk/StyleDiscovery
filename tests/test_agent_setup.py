import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout

import agent_setup as setup
from check_comfy import TEMPLATES, file_matches, plan_workflow
from preferences import Connection, read_widgets, WIDGETS, CHOICES


def fixture(key="anima"):
    graph = json.loads((setup.ROOT / TEMPLATES[key]).read_text(encoding="utf-8-sig"))
    nodes = {n["class_type"]: {"input": {"required": {}}} for n in graph.values()}
    values = read_widgets(graph)
    for field in CHOICES:
        name = graph[WIDGETS[field]]["class_type"]
        nodes[name]["input"]["required"][field] = [[values[field]]]
    snap = nodes[graph["8"]["class_type"]]["input"]["required"]
    for name in ("multi_character","character_strength","style_strength","two_characters",
                 "mix_roles","mode","reference_2"):
        snap[name] = []
    return graph, nodes


class AgentTests(unittest.TestCase):
    def test_matching(self):
        self.assertEqual(file_matches(r"a\x", ["a/x","b/x"]), ["a/x"])
        self.assertEqual(file_matches("X", ["a/x","b/x"]), ["a/x","b/x"])
        graph, nodes = fixture("moss")
        plan = plan_workflow("moss", graph, {}, nodes)
        self.assertTrue(plan["ready"], plan)
        del nodes["SnapRefMoss"]
        plan = plan_workflow("moss", graph, {}, nodes)
        self.assertFalse(plan["ready"])
        self.assertIn("SnapRef", plan["sources"])

    def test_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ComfyUI"
            (root / "comfy").mkdir(parents=True)
            main = root / "main.py"
            main.touch()
            with patch.object(setup, "python_processes", return_value=[(root, f'"{main}" --port 9188')]):
                info = setup.discover(root)
            self.assertIn(str(root.resolve()), info["paths"])
            self.assertEqual(info["ports"], [9188])

    def test_check_apply_verify(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(setup, "local_gpu", return_value=[]), \
                patch.object(setup, "running_config", return_value=None) as running, \
                patch.object(setup, "discover", return_value=dict(ports=[9100],paths=[])), \
                patch.object(Connection,"check_port") as port:
            data = Path(tmp)
            def run(code, *args):
                with redirect_stdout(io.StringIO()) as buf:
                    result = setup.main(["--json", "--data", tmp, *args])
                self.assertEqual(result, code, buf.getvalue())
                return json.loads(buf.getvalue())
            graph, catalog = fixture()
            names = catalog["UNETLoader"]["input"]["required"]["unet_name"][0]
            names[0] = "local/" + names[0]
            with patch.object(setup, "load_catalog", return_value=(catalog, [])):
                self.assertEqual(run(1)["connection"]["comfy_url"], "http://127.0.0.1:9100")
                port.side_effect = ValueError("端口占用")
                run(2, "--apply")
                port.side_effect = None
                names.append("copy/" + names[0].split("/")[-1])
                run(1, "--apply")
                self.assertFalse(list(data.iterdir()))
                names.pop()
                self.assertEqual(run(0, "--apply")["applied"], ["anima"])
                self.assertEqual(setup.saved_workflow(data, "anima"), {"unet_name": names[0]})
                run(0, "--apply")
                run(1, "--workspace", "all")
                run(2, "--verify")
                running.return_value = Connection.load(data)
                run(0, "--verify")
                run(2, "--apply")
