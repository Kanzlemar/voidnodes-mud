"""The first trip must work without a walkthrough or a prescribed route."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import save
from main import Game


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)

    def run_game(self, *commands):
        with redirect_stdout(io.StringIO()) as out, patch("builtins.input", side_effect=commands):
            Game().start()
        return out.getvalue()

    def test_free_walk_and_resume(self):
        opening = self.run_game("look", "bond", "Ash", "west", "check skerry",
                                "east", "north", "quit")
        state = save.load_game("ash")
        self.assertEqual(state["tutorial_step"], "handoff")
        resumed = self.run_game("1", "switch explorer", "south", "south", "quit")
        self.assertEqual(save.load_game("ash")["explorer_location"], "skerry_landing")
        for spoiler in ("INVOKE TRASH", "go south twice", "Type CHECK SKERRY",
                        "White Steps in the Sun", "SEEK DEAD", "Try INVOKE"):
            self.assertNotIn(spoiler, opening + resumed)

    def test_requested_hint_and_skip(self):
        output = self.run_game("hint", "skip", "quit")
        self.assertIn("You come to awareness in a sea of emptiness,", output)
        self.assertIn("BOND lets the thread take hold.", output)
        self.assertTrue(save.load_game("tuft")["tutorial_complete"])

    def test_open_eyes_after_naming(self):
        from engine.parser import parse

        for line in ("open eyes", "Open my eyes", "OPEN  YOUR EYES"):
            self.assertEqual(parse(line), ("look", []))
        self.assertNotEqual(parse("open chest"), ("look", []))
        text = self.run_game("bond", "Ash", "open eyes", "quit")
        response = text.split("Open your eyes.", 1)[1]
        self.assertIn("The Junkyard", response)
        self.assertNotIn("Unknown command", response)

    def test_old_practice_save(self):
        self.run_game("bond", "Bee", "quit")
        state = save.load_game("bee")
        state["tutorial_step"] = "invoke_practice"
        state["artifacts"]["wax_feather"]["discovery_text"] += " Try TAKE FEATHER."
        save.save_game(state)
        output = self.run_game("1", "east", "north", "switch explorer", "quit")
        self.assertNotIn("INVOKE TRASH", output)
        state = save.load_game("bee")
        self.assertTrue(state["tutorial_complete"])
        self.assertNotIn("TAKE FEATHER", state["artifacts"]["wax_feather"]["discovery_text"])
