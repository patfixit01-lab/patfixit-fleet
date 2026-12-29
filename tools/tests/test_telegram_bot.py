"""The bot: who gets an answer, and that it only reads."""
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("telegram_bot", Path(__file__).parents[1] / "telegram_bot.py")
bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)


class Bot(unittest.TestCase):
    def test_a_stranger_gets_nothing(self):
        with mock.patch.object(bot, "telegram") as sent:
            bot.handle({"message": {"chat": {"id": 2}, "text": "/status"}}, "t", 1, Path("none"))
        sent.assert_not_called()

    def test_only_reading_commands_exist(self):
        self.assertEqual(set(bot.COMMANDS), {"/status", "/problems", "/apps"})
        for text in ("/restart jellyfin", "/backup", "hello", ""):
            self.assertEqual(bot.answer(text, Path("none")), bot.HELP)

    def test_missing_fleet_settings_are_said_in_the_chat(self):
        self.assertIn("FLEET_URL", bot.answer("/status", Path("none")))

    def test_a_long_reply_is_split_and_nothing_is_lost(self):
        lines = "".join(f"server: app{n}  running\n" for n in range(500))
        for text in (lines, "x" * (bot.LIMIT * 2 + 5), "short\n" + "y" * bot.LIMIT):
            parts = bot.pieces(text)
            self.assertEqual("".join(parts), text)
            self.assertTrue(all(0 < len(p) <= bot.LIMIT for p in parts))
        self.assertTrue(all(p.endswith("\n") for p in bot.pieces(lines)))

if __name__ == "__main__":
    unittest.main()
