"""Regression tests for the first trip. Never use a player's saves."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from main import Game
from engine import parser, save


class AlphaTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(17)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)
        quiet = redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.g = Game()
        self.g.new_game()
        self.play("skip")
        self.g.state["explorer_location"] = "skerry_landing"
        self.art = self.g.state["zone_artifacts"]["debris_field"]
        self.name = self.g.artifacts_db[self.art]["name"]

    def play(self, *lines):
        for line in lines:
            cmd, args = parser.parse(line)
            self.assertTrue(parser.is_valid_for_phase(cmd, self.g.state["current_phase"]), line)
            self.g.handle_command(cmd, args)

    def carry(self):
        self.g.explorer.add_to_inventory(self.art)
        self.g._move_artifact(self.art, "inventory", "explorer")

    def test_skip_and_early_quit_preserve_saves(self):
        self.g.state["day"] = 12
        self.play("save")
        for lines in [("skip", "quit"), ("quit",)]:
            self.g = Game()
            self.g.new_game()
            self.play(*lines)
        self.assertEqual(len(save.list_saves()), 3)
        self.assertEqual(save.load_game("tuft")["day"], 12)

    def test_failed_write_keeps_last_save(self):
        self.play("save")
        self.g.state["bad"] = object()
        with self.assertRaises(TypeError):
            self.play("save")
        self.assertEqual(save.load_game("tuft")["day"], 1)
        self.assertEqual(len(list(save.SAVE_DIR.iterdir())), 1)

    def test_no_switch_during_fight(self):
        g = self.g
        g.state["explorer_location"] = "df_cargo_bay"
        g._start_combat("rat_swarm")
        g.explorer.take_stress(2)
        self.play("switch miria")
        self.assertTrue(g.in_combat)
        self.assertEqual(g.combat_target, "rat_swarm")
        self.assertEqual(g.state["current_phase"], "explorer")
        self.assertTrue(any(g.explorer.stress))

    def test_switch_away_from_home(self):
        g = self.g
        g.state["explorer_location"] = "df_entrance"
        g.state["recruited_npcs"] = ["emmy"]
        npc = g.npcs_db["emmy"]
        npc.update(location="df_entrance", following=True)
        self.play("switch miria")
        self.assertEqual(g.agents_db["sevarik"]["location"], "df_entrance")
        self.assertEqual(npc["location"], "df_entrance")
        self.assertTrue(npc["following"])
        self.play("switch sevarik", "seek home", "switch miria")
        self.assertEqual(npc["location"], "skerry_central")

    def test_keep_and_store_count_once(self):
        self.carry()
        self.play("keep " + self.name, "keep " + self.name, "drop all", "save")
        self.g = Game()
        self.g.load("tuft")
        self.play("take " + self.name, "keep " + self.name)
        self.assertIn(self.art, self.g.explorer.inventory)
        self.assertEqual(self.g.state["zones_cleared"], 1)

    def test_field_drops(self):
        self.carry()
        self.play("seek dead ship")
        for what in [self.name, "all"]:
            self.play("drop " + what)
            self.assertNotIn(self.art, self.g.explorer.inventory)
            self.assertFalse(self.g._is_zone_depleted("debris_field"))
            self.play("take " + self.name)
            self.assertIn(self.art, self.g.explorer.inventory)
        self.assertEqual(self.g.state["zones_cleared"], 0)

    def test_noticing_does_not_grant_possession(self):
        self.g.state["artifacts_status"][self.art] = "discovered"
        self.play("keep " + self.name, "feed " + self.name)
        self.assertEqual(self.g.state["zones_cleared"], 0)
        self.assertNotIn(self.art, self.g.explorer.inventory)

    def test_beacon_round_trip_and_reload(self):
        self.carry()
        self.play("keep " + self.name, "seek dead ship")
        self.assertEqual(self.g.current_room().id, "skerry_landing")
        self.g.seed.feed(160)
        self.g.explorer.add_to_inventory("signal_beacon")
        self.play("seek dead ship", "place beacon", "north")
        self.assertEqual(self.g.current_room().id, "df_entrance")
        self.assertIn("debris_field", self.g.state["beacons"])
        self.play("seek home", "switch miria", "seek debris", "north", "save")
        self.g = Game()
        self.g.load("tuft")
        self.assertEqual(self.g.current_room().id, "df_cargo_bay")
        self.assertFalse(self.g.current_room().enemies)
        self.play("take wire", "seek home")
        self.assertIn("wire", self.g.steward.inventory)
        self.assertEqual(self.g.current_room().zone, "skerry")
        self.play("switch sevarik", "seek dead ship", "reclaim beacon")
        self.assertFalse(self.g.state["beacons"])
        self.assertIn("signal_beacon", self.g.explorer.inventory)

    def test_legacy_clear(self):
        self.carry()
        self.play("keep " + self.name)
        self.g.state.pop("cleared_zones")
        self.g.state["unloaded_zones"] = ["debris_field"]
        self.play("save")
        self.g = Game()
        self.g.load("tuft")
        self.assertIn("df_cargo_bay", self.g.rooms)
        self.play("drop all")
        self.assertEqual(self.g.state["zones_cleared"], 1)

    def test_safe_spawns(self):
        for seed in range(50):
            random.seed(seed)
            state = save.new_game_state()
            for zone in state["zones"].values():
                for room in zone["rooms"]:
                    for npc in room["npcs"]:
                        self.assertFalse(room["enemies"], room["id"])
                        self.assertEqual(state["npcs"][npc]["location"], room["id"])

    def test_full_tutorial_through_first_trip(self):
        self.g = Game()
        steps = ["2", "bond", "Fern", "look", "invoke trash", "scavenge", "scavenge",
                 "east", "north", "check skerry", "switch focus to sevarik",
                 "south", "south", "seek dead ship", "seek home", "quit"]
        with patch("builtins.input", side_effect=steps):
            self.g.start()
        state = save.load_game("fern")
        self.assertTrue(state["tutorial_complete"])
        self.assertEqual(state["explorer_location"], "skerry_landing")
        self.assertEqual(state["day"], 2)

    def test_combat_survives_reload(self):
        self.g.state["explorer_location"] = "df_cargo_bay"
        self.g._start_combat("rat_swarm")
        self.g.explorer.take_stress(2)
        self.play("quit")
        self.g = Game()
        self.g.load("tuft")
        self.play("switch miria")
        self.assertTrue(self.g.in_combat)
        self.assertEqual(self.g.combat_target, "rat_swarm")
        self.assertTrue(any(self.g.explorer.stress))
        self.assertEqual(self.g.state["current_phase"], "explorer")

    def test_temporary_enemy_survives_reload(self):
        self.g.state["explorer_location"] = "vw_greenhouse"
        self.g._lira_attacks(self.g.current_room())
        self.play("quit")
        self.g = Game()
        self.g.load("tuft")
        self.assertEqual(self.g.enemies_db[self.g.combat_target]["name"], "Lira")

    def test_earned_beacon_trip(self):
        # Replay player input from a fresh start. No inventory or skill edits.
        random.seed(0)
        self.g = Game()
        # Choose New Game after the fixture's initial save.
        steps = [
            "2", "skip", "east", "south", "seek dead ship", "recruit varis", "WHEEDLE",
            "WHEEDLE", "WHEEDLE", "APPEAL", "APPEAL", "APPEAL", "SUGGEST", "SUGGEST",
            "SUGGEST", "SUGGEST", "SUGGEST", "DESCRIBE", "WHEEDLE", "WHEEDLE", "WHEEDLE",
            "WHEEDLE", "DESCRIBE", "SUGGEST", "SUGGEST", "SUGGEST", "SUGGEST", "DESCRIBE",
            "WHEEDLE", "DESCRIBE", "WHEEDLE", "WHEEDLE", "WHEEDLE", "WHEEDLE", "DESCRIBE",
            "SUGGEST", "SUGGEST", "SUGGEST", "SUGGEST", "SUGGEST", "APPEAL", "take all",
            "scavenge", "scavenge", "seek home", "seek cold", "take all", "seek home",
            "seek hungry", "take all", "seek home", "drop materials", "switch miria", "south",
            "south", "take all", "north", "west", "invoke trash", "scavenge", "scavenge",
            "scavenge", "rest", "south", "west", "invoke trash", "scavenge", "scavenge",
            "scavenge", "rest", "south", "west", "invoke trash", "scavenge", "scavenge",
            "scavenge", "craft basic tools", "build workshop north of junkyard", "north",
            "invoke right tool", "craft signal beacon", "south", "east", "south",
            "drop signal beacon", "assign varis salvage", "switch sevarik",
            "take signal beacon", "save", "seek dead ship", "north", "attack rat_swarm",
            "north", "attack hound_of_annwn", "attack hound_of_annwn", "accept",
            "attack hound_of_annwn", "take Stabilization Engine", "south", "south",
            "seek home", "keep Stabilization Engine", "seek dead ship", "place beacon",
            "seek home", "switch miria", "seek debris", "north", "take wire", "seek home",
            "save", "quit",
        ]
        with patch("builtins.input", side_effect=steps):
            self.g.start()
        self.g = Game()
        self.g.load("tuft-2")
        self.assertEqual(self.g.state["day"], 9)
        self.assertEqual(self.g.npcs_db["varis"]["assignment"], "salvage")
        self.assertIn("skerry_workshop", self.g.rooms)
        self.assertEqual(self.g.state["beacons"], {"debris_field": "df_entrance"})
        self.assertEqual(self.g.current_room().id, "skerry_landing")
        self.assertIn("wire", self.g.steward.inventory)

    def test_steward_can_afford_return(self):
        self.g.state["beacons"] = {"debris_field": "df_entrance"}
        self.g.seed.motes = 2
        self.play("switch miria", "seek debris")
        self.assertEqual(self.g.current_room().zone, "skerry")
        self.assertEqual(self.g.seed.motes, 2)
        self.g.seed.motes = 3
        self.play("seek debris", "rest")
        self.assertEqual(self.g.current_room().id, "df_entrance")
        self.play("seek home")
        self.assertEqual(self.g.current_room().id, "skerry_landing")
        self.assertTrue(self.g.seed.alive)
        self.assertEqual(self.g.seed.motes, 1)

    def test_failed_craft_uses_room_material(self):
        room = self.g.current_room()
        room.items.extend(["metal_scraps", "metal_scraps", "wire"])
        with patch("commands.building.dice.skill_check", return_value=(0, -2, [0]*4)):
            self.play("craft basic tools")
        self.assertEqual(room.items.count("metal_scraps"), 1)
        self.assertIn("wire", room.items)
