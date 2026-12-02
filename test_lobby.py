import asyncio
import hashlib
import hmac
import json
import sqlite3
import time
import unittest
from urllib.parse import urlencode
from unittest.mock import AsyncMock

from aiohttp.test_utils import TestClient, TestServer
from lobby import application, Rooms


def auth(uid):
    fields = {"auth_date": str(int(time.time())), "user": json.dumps({"id": uid, "first_name": f"Игрок {uid}"})}
    key = hmac.digest(b"WebAppData", b"test", "sha256")
    message = "\n".join(f"{k}={fields[k]}" for k in sorted(fields)).encode()
    fields["hash"] = hmac.new(key, message, hashlib.sha256).hexdigest()
    return urlencode(fields)


class Multiplayer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(":memory:")
        self.rooms = Rooms(self.db, AsyncMock(return_value="Верстак"), "example_bot")
        self.client = TestClient(TestServer(application(self.rooms, "test")))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.db.close()

    async def api(self, uid, action, room=None, status=200, **data):
        if room:
            data.update(code=room["code"], token=room["token"])
        response = await self.client.post("/api/"+action, json=data, headers={"X-Telegram-Init-Data": auth(uid)})
        result = await response.json()
        self.assertEqual(response.status, status, result)
        return result

    async def populate(self):
        room = (await self.api(1, "create"))["room"]
        for uid in [2, 3]:
            room = (await self.api(uid, "join", code=room["code"]))["room"]
        return room

    async def test_round(self):
        room = await self.populate()
        await self.api(2, "topic", room, status=403, topic="Кино")
        await self.api(1, "topic", room, topic="Rust")
        room = (await self.api(1, "start", room))["room"]
        self.assertNotIn("Верстак", str(room))
        self.assertNotIn("spy", room)
        await self.api(4, "join", code=room["code"], status=409)
        await self.api(4, "role", room, status=403)
        roles = [await self.api(uid, "role", room) for uid in (1,2,3)]
        self.assertEqual(sum(r["spy"] for r in roles), 1)
        self.assertEqual([r["word"] for r in roles if r["spy"]], [None])
        self.assertEqual(sum(r["word"] == "Верстак" for r in roles), 2)
        room = (await self.api(1, "voting", room))["room"]
        await self.api(1, "vote", room, target="2")
        await self.api(1, "vote", room, target="3", status=409)
        await self.api(2, "vote", room, target="3")
        room = (await self.api(3, "vote", room, target="1"))["room"]
        self.assertEqual(room["result"]["outcome"], "Голоса разделились")
        self.assertEqual(room["result"]["word"], "Верстак")
        room = (await self.api(1, "again", room))["room"]
        self.assertEqual(room["phase"], "waiting")
        self.assertNotIn("result", room)

    async def test_departure_during_generation(self):
        room = await self.populate()
        entered, release = asyncio.Event(), asyncio.Event()
        async def slow(topic, recent):
            entered.set()
            await release.wait()
            return "Слово"
        self.rooms.word = slow
        start = asyncio.create_task(self.api(1, "start", room, status=409))
        await entered.wait()
        loading = (await self.api(1, "state"))["room"]
        await self.api(1, "leave", loading)
        release.set()
        await start
        remaining = (await self.api(2, "state"))["room"]
        self.assertTrue(remaining["host"])
        self.assertEqual(remaining["phase"], "waiting")
        self.assertEqual(len(remaining["members"]), 2)

    async def test_bad_auth_and_failed_river(self):
        response = await self.client.post("/api/create", json={}, headers={"X-Telegram-Init-Data": "hash=no"})
        self.assertEqual(response.status, 401)
        room = await self.populate()
        self.rooms.word.side_effect = ValueError()
        await self.api(1, "start", room, status=503)
        room = (await self.api(1, "state"))["room"]
        self.assertEqual(room["phase"], "waiting")

    async def test_settings_back_and_multiple_spies(self):
        room = await self.populate()
        await self.api(4, "join", code=room["code"])
        await self.api(2, "spies", room, count=2, status=403)
        await self.api(1, "spies", room, count=4, status=400)
        await self.api(1, "spies", room, count=2)
        room = (await self.api(2, "rename", room, name="Ваня"))["room"]
        self.assertEqual(next(m["name"] for m in room["members"] if m["me"]), "Ваня")
        room = (await self.api(1, "start", room))["room"]
        roles = {str(uid): await self.api(uid, "role", room) for uid in range(1, 5)}
        spies = [uid for uid, role in roles.items() if role["spy"]]
        self.assertEqual(len(spies), 2)
        self.assertTrue(all(roles[uid]["word"] is None for uid in spies))
        room = (await self.api(1, "voting", room))["room"]
        await self.api(2, "rewind", room, status=403)
        await self.api(1, "vote", room, targets=["2","2"], status=409)
        await self.api(1, "vote", room, targets=["2","3"])
        self.assertFalse((await self.api(1, "unvote", room))["room"]["voted"])
        room = (await self.api(1, "rewind", room))["room"]
        self.assertEqual(room["phase"], "playing")
        room = (await self.api(1, "voting", room))["room"]
        for uid in roles:
            targets = [i for i in spies if i != uid]
            if len(targets) < 2:
                targets.append(next(i for i in roles if i not in spies))
            room = (await self.api(int(uid), "vote", room, targets=targets))["room"]
        self.assertEqual(set(room["result"]["spyIds"]), set(spies))
        self.assertEqual(room["result"]["outcome"], "Шпионов раскрыли!")
        room = (await self.api(1, "rewind", room))["room"]
        self.assertEqual(room["phase"], "waiting")
        await self.api(4, "leave", room)
        await self.api(3, "leave", room)
        self.assertEqual((await self.api(1, "state"))["room"]["spyCount"], 1)

    async def test_old_lobby_votes(self):
        room = await self.populate()
        raw = self.rooms.get(room["code"])
        raw.update(phase="voting", spy="2", word="Верстак", votes={"1":"2", "2":"3"})
        del raw["spies"], raw["spy_count"]
        with self.db:
            self.rooms.save(room["code"], raw)
        room = (await self.api(3, "vote", room, target="2"))["room"]
        self.assertEqual(room["result"]["spyIds"], ["2"])

    async def test_ballot_revision_and_public_tally(self):
        room = await self.populate()
        room = (await self.api(1, "start", room))["room"]
        room = (await self.api(1, "voting", room))["room"]
        await self.api(1, "vote", room, targets=["2"], replace=True, status=409)
        receipt = (await self.api(1, "vote", room, targets=["2"]))["room"]
        self.assertEqual(receipt["myVote"], ["2"])
        guest = (await self.api(2, "state"))["room"]
        self.assertEqual(guest["myVote"], [])
        self.assertEqual(guest["votes"], 1)
        self.assertNotIn("result", guest)

        revision = (await self.api(1, "vote", room, targets=["3"], replace=True))["room"]
        self.assertEqual(revision["myVote"], ["3"])
        self.assertEqual(revision["votes"], 1)
        await self.api(2, "vote", room, targets=["3"])
        await self.api(3, "vote", room, targets=["2"])
        result = (await self.api(1, "state"))["room"]
        self.assertEqual(result["result"]["counts"], {"1": 0, "2": 1, "3": 2})
        self.assertNotIn("myVote", result)
        await self.api(1, "vote", room, targets=["2"], replace=True, status=409)
