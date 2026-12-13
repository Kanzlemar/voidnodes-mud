"""Garden tests use a private save folder and never touch a player's world."""
import copy
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import farming, parser, save, subtasks
from main import Game


class GardenTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(27)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(temp.name))
        slots.start()
        self.addCleanup(slots.stop)
        self.out = io.StringIO()
        quiet = redirect_stdout(self.out)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.g = Game()
        self.g.new_game()
        self.play("skip", "switch steward")
        self.g.state["recruited_npcs"] = ["emmy"]
        self.g.npcs_db["emmy"]["recruited"] = True
        self.g.steward.inventory.extend(["basic_tools", "feral_tuber", "reef_grain",
                                         "biodome_wheat", "tangle_vine_cutting"])
        self.play("build garden north of junkyard")
        self.assertTrue(self.g.skerry.has_structure("garden"))

    def play(self, *lines):
        for line in lines:
            cmd, args = parser.parse(line)
            self.assertTrue(parser.is_valid_for_phase(cmd, self.g.state["current_phase"]), line)
            self.g.handle_command(cmd, args)

    def reload(self):
        self.play("save")
        self.g = Game()
        self.g.load("tuft")

    def plant(self, n):
        return self.g.skerry.get_plot(n)["plant"]

    def test_cross_siblings_through_drop_and_save(self):
        self.play("plant reef 1", "plant wheat 2", "select 1 for speed")
        roll = random.randint
        with patch.object(random, "randint", side_effect=lambda a, b: 3 if b == 3 else roll(a, b)):
            self.play("cross 1 with 2")
        packets = copy.deepcopy(self.g.state["seed_packets"])
        self.assertGreater(len(packets), 1)
        self.assertNotIn("s001", farming.load_specimens())
        self.play("drop s002", "look")
        self.assertIn("[S002]", self.out.getvalue())
        self.reload()
        self.play("take s002", "probe s002", "plant s002 1", "plant s001 2")
        self.reload()
        for n, key in [(1, "s002"), (2, "s001")]:
            plant = self.plant(n)
            for field in ("generation", "traits", "hidden_traits", "specimen_id"):
                self.assertEqual(plant[field], packets[key][field])
            self.assertEqual(plant["generation"], 2)
            self.assertNotIn(key, self.g.state["seed_packets"])
        self.play("cross pollinate 1 with 2", "plant s004 3")
        self.assertEqual(self.plant(3)["generation"], 3)

    def test_bad_cross_does_not_destroy_plants(self):
        self.play("plant reef 1", "plant wheat 2", "cross 1 with 1", "cross 1 or 2", "cross 1 with ²")
        self.assertTrue(self.plant(1) and self.plant(2))
        self.assertEqual(parser.parse("cross void"), ("enter", ["void"]))

    def test_selected_clone_and_bank_are_independent(self):
        self.g.skerry.structures.append("storehouse")
        self.play("plant vine 1", "select 1 for speed", "clone 1", "bank 1")
        traits = copy.deepcopy(self.plant(1)["traits"])
        self.play("select 1 for nutrition")
        self.assertNotEqual(self.plant(1)["traits"], traits)
        self.reload()
        self.play("withdraw 1", "plant s002 1", "plant s002 2", "plant s001 3")
        self.assertEqual(self.plant(2)["traits"], traits)
        self.assertEqual(self.plant(3)["traits"], traits)
        self.assertFalse(self.g.state["seed_packets"])

    def test_recruited_gardener_plants_saved_line(self):
        self.play("plant reef 1", "plant wheat 2", "plant vine 3", "cross-pollinate 1 with 2")
        self.reload()
        original = self.g.state["seed_packets"]["s001"]
        room = self.g.rooms["skerry_garden"]
        subtasks._handler_plant_seeds(self.g, room, {}, 1)
        self.assertEqual(self.plant(1)["traits"], original["traits"])
        self.assertEqual(self.plant(1)["generation"], 2)
        self.assertNotIn("s001", self.g.steward.inventory)
        self.assertNotIn("s001", self.g.state["seed_packets"])

    def test_unstaffed_crops_grow_and_keep_distinct_food_values(self):
        self.g.steward.inventory.append("reef_grain")
        self.play("plant reef 1", "plant reef 2", "select 1 for nutrition")
        self.play("rest")
        self.assertEqual(self.plant(1)["growth"], 1)
        for _ in range(self.plant(1)["growth_needed"] - 1):
            self.play("rest")
        self.play("harvest")
        self.assertIsNone(self.plant(1))
        self.assertIsNone(self.plant(2))
        food = self.g.skerry.food_stores
        self.assertEqual({e["calories"] for e in food if e["name"] == "Reef Grain"}, {70, 80})
