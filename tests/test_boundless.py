import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "questgen"))

import boundless
import snbt


class BoundlessExportTests(unittest.TestCase):
    def test_builds_current_boundless_categories_and_quests(self):
        with tempfile.TemporaryDirectory() as root:
            chapters = os.path.join(root, "chapters")
            os.makedirs(chapters)
            groups_file = os.path.join(root, "chapter_groups.snbt")
            with open(groups_file, "w", encoding="utf-8") as handle:
                handle.write(snbt.dumps({
                    "chapter_groups": [{
                        "id": "group-1",
                        "title": r"§b1 ▪ Tech \& Machines",
                    }]
                }))

            chapter = {
                "title": "Mekanism",
                "icon": "minecraft:iron_ingot",
                "group": "group-1",
                "order_index": 0,
                "quests": [
                    {
                        "id": "quest-1",
                        "title": "Collect iron",
                        "icon": "minecraft:iron_ingot",
                        "description": "Collect four iron ingots.",
                        "tasks": [{
                            "id": "task-1",
                            "type": "item",
                            "item": "minecraft:iron_ingot",
                            "count": 4,
                        }],
                        "rewards": [{
                            "id": "reward-1",
                            "type": "xp",
                            "xp": 30,
                        }],
                    },
                    {
                        "id": "quest-2",
                        "title": "Defeat a zombie",
                        "icon": "minecraft:iron_sword",
                        "dependencies": ["quest-1"],
                        "tasks": [{
                            "id": "task-2",
                            "type": "kill",
                            "entity": "minecraft:zombie",
                            "count": 2,
                        }],
                    },
                ],
            }
            with open(os.path.join(chapters, "mekanism.snbt"), "w", encoding="utf-8") as handle:
                handle.write(snbt.dumps(chapter))

            pack = SimpleNamespace(
                chapters=chapters,
                groups_file=groups_file,
                slug="Example Pack",
            )
            categories, subs, quests, unsupported = boundless._build(pack)

            self.assertEqual(categories[0]["id"], "tech-machines")
            self.assertEqual(categories[0]["name"], "Tech & Machines")
            self.assertEqual(subs[0]["category"], "tech-machines")
            self.assertEqual(subs[0]["id"], "mekanism")
            first = quests[0][2]
            self.assertEqual(first["completion"], {
                "complete": [{"collect": "minecraft:iron_ingot", "count": 4}]
            })
            self.assertEqual(first["reward"], {
                "items": [],
                "exp": "points",
                "count": 30,
            } if False else {"exp": "points", "count": 30})
            second = quests[1][2]
            self.assertEqual(second["dependencies"], ["quest-1"])
            self.assertEqual(second["completion"], {
                "complete": [{"kill": "minecraft:zombie", "count": 2}]
            })
            self.assertFalse(unsupported)


if __name__ == "__main__":
    unittest.main()
