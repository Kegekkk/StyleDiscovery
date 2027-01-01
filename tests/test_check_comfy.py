import unittest

from check_comfy import inspect_workflow


class CheckComfyTests(unittest.TestCase):
    def test_missing_node_and_path(self):
        graph = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": "MOSS-Image\\file"}},
                 "8": {"class_type": "SnapRefMoss", "inputs": {}}}
        nodes = {"UNETLoader": {"input": {"required": {"unet_name": [["MOSS-Image/file"]]}}}}
        issues = inspect_workflow(graph, nodes)
        self.assertEqual(len(issues), 2)
        self.assertIn("SnapRefMoss", issues[0])
        self.assertIn("MOSS-Image/file", issues[1])

    def test_combo_and_outdated_node(self):
        graph = {"8": {"class_type": "SnapRefSimple", "inputs": {"adapter": "v3"}}}
        required = {"adapter": ["COMBO", {"options": ["v3"]}], "mode": [], "mix_roles": []}
        optional = {"reference_2": [], "two_characters": []}
        nodes = {"SnapRefSimple": {"input": {"required": required, "optional": optional}}}
        self.assertEqual(inspect_workflow(graph, nodes), [])
        del optional["two_characters"]
        self.assertIn("two_characters", inspect_workflow(graph, nodes)[0])
