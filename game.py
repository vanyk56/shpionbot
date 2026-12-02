"""Russian pass-and-play Spy game. No Telegram or network dependencies."""
from dataclasses import dataclass, field
import re
import secrets
import unicodedata

TOPICS = ["Видеоигры", "Rust", "Еда", "Животные", "Места", "Профессии", "Кино", "Спорт"]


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
    spy: int = -1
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
        self.go("names")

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
        self.spy = secrets.randbelow(self.count)
        self.turn = 0
        self.go("handoff")

    def role(self):
        if self.turn == self.spy:
            return "🕵️ Ты шпион!\nСлушай подсказки и попробуй угадать общее слово."
        return f"🔑 Твоё слово — {self.word}.\nЗапомни его и закрой окно."

    def advance(self):
        self.turn += 1
        self.go("talk" if self.turn == self.count else "handoff")

    def card(self):
        s = self.stage
        if s == "count":
            nums = [3, 4, 5, 6, 7, 8, 9, 10]
            pairs = [(str(n), f"n{n}") for n in nums]
            return ("🕵️ Every shpion\n\nИгра на одном телефоне: выбери число игроков от 3 до 20 или введи его сообщением.",
                    [pairs[:4], pairs[4:]])
        if s == "names":
            return (f"👥 Игрок {len(self.names)+1} из {self.count}\n\nВведи имя. Можно также отправить оставшиеся имена списком через запятую или с новой строки.", [])
        if s == "topics":
            buttons = [(t, f"t{i}") for i, t in enumerate(TOPICS)]
            return ("🗂 Выберите тему раунда", [buttons[i:i+2] for i in range(0,len(buttons),2)] + [[("✏️ Своя тема","custom")]])
        if s == "custom":
            return ("✏️ Напиши тему. Например, «Лут на первой вылазке в Rust».", [[("← К темам","topics")]])
        if s == "loading":
            return (f"🎲 DeepSeek подбирает слово по теме «{self.topic}»…", [])
        if s == "retry":
            return ("Не удалось получить слово от River AI. Можно повторить запрос или выбрать другую тему.", [[("🔄 Повторить","retry")],[("← К темам","topics")]])
        if s == "handoff":
            return (f"📱 Передайте телефон игроку {self.names[self.turn]}.\n\nКарточка {self.turn+1} из {self.count}. Открой её, когда остальные отвернутся.", [[("👁 Показать мою роль","show")]])
        if s == "seen":
            return ("✅ Карточка просмотрена.\n\nЗакрой окно с ролью и нажми кнопку перед передачей телефона.", [[("🔒 Скрыть и передать" if self.turn+1 < self.count else "🔒 Завершить раздачу","next")]])
        if s == "talk":
            return (f"💬 Все получили роли. Тема — {self.topic}.\n\nПо кругу дайте по одной ассоциации, не называя слово. Обсудите ответы и выберите подозреваемого. Дайте ему попытку назвать слово!", [[("🏁 Мы проголосовали","finish")]])
        if s == "result":
            return ("🏁 Раунд окончен", [[("🕵️ Узнать шпиона и слово","answer")],[("🔁 Ещё раунд тем же составом","again")],[("👥 Новая компания","new")]])
        raise ValueError("Unknown game stage")
