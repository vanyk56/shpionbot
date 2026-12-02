"""Russian pass-and-play Spy game. No Telegram or network dependencies."""
from dataclasses import dataclass, field
import re
import secrets
import unicodedata

TOPICS = ["Видеоигры", "Rust", "Еда", "Животные", "Места", "Профессии", "Кино", "Спорт"]


def spy_limit(players):
    return max(1, players - 1)


def choose_spies(players, count):
    return secrets.SystemRandom().sample(list(players), count)


def nonce():
    return secrets.token_hex(6)


def clean(value, limit):
    value = " ".join(value.split())
    if not 1 <= len(value) <= limit or any(unicodedata.category(c) == "Cc" or c in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069" for c in value):
        raise ValueError(f"Введи от 1 до {limit} символов обычным текстом.")
    return value


@dataclass
class Game:
    stage: str = "count"
    count: int = 0
    names: list[str] = field(default_factory=list)
    topic: str = ""
    word: str = ""
    recent: list[str] = field(default_factory=list)
    spy_count: int = 1
    spies: list[int] = field(default_factory=list)
    edit_index: int = 0
    return_stage: str = ""
    turn: int = 0
    version: str = field(default_factory=nonce)
    screen: int = 0
    last_input: int = 0

    def go(self, stage):
        self.stage, self.version = stage, nonce()

    def set_count(self, n):
        if not 3 <= n <= 20:
            raise ValueError("Можно играть компанией от 3 до 20 человек.")
        self.count = n
        self.names = self.names[:n]
        self.spy_count = min(self.spy_count, spy_limit(n))
        self.go("topics" if len(self.names) == n else "names")

    def add_names(self, raw):
        batch = [clean(n, 30) for n in re.split(r"[,\n]", raw) if n.strip()]
        names = self.names + batch
        if not batch or len(names) > self.count:
            raise ValueError(f"Осталось ввести имён: {self.count - len(self.names)}.")
        if len(set(n.casefold() for n in names)) != len(names):
            raise ValueError("Имена совпали. Добавь разные прозвища, чтобы отличать игроков.")
        self.names = names
        self.go("topics" if len(names) == self.count else "names")

    def deal(self, word):
        self.word = word
        self.recent = (self.recent + [word])[-12:]
        self.spies = choose_spies(range(self.count), self.spy_count)
        self.turn = 0
        self.go("handoff")

    def role(self):
        if self.turn in self.spies:
            return "🕵️ Ты шпион!\nСлушай подсказки и попробуй угадать общее слово."
        return f"🔑 Твоё слово — {self.word}.\nЗапомни его и закрой окно."

    def advance(self):
        self.turn += 1
        self.go("talk" if self.turn == self.count else "handoff")

    def rename(self, raw):
        name = clean(raw, 30)
        if any(i != self.edit_index and n.casefold() == name.casefold() for i, n in enumerate(self.names)):
            raise ValueError("Такое имя уже есть. Введи другое.")
        self.names[self.edit_index] = name
        self.go("roster")

    def back(self):
        if self.stage == "names":
            target = "roster" if self.names else "count"
        elif self.stage == "handoff" and self.turn == 0:
            target = "topics"
        elif self.stage in {"handoff", "seen", "talk"}:
            self.return_stage = self.stage
            target = "restart"
        else:
            target = {"roster":"count", "edit":"roster", "topics":"roster", "spies":"topics",
                      "custom":"topics", "loading":"topics", "retry":"topics", "result":"talk",
                      "restart":self.return_stage, "newconfirm":"result"}[self.stage]
        self.go(target)

    def answer_pages(self):
        names = [self.names[i] for i in self.spies]
        lines = ["🕵️ " + ("Шпион" if len(names) == 1 else "Шпионы") + " — " + names[0], *names[1:], "🔑 Слово — " + self.word]
        pages = [""]
        for line in lines:
            candidate = (pages[-1] + "\n" + line).strip()
            if len(candidate.encode("utf-16-le")) > 396:
                pages.append(line)
            else:
                pages[-1] = candidate
        return pages

    def card(self):
        text, rows = self.options()
        if self.stage != "count":
            rows.append([("← Назад", "back")])
        return text, rows

    def options(self):
        s = self.stage
        if s == "count":
            nums = [3, 4, 5, 6, 7, 8, 9, 10]
            pairs = [(str(n), f"n{n}") for n in nums]
            return ("🕵️ Every shpion\n\nИгра на одном телефоне: выбери число игроков от 3 до 20 или введи его сообщением.",
                    [pairs[:4], pairs[4:]])
        if s == "names":
            return (f"👥 Игрок {len(self.names)+1} из {self.count}\n\nВведи имя. Можно также отправить оставшиеся имена списком через запятую или с новой строки.", [])
        if s == "roster":
            rows = [[(f"{i+1}. {name}", f"edit{i}")] for i, name in enumerate(self.names)]
            rows.append([("Продолжить →", "continue")])
            return "👥 Список игроков. Нажми на имя, чтобы исправить его.", rows
        if s == "edit":
            return f"✏️ Введи новое имя вместо «{self.names[self.edit_index]}».", []
        if s == "spies":
            choices = [(str(i), f"spy{i}") for i in range(1, spy_limit(self.count)+1)]
            return f"🕵️ Сколько будет шпионов? Сейчас: {self.spy_count}.", [choices[i:i+5] for i in range(0, len(choices), 5)]
        if s == "restart":
            return "Вернуться к настройкам и сбросить эту раздачу? Имена останутся.", [[("К настройкам", "resetdeal")]]
        if s == "topics":
            buttons = [(t, f"t{i}") for i, t in enumerate(TOPICS)]
            return ("🗂 Выберите тему раунда", [buttons[i:i+2] for i in range(0,len(buttons),2)] + [[("✏️ Своя тема","custom")], [(f"🕵️ Шпионов: {self.spy_count}", "spies")], [("✏️ Исправить имя", "roster")]])
        if s == "custom":
            return ("✏️ Напиши тему. Например, «Лут на первой вылазке в Rust».", [])
        if s == "loading":
            return (f"🎲 DeepSeek подбирает слово по теме «{self.topic}»…", [])
        if s == "retry":
            return ("Не удалось получить слово от River AI. Можно повторить запрос или выбрать другую тему.", [[("🔄 Повторить","retry")]])
        if s == "handoff":
            return (f"📱 Передайте телефон игроку {self.names[self.turn]}.\n\nКарточка {self.turn+1} из {self.count}. Открой её, когда остальные отвернутся.", [[("👁 Показать мою роль","show")]])
        if s == "seen":
            return ("✅ Карточка просмотрена.\n\nЗакрой окно с ролью и нажми кнопку перед передачей телефона.", [[("🔒 Скрыть и передать" if self.turn+1 < self.count else "🔒 Завершить раздачу","next")]])
        if s == "talk":
            return (f"💬 Все получили роли. Тема — {self.topic}.\n\nПо кругу дайте по одной ассоциации, не называя слово. Обсудите ответы и назовите подозреваемых. Шпионов в раунде: {self.spy_count}.", [[("🏁 Мы проголосовали","finish")]])
        if s == "newconfirm":
            return "Начать с новой компанией и очистить список имён?", [[("Начать новую игру", "clear")]]
        if s == "result":
            pages = self.answer_pages()
            buttons = [[("🕵️ Показать ответ", "answer")]] if len(pages) == 1 else [
                [(f"🕵️ Ответ · {i+1}/{len(pages)}", f"answer{i}")] for i in range(len(pages))]
            return ("🏁 Раунд окончен", buttons + [[("🔁 Ещё раунд тем же составом","again")],[("👥 Новая компания","new")]])
        raise ValueError("Unknown game stage")
