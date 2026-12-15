"""Home choices from a fresh save, without supplies from a trip."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game


class HomeStartTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(14)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(temp.name))
        slots.start()
        self.addCleanup(slots.stop)
        self.g = Game()
        with redirect_stdout(io.StringIO()):
            self.g.new_game()
        self.play("skip")

    def play(self, *lines):
        with redirect_stdout(io.StringIO()) as out:
            for line in lines:
                cmd, args = parser.parse(line)
                self.assertTrue(parser.is_valid_for_phase(cmd, self.g.state["current_phase"]), line)
                self.g.handle_command(cmd, args)
        return out.getvalue()

    def reload(self):
        self.play("save")
        with redirect_stdout(io.StringIO()):
            self.g = Game()
            self.g.load("tuft")

    def dig(self):
        self.play("switch steward", "build small garden north of junkyard", "north")
        self.assertEqual(len(self.g.skerry.get_garden_plots()), 1)

    def test_vine_to_rope_and_handoff(self):
        self.dig()
        self.play("plant vine")
        self.assertNotIn("tangle_vine_cutting", self.g.current_room().items)
        self.reload()
        self.assertIn("full", self.play("plant tuber"))
        self.assertIn("feral_tuber", self.g.current_room().items)
        self.play("rest", "rest", "rest", "harvest", "craft rope")
        made = self.g.steward.inventory.count("rope")
        self.assertGreater(made, 0)
        self.play("south", "west", "give rope to explorer", "switch explorer")
        self.reload()
        self.assertIn("rope", self.g.explorer.inventory)
        self.assertEqual(self.g.steward.inventory.count("rope"), made - 1)

        self.play("east", "south", "seek white steps")
        self.assertIn("loop", self.play("look at the basket"))
        self.assertIn("tools", self.play("use rope on basket"))
        self.assertNotIn("rope", self.g.explorer.inventory)
        self.reload()
        self.assertIn("still", self.play("look"))
        self.play("take tools", "seek home", "north", "north", "give tools to steward")
        self.assertIn("basic_tools", self.g.steward.inventory)
        self.play("switch steward", "south", "west", "north")
        with patch("engine.dice.skill_check", return_value=(2, 2, [0]*4)):
            self.play("upgrade garden")
        self.reload()
        self.assertEqual(len(self.g.skerry.get_garden_plots()), 4)

    def test_pool_retries_and_no_second_reward(self):
        self.play("east", "south", "seek white steps")
        self.assertIn("basket", self.play("look"))
        self.assertIn("clink", self.play("probe pool"))
        self.assertIn("hand", self.play("pull the basket"))
        self.play("use rope on basket")
        self.assertNotIn("basic_tools", self.g.current_room().items)
        self.g.explorer.inventory.extend(["rope", "rope"])
        self.play("use rope on bell", "north", "use rope on basket", "south")
        self.assertEqual(self.g.explorer.inventory.count("rope"), 2)
        self.play("tie rope to the loop")
        self.reload()
        self.assertIn("gone", self.play("use rope on basket"))
        self.assertEqual(self.g.explorer.inventory.count("rope"), 1)
        self.assertEqual(self.g.current_room().items.count("basic_tools"), 1)
        self.play("take tools")
        self.reload()
        self.play("use rope on pool")
        self.assertNotIn("basic_tools", self.g.current_room().items)

    def test_tuber_grows_back_without_storehouse(self):
        self.assertEqual(parser.parse("dig 1"), ("uproot", ["1"]))
        self.play("switch steward", "dig a garden north of junkyard", "north")
        self.play("take tuber", "plant tuber", *(["rest"] * 11), "harvest")
        self.reload()
        self.assertIn("Food at home", self.play("check stores"))
        self.assertEqual(self.g.skerry.food_stores[0]["item_id"], "feral_tuber_harvest")
        first = self.g.skerry.food_stores[0]["quantity"]
        self.play(*(["rest"] * 11), "harvest")
        self.assertGreater(sum(b["quantity"] for b in self.g.skerry.food_stores), first)

    def test_first_plot_only_and_upgrade(self):
        self.dig()
        self.play("plant vine", "build small garden south of junkyard")
        self.reload()
        self.assertEqual(len(self.g.skerry.gardens), 1)
        self.g.steward.inventory.append("basic_tools")
        with patch("engine.dice.skill_check", return_value=(2, 2, [0]*4)):
            self.play("upgrade garden")
        self.reload()
        self.assertEqual(len(self.g.skerry.get_garden_plots()), 4)
        self.assertTrue(self.g.skerry.get_plot(1)["plant"])
        self.assertEqual(self.g.current_room().garden_level, 0)

    def test_existing_world_learns_recipe_once(self):
        self.g.state["recipes"].pop("vine_rope")
        self.g.state["discovered_recipes"].remove("vine_rope")
        self.reload()
        self.reload()
        self.assertEqual(self.g.state["recipes"]["vine_rope"]["result"], "rope")
        self.assertEqual(self.g.state["discovered_recipes"].count("vine_rope"), 1)
