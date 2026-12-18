"""Riven Launcher instance discovery."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "questgen"))
import config


class RivenDiscoveryTests(unittest.TestCase):
    def test_discovers_instance_game_directory_and_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            instances = os.path.join(tmp, "instances")
            instance = os.path.join(instances, "my-modpack")
            game = os.path.join(instance, "minecraft")
            os.makedirs(game)
            with open(os.path.join(instance, "instance.json"), "w", encoding="utf-8") as f:
                json.dump({"format": 1, "name": "My Modpack", "minecraft": "1.21.1",
                           "loader": {"type": "neoforge", "version": "21.1.1"}}, f)

            found = config.riven_instances(instances)

            self.assertEqual(list(found), ["my-modpack"])
            self.assertEqual(found["my-modpack"]["root"], game)
            self.assertEqual(found["my-modpack"]["metadata"]["minecraft"], "1.21.1")

    def test_game_dir_accepts_riven_instance_root_without_mods_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = os.path.join(tmp, "my-modpack")
            game = os.path.join(instance, "minecraft")
            os.makedirs(game)
            with open(os.path.join(instance, "instance.json"), "w", encoding="utf-8") as f:
                json.dump({"format": 1, "minecraft": "1.21.1"}, f)

            self.assertEqual(config.game_dir(instance), game)
            self.assertEqual(config.game_dir(game), game)

    def test_ignores_invalid_instance_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = os.path.join(tmp, "broken")
            os.makedirs(os.path.join(instance, "minecraft", "mods"))
            with open(os.path.join(instance, "instance.json"), "w", encoding="utf-8") as f:
                f.write("not json")

            self.assertEqual(config.riven_instances(tmp), {})


if __name__ == "__main__":
    unittest.main()
