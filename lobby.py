"""Telegram-authenticated multiplayer rooms for the single-process bot."""
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import time
from urllib.parse import parse_qsl

from aiohttp import web
import httpx

from game import TOPICS, choose_spies, clean, nonce, spy_limit

ROOT = Path(__file__).resolve().parent
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class Problem(Exception):
    def __init__(self, message, status=409):
        self.message, self.status = message, status


def identity(raw, token):
    try:
        pairs = parse_qsl(raw, strict_parsing=True, max_num_fields=32)
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError()
        signature = data.pop("hash")
        key = hmac.digest(b"WebAppData", token.encode(), "sha256")
        content = "\n".join(f"{k}={data[k]}" for k in sorted(data))
        expected = hmac.new(key, content.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature) or not -60 <= time.time() - int(data["auth_date"]) <= 86400:
            raise ValueError()
        user = json.loads(data["user"])
        if type(user["id"]) is not int or user["id"] <= 0:
            raise ValueError()
        return str(user["id"]), clean(user["first_name"][:36], 36)
    except (KeyError, TypeError, AttributeError, ValueError):
        raise Problem("Открой игру заново через Telegram.", 401) from None


class Rooms:
    def __init__(self, db, word, username):
        self.db, self.word, self.username = db, word, username
        db.executescript("""
            CREATE TABLE IF NOT EXISTS rooms(code TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS seats(uid TEXT PRIMARY KEY, code TEXT NOT NULL);
        """)
        for code, raw in db.execute("SELECT code, data FROM rooms").fetchall():
            room = json.loads(raw)
            if room["phase"] == "loading":
                self.reset(room)
                with self.db:
                    self.save(code, room)

    def save(self, code, r):
        self.db.execute("INSERT OR REPLACE INTO rooms VALUES (?,?)", (code, json.dumps(r, ensure_ascii=False)))

    def get(self, code):
        row = self.db.execute("SELECT data FROM rooms WHERE code=?", (code,)).fetchone()
        if not row:
            return None
        r = json.loads(row[0])
        legacy = r.pop("spy", "")
        r.setdefault("spies", [legacy] if legacy else [])
        r.setdefault("spy_count", 1)
        r["votes"] = {uid: [v] if isinstance(v, str) else v for uid, v in r["votes"].items()}
        return r

    def seat(self, uid):
        row = self.db.execute("SELECT code FROM seats WHERE uid=?", (uid,)).fetchone()
        return row[0] if row else None

    def reset(self, r):
        r.pop("spy", None)
        r.setdefault("spy_count", 1)
        r.update(phase="waiting", token=nonce(), word="", spies=[], votes={})

    def view(self, uid, code, r):
        if not r:
            return {"room": None, "topics": TOPICS}
        data = {"code": code, "host": r["host"] == uid, "phase": r["phase"], "topic": r["topic"],
                "members": [{"id": i, "name": name, "leader": i == r["host"], "me": i == uid}
                            for i, name in r["members"].items()],
                "spyCount": r["spy_count"], "maxSpies": spy_limit(len(r["members"])),
                "round": r["round"], "token": r["token"], "voted": uid in r["votes"],
                "votes": len(r["votes"]), "invite": f"https://t.me/{self.username}?start=room_{code}"}
        if r["phase"] == "voting":
            data["myVote"] = r["votes"].get(uid, [])
        if r["phase"] == "result":
            counts = {i: sum(i in ballot for ballot in r["votes"].values()) for i in r["members"]}
            ranked = sorted(counts, key=counts.get, reverse=True)
            k = r["spy_count"]
            found = set(ranked[:k]) == set(r["spies"])
            tied = counts[ranked[k-1]] == counts[ranked[k]]
            outcome = "Шпионов раскрыли!" if k > 1 else "Шпиона раскрыли!"
            if tied:
                outcome = "Голоса разделились"
            elif not found:
                outcome = "Шпионы ускользнули!" if k > 1 else "Шпион ускользнул!"
            data["result"] = {"word": r["word"], "spyIds": r["spies"], "outcome": outcome, "counts": counts}
            if k == 1:
                data["result"].update(spyId=r["spies"][0], spy=r["members"][r["spies"][0]])
        return {"room": data, "topics": TOPICS}

    def lobby(self, uid, name, action, body):
        current = self.seat(uid)
        if action == "state":
            return self.view(uid, current, self.get(current))
        if action == "join":
            code = str(body.get("code", "")).strip().upper()
            r = self.get(code)
            if not r:
                raise Problem("Такого лобби нет. Проверь код.", 404)
            if current == code:
                return self.view(uid, code, r)
            if current:
                raise Problem("Сначала выйди из текущего лобби.")
            if r["phase"] != "waiting" or len(r["members"]) >= 20:
                raise Problem("Раунд уже начался или лобби заполнено.")
        else:
            if current:
                return self.view(uid, current, self.get(current))
            while True:
                code = "".join(secrets.choice(ALPHABET) for _ in range(7))
                if not self.get(code):
                    break
            r = {"host": uid, "members": {}, "topic": TOPICS[0], "round": 0, "recent": []}
            self.reset(r)
        r["members"][uid] = name
        with self.db:
            self.db.execute("INSERT INTO seats VALUES (?,?)", (uid, code))
            self.save(code, r)
        return self.view(uid, code, r)

    async def action(self, uid, name, action, body):
        if action in ("state", "create", "join"):
            return self.lobby(uid, name, action, body)
        code = self.seat(uid)
        r = self.get(code)
        if not r or code != body.get("code"):
            raise Problem("Ты уже не в этом лобби.", 403)
        if r["token"] != body.get("token"):
            raise Problem("Экран устарел. Обновляем лобби.")
        phase = r["phase"]
        if action in ("topic", "start", "voting", "again", "spies", "rewind") and r["host"] != uid:
            raise Problem("Это может сделать только ведущий.", 403)
        if action == "leave":
            del r["members"][uid]
            with self.db:
                self.db.execute("DELETE FROM seats WHERE uid=?", (uid,))
                if r["members"]:
                    r["spy_count"] = min(r["spy_count"], spy_limit(len(r["members"])))
                    if uid == r["host"]:
                        r["host"] = next(iter(r["members"]))
                    if phase != "waiting":
                        self.reset(r)
                    self.save(code, r)
                else:
                    self.db.execute("DELETE FROM rooms WHERE code=?", (code,))
            return self.view(uid, None, None)
        if action == "topic" and phase == "waiting":
            topic = body.get("topic")
            if not isinstance(topic, str):
                raise Problem("Введи тему.", 400)
            try:
                r["topic"] = clean(topic, 80)
            except ValueError as e:
                raise Problem(str(e), 400) from None
        elif action == "rename" and phase == "waiting":
            new_name = body.get("name")
            if not isinstance(new_name, str):
                raise Problem("Введи имя.", 400)
            try:
                r["members"][uid] = clean(new_name, 36)
            except ValueError as e:
                raise Problem(str(e), 400) from None
        elif action == "spies" and phase == "waiting":
            k = body.get("count")
            if type(k) is not int or not 1 <= k <= spy_limit(len(r["members"])):
                raise Problem("Оставь в игре хотя бы одного мирного игрока.", 400)
            r["spy_count"] = k
        elif action == "rewind" and phase in {"loading", "playing", "voting", "result"}:
            if phase == "voting":
                r.update(phase="playing", votes={}, token=nonce())
            else:
                self.reset(r)
        elif action == "unvote" and phase == "voting":
            r["votes"].pop(uid, None)
        elif action == "start" and phase == "waiting":
            if len(r["members"]) < 3:
                raise Problem("Нужно хотя бы три игрока.")
            r.update(phase="loading", token=nonce())
            version = r["token"]
            with self.db:
                self.save(code, r)
            try:
                word = await self.word(r["topic"], r["recent"])
            except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError):
                latest = self.get(code)
                if latest and latest["token"] == version:
                    self.reset(latest)
                    with self.db:
                        self.save(code, latest)
                raise Problem("River не прислал слово. Попробуй ещё раз.", 503) from None
            r = self.get(code)
            if not r or r["token"] != version:
                raise Problem("Состав лобби изменился. Начните новый раунд.")
            r.update(phase="playing", word=word, spies=choose_spies(r["members"], r["spy_count"]),
                     round=r["round"]+1, recent=(r["recent"]+[word])[-12:], token=nonce())
        elif action == "role" and phase == "playing":
            return {"spy": uid in r["spies"], "word": None if uid in r["spies"] else r["word"]}
        elif action == "voting" and phase == "playing":
            r.update(phase="voting", token=nonce())
        elif action == "vote" and phase == "voting":
            targets = body.get("targets", [body.get("target")])
            replacing = body.get("replace") is True
            if (uid in r["votes"]) != replacing:
                raise Problem("Голос уже изменился. Обнови выбор.")
            if (not isinstance(targets, list) or len(targets) != r["spy_count"]
                    or any(not isinstance(i, str) or i == uid or i not in r["members"] for i in targets)
                    or len(set(targets)) != len(targets)):
                raise Problem("Проверь число подозреваемых. Выбирай разных игроков, кроме себя.")
            r["votes"][uid] = targets
            if len(r["votes"]) == len(r["members"]):
                r.update(phase="result", token=nonce())
        elif action == "again" and phase == "result":
            self.reset(r)
        else:
            raise Problem("Сейчас это действие недоступно.")
        with self.db:
            self.save(code, r)
        return self.view(uid, code, r)


def application(rooms, token):
    app = web.Application(client_max_size=16 * 1024)

    async def api(req):
        try:
            uid, name = identity(req.headers.get("X-Telegram-Init-Data", ""), token)
            body = await req.json()
            if not isinstance(body, dict):
                raise ValueError()
            result = await rooms.action(uid, name, req.match_info["action"], body)
            status = 200
        except Problem as e:
            result, status = {"error": e.message}, e.status
        except (ValueError, UnicodeError):
            result, status = {"error": "Некорректный запрос."}, 400
        return web.json_response(result, status=status, headers={"Cache-Control": "no-store"})

    async def index(req):
        return web.FileResponse(ROOT / "web/index.html", headers={"Cache-Control": "no-cache"})

    async def avatar(req):
        return web.FileResponse(ROOT / "assets/every-shpion.jpg")

    app.router.add_get("/", index)
    app.router.add_get("/avatar.jpg", avatar)
    app.router.add_static("/ui/", ROOT / "web", show_index=False)
    app.router.add_post("/api/{action}", api)
    return app
