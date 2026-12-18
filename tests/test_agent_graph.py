import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "questgen"))
import agent_graph, snbt

class AgentGraphTests(unittest.TestCase):
    def test_recipe_edges_cross_chapters(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); chapters = root / "chapters"; chapters.mkdir()
            (chapters / "questgen_minecraft.snbt").write_text(snbt.dumps({"quests": [
                {"id": "iron", "title": "Collect iron", "tasks": [{"type": "item", "item": "minecraft:iron_ingot"}]}]}), encoding="utf-8")
            (chapters / "questgen_tech.snbt").write_text(snbt.dumps({"quests": [
                {"id": "machine", "title": "Build machine", "tasks": [{"type": "item", "item": "tech:machine"}]}]}), encoding="utf-8")
            snapshot = root / "registry.json"
            snapshot.write_text(json.dumps({"recipes": [{"id": "tech:machine", "result": "tech:machine",
                "ingredients": [["minecraft:iron_ingot"]]}]}), encoding="utf-8")
            result = agent_graph.build_graph(snapshot, chapters)
            self.assertEqual(result["graph"]["edge_count"], 1)
            edge = result["graph"]["edges"][0]
            self.assertEqual((edge["from"], edge["to"]), ("iron", "machine"))
            self.assertEqual(result["graph"]["topological_order"], ["iron", "machine"])
            self.assertTrue(result["validation"]["valid"])

if __name__ == "__main__": unittest.main()
