import asyncio
import json
import sqlite3
import unittest

import httpx

from bot import Bot


class RoundTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.word = "Верстак"
        self.fail = False
        self.mid = 0

        def transport(req):
            data = json.loads(req.content)
            method = req.url.path.rsplit("/", 1)[-1]
            self.calls.append((method, data))
            if method == "completions":
                if self.fail:
                    return httpx.Response(503)
                return httpx.Response(200, json={"choices": [{"message": {"content": self.word}}]})
            result = True
            if method == "sendMessage":
                self.mid += 1
                result = {"message_id": self.mid}
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.db = sqlite3.connect(":memory:")
        self.bot = Bot(self.http, "test", "test", "deepseek-test", self.db)
        self.chat = {"id": 123, "type": "private"}

    async def asyncTearDown(self):
        await self.http.aclose()
        self.db.close()

    @property
    def game(self):
        return self.bot.load(123)

    async def say(self, text):
        self.mid += 1
        await self.bot.handle({"message": {"message_id": self.mid, "text": text, "chat": self.chat}})

    def button(self, action):
        game = self.game
        return {"callback_query": {"id": "q", "message": {"message_id": game.screen, "chat": self.chat},
                                   "data": f"{game.version}:{action}"}}

    async def press(self, action):
        await self.bot.handle(self.button(action))

    async def setup_round(self):
        await self.say("/start")
        await self.press("n3")
        await self.say("Ира")
        await self.say("Ира, Лёша")
        self.assertEqual(self.game.names, ["Ира"])
        await self.say("Лёша, Ваня")
        self.assertEqual(self.game.stage, "topics")

    async def test_private_round_and_replay(self):
        await self.setup_round()
        await self.press("custom")
        await self.say("Предметы из Rust")
        await self.bot.jobs[123]
        roles = []
        for turn in range(3):
            old = self.button("show")
            await self.bot.handle(old)
            role = [d for m, d in self.calls if m == "answerCallbackQuery" and d["show_alert"]][-1]["text"]
            roles.append(role)
            self.assertEqual(self.game.stage, "seen")
            await self.press("next")
            await self.bot.handle(old)
            self.assertFalse(self.calls[-1][1]["show_alert"])
        self.assertEqual(sum("Ты шпион" in role for role in roles), 1)
        self.assertEqual(sum(self.word in role for role in roles), 2)
        self.assertEqual(self.game.stage, "talk")
        await self.press("finish")
        await self.press("answer")
        self.assertIn(self.game.names[self.game.spies[0]], self.calls[-1][1]["text"])
        self.assertIn(self.word, self.calls[-1][1]["text"])
        for m, data in self.calls:
            if m in {"sendMessage", "editMessageText"}:
                self.assertNotIn(self.word, str(data))
                self.assertNotIn("Ты шпион", str(data))
        await self.press("again")
        self.assertEqual(self.game.names, ["Ира", "Лёша", "Ваня"])
        self.assertEqual(self.game.stage, "topics")
        self.assertEqual(self.game.recent, [self.word])

    async def test_retry_and_resume(self):
        await self.setup_round()
        self.fail = True
        await self.press("t1")
        await self.bot.jobs[123]
        self.assertEqual(self.game.stage, "retry")
        self.assertEqual(self.game.topic, "Rust")
        self.fail = False
        await self.press("retry")
        await self.bot.jobs[123]
        old = self.button("show")
        self.bot = Bot(self.http, "test", "test", "deepseek-test", self.db)
        await self.say("/resume")
        await self.bot.handle(old)
        self.assertFalse(self.calls[-1][1]["show_alert"])
        self.assertEqual(self.game.stage, "handoff")
        await self.press("show")
        self.assertEqual(self.game.stage, "seen")

    async def test_double_tap_and_interrupted_generation(self):
        await self.setup_round()
        await self.press("t0")
        await self.bot.jobs[123]
        show = self.button("show")
        await asyncio.gather(self.bot.handle(show), self.bot.handle(show))
        alerts = [d for m, d in self.calls if m == "answerCallbackQuery" and d["show_alert"]]
        self.assertEqual(len(alerts), 1)
        game = self.game
        game.go("loading")
        self.bot.save(123, game)
        await self.say("/resume")
        self.assertEqual(self.game.stage, "retry")

    async def test_back_rename_and_spy_count(self):
        await self.say("/start")
        await self.press("n5")
        await self.say("Аня, Боб, Ваня")
        await self.press("back")
        await self.press("edit1")
        await self.press("back")
        await self.press("edit1")
        await self.say("Ваня")  # Duplicate keeps the editor open.
        self.assertEqual(self.game.stage, "edit")
        await self.say("Миша")
        await self.press("continue")
        await self.say("Лёша, Ира")
        await self.press("spies")
        await self.press("spy2")
        await self.press("custom")
        await self.press("back")
        self.assertEqual(self.game.names, ["Аня", "Миша", "Ваня", "Лёша", "Ира"])
        await self.press("t1")
        await self.bot.jobs[123]
        self.assertEqual(len(set(self.game.spies)), 2)
        await self.press("show")
        await self.press("next")
        await self.press("back")
        self.assertEqual(self.game.stage, "restart")
        await self.press("back")
        self.assertEqual(self.game.turn, 1)
        await self.press("back")
        await self.press("resetdeal")
        self.assertEqual(self.game.stage, "topics")
        self.assertEqual(self.game.spies, [])

    async def test_old_game_and_large_answer(self):
        await self.setup_round()
        raw = json.loads(self.db.execute("SELECT data FROM games").fetchone()[0])
        del raw["spies"], raw["spy_count"]
        raw.update(spy=1, stage="handoff", word="Кино", turn=1)
        self.db.execute("UPDATE games SET data=?", (json.dumps(raw),))
        self.assertIn("Ты шпион", self.game.role())
        game = self.game
        game.names = [str(i) + "😀"*28 for i in range(20)]
        game.spies = list(range(19))
        pages = game.answer_pages()
        self.assertTrue(all(len(p.encode("utf-16-le")) <= 400 for p in pages))
        self.assertTrue(all(game.names[i] in "\n".join(pages) for i in game.spies))

    async def test_lobby_without_domain_preserves_names_and_invite(self):
        await self.say("/start")
        await self.press("n3")
        for command in ("/lobby", "/start room_ABC2345"):
            await self.say(command)
            self.assertEqual(self.game.stage, "names")
            self.assertEqual(self.game.names, [])
            self.assertIn("HTTPS", self.calls[-1][1]["text"])
        self.bot.app_url = "https://example.org"
        for command, suffix in (("/lobby", ""), ("/start room_ABC2345", "?room=ABC2345")):
            await self.say(command)
            row = self.calls[-1][1]["reply_markup"]["inline_keyboard"][0]
            self.assertEqual(row[0]["web_app"]["url"], self.bot.app_url + suffix)

    async def test_lobby_in_group_points_to_private_chat(self):
        self.chat["type"] = "supergroup"
        await self.say("/lobby")
        self.assertIn("личный чат", self.calls[-1][1]["text"])
        self.assertIsNone(self.game)

    async def test_player_limits(self):
        await self.say("/start")
        await self.say("2")
        self.assertEqual(self.game.stage, "count")
        await self.say("20")
        await self.say("\n".join(f"Игрок {n}" for n in range(20)))
        self.assertEqual(self.game.stage, "topics")


if __name__ == "__main__":
    unittest.main()
