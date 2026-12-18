"""Tests for the AI-agent graph export."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "questgen"))
import graph


class GraphTests(unittest.TestCase):
    def test_nodes_and_typed_edges(self):
        data = {"intro": {
            "title": "Introduction", "group": "group-1",
            "quests": [
                {"id": "0001", "title": "Gather wood",
                 "tasks": [{"id": "t001", "type": "item",
                            "item": "minecraft:oak_log"}],
                 "rewards": [{"id": "r001", "type": "item",
                              "item": "minecraft:bread"}]},
                {"id": "0002", "title": "Build a shelter",
                 "dependencies": ["0001"],
                 "tasks": [{"id": "t002", "type": "checkmark"}]},
            ]}}
        result = graph.build_graph(data)
        nodes = {node["id"]: node for node in result["nodes"]}
        edges = {(e["source"], e["target"], e["type"])
                 for e in result["edges"]}
        self.assertEqual(result["schema_version"], 1)
        self.assertEqual(nodes["quest:0001"]["chapter"], "chapter:intro")
        self.assertEqual(nodes["task:t001"]["type"], "task")
        self.assertEqual(nodes["task:t001"]["source_type"], "item")
        self.assertEqual(nodes["task:t001"]["item"], "minecraft:oak_log")
        self.assertIn(("chapter:intro", "quest:0001", "contains"), edges)
        self.assertIn(("quest:0001", "task:t001", "has_task"), edges)
        self.assertIn(("quest:0001", "reward:r001", "has_reward"), edges)
        self.assertIn(("quest:0001", "quest:0002", "prerequisite"), edges)

    def test_missing_dependency_is_not_emitted(self):
        result = graph.build_graph({
            "one": {"quests": [{"id": "q1", "dependencies": ["missing"]}]}})
        self.assertFalse(any(e["type"] == "prerequisite"
                             for e in result["edges"]))

    def test_output_is_deterministic(self):
        data = {"z": {"quests": [{"id": "2"}]},
                "a": {"quests": [{"id": "1"}]}}
        self.assertEqual(graph.build_graph(data), graph.build_graph(data))


if __name__ == "__main__":
    unittest.main()
