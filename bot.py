import os
import json
import random
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")
STATS_FILE = Path("duel_stats.json")
APPS_FILE = Path("applications.json")

CRIMSON = 0x8B0000
DARK_CRIMSON = 0x3A0710
GOLD = 0xC59B27
SLATE = 0x1A1114

# --- ПОДСТАНОВКА БАННЕРОВ / КАРТИНОК (HTTPS-ссылки или пусто "") ---
BANNERS = {
    "welcome": "",
    "rules": "",
    "news": "",
    "roster": "",
    "training": "",
    "duels": "",
    "rps": "",
    "arcade": "",
    "forms": "",
    "tavern": "",
    "memes": "",
    "media": "",
    "clips": "",
}

TITLES = [
    "Железный нерв",
    "Призрак таймингов",
    "Повелитель комбо",
    "Ночной дуэлянт",
    "Тень Division I",
    "Кровавый метроном",
    "Снайпер контр-атак",
    "Ветеран Gang Wars",
    "Король реваншей",
]

STYLES = [
    "Агрессивный прессинг",
    "Холодный контроль",
    "Контратака и тайминги",
    "Хаос и фейки",
    "Стеклянная пушка",
]

QUOTES = [
    "Сначала читай тайминги, потом жми кнопку.",
    "Тот, кто паникует первым, уже проиграл нейтрал.",
    "В 1 на 1 решает не лак, а кто не сгорел после первого крита.",
    "Красивый клип — это хорошо, но живой тиммейт лучше.",
    "Если проиграл раунд — бери реванш, а не тильт.",
]

EXCUSES = [
    "Пинг прыгнул до 999 ровно на последнем кадре.",
    "Мышь решила отдохнуть и выключилась.",
    "Солнце светило прямо в монитор.",
    "Я проверял хитбокс, а не проигрывал.",
    "Это был тактический байт на второй раунд.",
]

FORTUNES = [
    "Сегодня первый крит будет за тобой — главное не заиграйся.",
    "Соперник ошибётся на третьей секунде, но ты должен быть готов.",
    "Лучше не брать реванш в тильте — зайди в таверну.",
    "Твоя стойка сегодня держит удар как стена цитадели.",
]

DRAMAS = [
    "🚨 СРОЧНО: Двое бойцов поспорили, кто первым нажал блок, и вызвали друг друга на /duel.",
    "📰 ХРОНИКИ: В таверне пропала последняя монетка — подозревают всех, кто кидал /coin.",
    "⚡ ИНСАЙД: Очевидцы утверждают, что кто-то выиграл в КНБ три раза подряд.",
]

CHANNEL_MAP = {
    "⚔️ ЦИТАДЕЛЬ": [
        ("приветствие", "welcome"),
        ("кодекс", "rules"),
        ("хроники", "news"),
    ],
    "🏴‍☠️ REMAIN VIOLENT": [
        ("состав-и-ранги", "roster"),
        ("тренировки-pvp", "training"),
        ("заявки-и-формы", "forms"),
    ],
    "🥊 АРЕНА И ВЫЗОВЫ": [
        ("вызовы-1на1", "duels"),
        ("кнб-дуэли", "rps"),
        ("хаб-кнопок", "arcade"),
    ],
    "🍻 ТАВЕРНА": [
        ("общий-зал", "tavern"),
        ("мемы-и-нарезки", "memes"),
        ("визуал-и-арты", "media"),
        ("клипы-и-хайлайты", "clips"),
    ],
}


# --- ЛЁГКИЙ HTTP-СЕРВЕР ДЛЯ RENDER WEB SERVICE ---
def start_health_server():
    port = int(os.getenv("PORT", "10000"))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        def log_message(self, format, *args):
            return

    server = HTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


# --- ХРАНИЛИЩЕ СТАТЫ И ЗАЯВОК ---
def load_json(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_json(path: Path, data: dict) -> None:
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


DUEL_STATS = load_json(STATS_FILE)
APPLICATIONS = load_json(APPS_FILE)


def record_win(winner_id: int, loser_id: int) -> None:
    w, l = str(winner_id), str(loser_id)
    DUEL_STATS.setdefault(w, {"wins": 0, "losses": 0})
    DUEL_STATS.setdefault(l, {"wins": 0, "losses": 0})
    DUEL_STATS[w]["wins"] += 1
    DUEL_STATS[l]["losses"] += 1
    save_json(STATS_FILE, DUEL_STATS)


def hp_bar(hp: int, max_hp: int = 100) -> str:
    filled = max(0, min(10, round((hp / max_hp) * 10)))
    return "🟥" * filled + "⬛" * (10 - filled) + f" `{hp}/{max_hp}`"


# --- МОДАЛЬНЫЕ ФОРМЫ ---
class EmbedModal(discord.ui.Modal, title="Оформленный эмбед"):
    embed_title = discord.ui.TextInput(label="Заголовок", max_length=120)
    embed_desc = discord.ui.TextInput(label="Текст", style=discord.TextStyle.paragraph, max_length=1500)
    banner_url = discord.ui.TextInput(label="Ссылка на картинку (опционально)", required=False, max_length=300)

    async def on_submit(self, interaction: discord.Interaction):
        embed = discord.Embed(title=self.embed_title.value, description=self.embed_desc.value, color=CRIMSON)
        url = self.banner_url.value.strip()
        if url.startswith(("https://", "http://")):
            embed.set_image(url=url)
        embed.set_footer(text=f"Автор: {interaction.user.display_name}")
        await interaction.response.send_message(embed=embed)


class TryoutModal(discord.ui.Modal, title="Заявка в Division I / Спарринг"):
    nickname = discord.ui.TextInput(label="Ник / Handle", max_length=80)
    role_style = discord.ui.TextInput(label="Стиль игры / Билд", max_length=120)
    schedule = discord.ui.TextInput(label="Когда готов к тесту (МСК / время)", max_length=120)
    note = discord.ui.TextInput(label="О себе / клип / коммент", style=discord.TextStyle.paragraph, required=False, max_length=600)

    async def on_submit(self, interaction: discord.Interaction):
        entry = {
            "user_id": interaction.user.id,
            "nickname": self.nickname.value,
            "style": self.role_style.value,
            "schedule": self.schedule.value,
            "note": self.note.value,
        }
        APPLICATIONS.setdefault("tryouts", []).append(entry)
        save_json(APPS_FILE, APPLICATIONS)

        embed = discord.Embed(title="📝 Новая заявка на отбор", color=GOLD)
        embed.add_field(name="Игрок", value=f"{interaction.user.mention} (`{self.nickname.value}`)", inline=False)
        embed.add_field(name="Стиль", value=self.role_style.value, inline=True)
        embed.add_field(name="Время", value=self.schedule.value, inline=True)
        if self.note.value:
            embed.add_field(name="Комментарий", value=self.note.value, inline=False)
        await interaction.response.send_message(embed=embed)


class ClipSubmitModal(discord.ui.Modal, title="Отправить клип / мем в ленту"):
    title_inp = discord.ui.TextInput(label="Название момента", max_length=100)
    link_inp = discord.ui.TextInput(label="Ссылка на видео/картинку", max_length=300)
    comment_inp = discord.ui.TextInput(label="Подпись", required=False, max_length=300)

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        target = discord.utils.get(guild.text_channels, name="клипы-и-хайлайты") if guild else None
        embed = discord.Embed(
            title=f"🎬 {self.title_inp.value}",
            description=self.comment_inp.value or "Новый момент от участника.",
            color=CRIMSON,
        )
        link = self.link_inp.value.strip()
        if link.startswith(("https://", "http://")):
            embed.add_field(name="Ссылка", value=link, inline=False)
            if link.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
                embed.set_image(url=link)
        embed.set_footer(text=f"Отправил: {interaction.user.display_name}")

        if target:
            await target.send(embed=embed)
            await interaction.response.send_message(f"✅ Отправлено в {target.mention}.", ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed)


# --- ИНТЕРАКТИВНЫЕ VIEW (МЕНЮШКИ, КНОПКИ, ДУЭЛИ, ОПРОСЫ) ---
class FormsHubView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Заявка на отбор", style=discord.ButtonStyle.danger, emoji="📝", custom_id="rv_form:tryout")
    async def tryout_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(TryoutModal())

    @discord.ui.button(label="Сдать клип/мем", style=discord.ButtonStyle.secondary, emoji="🎬", custom_id="rv_form:clip")
    async def clip_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ClipSubmitModal())

    @discord.ui.button(label="Свой эмбед", style=discord.ButtonStyle.secondary, emoji="✨", custom_id="rv_form:embed")
    async def embed_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(EmbedModal())


class MenuSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="Стиль: Агрессия", value="style_aggro", emoji="🔥", description="Быстрый прессинг и давление"),
            discord.SelectOption(label="Стиль: Контроль", value="style_ctrl", emoji="🧊", description="Тайминги, дистанция и блок"),
            discord.SelectOption(label="Стиль: Контратака", value="style_counter", emoji="⚡", description="Игра на ошибках соперника"),
            discord.SelectOption(label="Навигация: Арена", value="nav_duels", emoji="🥊", description="Подсказка по вызовам 1 на 1"),
            discord.SelectOption(label="Навигация: Формы", value="nav_forms", emoji="📝", description="Подсказка по заявкам и клипам"),
        ]
        super().__init__(
            placeholder="Выбери стиль боя или раздел меню...",
            min_values=1,
            max_values=1,
            custom_id="rv_menu:select",
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        val = self.values[0]
        responses = {
            "style_aggro": "🔥 Выбран стиль **Агрессия** — жми `/duel @ник` и бери первый темп.",
            "style_ctrl": "🧊 Выбран стиль **Контроль** — в дуэли чаще используй **Стойку** и лови окна.",
            "style_counter": "⚡ Выбран стиль **Контратака** — жди промаха и отвечай критом.",
            "nav_duels": "🥊 Загляни в **#вызовы-1на1** или **#кнб-дуэли**.",
            "nav_forms": "📝 Загляни в **#заявки-и-формы** для заполнения анкеты.",
        }
        await interaction.response.send_message(responses.get(val, "Готово."), ephemeral=True)


class HubView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(MenuSelect())

    @discord.ui.button(label="d100", style=discord.ButtonStyle.secondary, emoji="🎲", custom_id="rv_hub:d100")
    async def d100(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(f"🎲 {interaction.user.mention} выбросил **{random.randint(1, 100)}**.")

    @discord.ui.button(label="Монетка", style=discord.ButtonStyle.secondary, emoji="🪙", custom_id="rv_hub:coin")
    async def coin(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(f"🪙 {interaction.user.mention}: **{random.choice(['Орёл', 'Решка'])}**.")

    @discord.ui.button(label="Цитата", style=discord.ButtonStyle.secondary, emoji="📜", custom_id="rv_hub:quote")
    async def quote(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(f"📜 *{random.choice(QUOTES)}*")

    @discord.ui.button(label="Отмазка", style=discord.ButtonStyle.secondary, emoji="🤡", custom_id="rv_hub:excuse")
    async def excuse(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(f"🤡 {interaction.user.mention}: *{random.choice(EXCUSES)}*")

    @discord.ui.button(label="Карта бойца", style=discord.ButtonStyle.danger, emoji="🛡️", custom_id="rv_hub:card")
    async def card(self, interaction: discord.Interaction, button: discord.ui.Button):
        u = interaction.user
        st = DUEL_STATS.get(str(u.id), {"wins": 0, "losses": 0})
        embed = discord.Embed(title=f"🛡️ Досье: {u.display_name}", color=CRIMSON)
        embed.add_field(name="Титул", value=random.choice(TITLES), inline=True)
        embed.add_field(name="Стиль", value=random.choice(STYLES), inline=True)
        embed.add_field(name="W / L", value=f"{st['wins']} / {st['losses']}", inline=True)
        embed.set_thumbnail(url=u.display_avatar.url)
        await interaction.response.send_message(embed=embed)


class PollView(discord.ui.View):
    def __init__(self, question: str):
        super().__init__(timeout=None)
        self.question = question
        self.votes_yes: set[int] = set()
        self.votes_no: set[int] = set()

    def _embed(self) -> discord.Embed:
        return discord.Embed(
            title="📊 Опрос",
            description=f"**{self.question}**\n\n✅ За: **{len(self.votes_yes)}**  |  ❌ Против: **{len(self.votes_no)}**",
            color=GOLD,
        )

    @discord.ui.button(label="За", style=discord.ButtonStyle.success, emoji="✅")
    async def yes_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.votes_no.discard(interaction.user.id)
        self.votes_yes.add(interaction.user.id)
        await interaction.response.edit_message(embed=self._embed(), view=self)

    @discord.ui.button(label="Против", style=discord.ButtonStyle.danger, emoji="❌")
    async def no_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.votes_yes.discard(interaction.user.id)
        self.votes_no.add(interaction.user.id)
        await interaction.response.edit_message(embed=self._embed(), view=self)


class DuelView(discord.ui.View):
    def __init__(self, challenger_id: int, opponent_id: int):
        super().__init__(timeout=600)
        self.challenger_id = challenger_id
        self.opponent_id = opponent_id
        self.accepted = False
        self.finished = False
        self.hp = {challenger_id: 100, opponent_id: 100}
        self.guard = {challenger_id: False, opponent_id: False}
        self.turn = opponent_id
        self.log = "Ожидаем подтверждения вызова."

    def build_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="⚔️ Дуэль 1 на 1 — Remain Violent",
            description=self.log,
            color=CRIMSON if not self.finished else GOLD,
        )
        embed.add_field(name="Боец 1", value=f"<@{self.challenger_id}>\n{hp_bar(self.hp[self.challenger_id])}", inline=True)
        embed.add_field(name="Боец 2", value=f"<@{self.opponent_id}>\n{hp_bar(self.hp[self.opponent_id])}", inline=True)
        if not self.finished and self.accepted:
            embed.set_footer(text=f"Ход игрока ID: {self.turn}")
        return embed

    @discord.ui.button(label="Принять", style=discord.ButtonStyle.danger, emoji="⚔️")
    async def accept_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.opponent_id:
            await interaction.response.send_message("Принять может только вызванный игрок.", ephemeral=True)
            return
        self.accepted = True
        button.disabled = True
        self.log = f"🔥 Бой начался! Первый удар за <@{self.turn}>."
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @discord.ui.button(label="Удар", style=discord.ButtonStyle.primary, emoji="💥")
    async def strike_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.accepted or self.finished:
            await interaction.response.send_message("Сначала прими вызов или начни реванш.", ephemeral=True)
            return
        if interaction.user.id != self.turn:
            await interaction.response.send_message("Сейчас не твой ход.", ephemeral=True)
            return

        attacker = interaction.user.id
        defender = self.opponent_id if attacker == self.challenger_id else self.challenger_id
        roll = random.random()

        if roll < 0.12:
            self.log = f"💨 <@{attacker}> промахнулся! Ход за <@{defender}>."
        else:
            dmg = random.randint(15, 28)
            tag = ""
            if roll > 0.80:
                dmg = int(dmg * 1.45)
                tag = "⚡ КРИТ "
            if self.guard[defender]:
                dmg = max(4, int(dmg * 0.45))
                self.guard[defender] = False
                tag += "🛡️ (сбита стойка) "
            self.hp[defender] = max(0, self.hp[defender] - dmg)
            self.log = f"{tag}<@{attacker}> наносит **{dmg} урона** по <@{defender}>!"

        if self.hp[defender] <= 0:
            self.finished = True
            record_win(attacker, defender)
            self.log = f"🏆 Победа за <@{attacker}>! Жми **Реванш**."
            for child in self.children:
                if getattr(child, "label", "") != "Реванш":
                    child.disabled = True
            await interaction.response.edit_message(embed=self.build_embed(), view=self)
            return

        self.turn = defender
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @discord.ui.button(label="Стойка", style=discord.ButtonStyle.secondary, emoji="🛡️")
    async def guard_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.accepted or self.finished:
            await interaction.response.send_message("Бой не активен.", ephemeral=True)
            return
        if interaction.user.id != self.turn:
            await interaction.response.send_message("Сейчас не твой ход.", ephemeral=True)
            return
        actor = interaction.user.id
        defender = self.opponent_id if actor == self.challenger_id else self.challenger_id
        self.guard[actor] = True
        heal = random.randint(4, 10)
        self.hp[actor] = min(100, self.hp[actor] + heal)
        self.log = f"🛡️ <@{actor}> встаёт в стойку (**+{heal} HP**). Ход за <@{defender}>."
        self.turn = defender
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @discord.ui.button(label="Отмена", style=discord.ButtonStyle.secondary, emoji="✖️")
    async def cancel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id not in (self.challenger_id, self.opponent_id):
            await interaction.response.send_message("Ты не участник дуэли.", ephemeral=True)
            return
        self.finished = True
        self.log = f"🏳️ Дуэль отменена <@{interaction.user.id}>."
        for child in self.children:
            if getattr(child, "label", "") != "Реванш":
                child.disabled = True
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @discord.ui.button(label="Реванш", style=discord.ButtonStyle.success, emoji="🔁")
    async def rematch_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id not in (self.challenger_id, self.opponent_id):
            await interaction.response.send_message("Реванш доступен только участникам.", ephemeral=True)
            return
        self.hp = {self.challenger_id: 100, self.opponent_id: 100}
        self.guard = {self.challenger_id: False, self.opponent_id: False}
        self.accepted = True
        self.finished = False
        self.turn = self.challenger_id
        self.log = f"🔁 Реванш! Первый ход за <@{self.turn}>."
        for child in self.children:
            child.disabled = False
        await interaction.response.edit_message(embed=self.build_embed(), view=self)


class RPSView(discord.ui.View):
    def __init__(self, challenger_id: int, opponent_id: int):
        super().__init__(timeout=300)
        self.challenger_id = challenger_id
        self.opponent_id = opponent_id
        self.picks: dict[int, str] = {}

    async def _pick(self, interaction: discord.Interaction, choice: str):
        uid = interaction.user.id
        if uid not in (self.challenger_id, self.opponent_id):
            await interaction.response.send_message("Это дуэль не для тебя.", ephemeral=True)
            return
        self.picks[uid] = choice
        if len(self.picks) < 2:
            await interaction.response.send_message(f"Выбор **{choice}** принят.", ephemeral=True)
            return
        p1, p2 = self.picks[self.challenger_id], self.picks[self.opponent_id]
        beats = {"Камень": "Ножницы", "Ножницы": "Бумага", "Бумага": "Камень"}
        if p1 == p2:
            res = f"🤝 Ничья! Оба выбрали **{p1}**."
        elif beats[p1] == p2:
            record_win(self.challenger_id, self.opponent_id)
            res = f"🏆 Победил <@{self.challenger_id}> (**{p1}** против **{p2}**)."
        else:
            record_win(self.opponent_id, self.challenger_id)
            res = f"🏆 Победил <@{self.opponent_id}> (**{p2}** против **{p1}**)."
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(embed=discord.Embed(title="✊ КНБ — Итог", description=res, color=GOLD), view=self)

    @discord.ui.button(label="Камень", style=discord.ButtonStyle.secondary, emoji="🪨")
    async def rock(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._pick(interaction, "Камень")

    @discord.ui.button(label="Ножницы", style=discord.ButtonStyle.secondary, emoji="✂️")
    async def scissors(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._pick(interaction, "Ножницы")

    @discord.ui.button(label="Бумага", style=discord.ButtonStyle.secondary, emoji="📄")
    async def paper(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._pick(interaction, "Бумага")


# --- БОТ ---
class RemainViolentBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        self.add_view(HubView())
        self.add_view(FormsHubView())
        await self.tree.sync()


bot = RemainViolentBot()


def make_channel_embed(kind: str, guild_name: str) -> discord.Embed:
    specs = {
        "welcome": (f"⚔️ Добро пожаловать в {guild_name}", "Фан-хаб без модерации: менюшки, формы, дуэли 1 на 1 и шутки.", CRIMSON),
        "rules": ("📜 Кодекс зала", "• Уважай соперника.\n• Никакого спама.\n• Всё решается на кнопках.", DARK_CRIMSON),
        "news": ("📣 Хроники и сборы", "Анонсы спаррингов, турниров и обновлений.", GOLD),
        "roster": ("🛡️ Состав и ранги", "Карточки — `/card @ник`, топ — `/top_duels`.", CRIMSON),
        "training": ("🎯 Тренировки PvP", "Пары — `/matchup`, цитаты — `/quote`, билды — `/build`.", DARK_CRIMSON),
        "forms": ("📝 Заявки и формы", "Жми кнопки ниже, чтобы заполнить заявку на отбор, сдать клип или сделать эмбед.", GOLD),
        "duels": ("🥊 Вызовы 1 на 1", "Вызов через `/duel @ник` + меню и быстрые кнопки ниже.", CRIMSON),
        "rps": ("✊ КНБ-дуэли", "Быстрый спор на кнопках через `/rps @ник`.", GOLD),
        "arcade": ("🎮 Хаб кнопок и меню", "Выбирай стиль в выпадающем списке и жми кнопки.", CRIMSON),
        "tavern": ("🍻 Таверна", "Свободный чат, `/fortune`, `/drama`, `/poll`.", SLATE),
        "memes": ("🎭 Мемы и нарезки", "Клипы, шутки и лучшие моменты.", DARK_CRIMSON),
        "media": ("🖼️ Визуал и арты", "Баннеры, эмблемы, карточки ролей.", GOLD),
        "clips": ("🎬 Клипы и хайлайты", "Сюда прилетают формы из **#заявки-и-формы**.", CRIMSON),
    }
    title, desc, color = specs.get(kind, ("⚔️ Remain Violent", "Канал оформлен.", CRIMSON))
    embed = discord.Embed(title=title, description=desc, color=color)
    banner = BANNERS.get(kind, "")
    if banner:
        embed.set_image(url=banner)
    return embed


async def get_or_create_category(guild: discord.Guild, name: str) -> discord.CategoryChannel:
    return discord.utils.get(guild.categories, name=name) or await guild.create_category(name=name)


async def get_or_create_channel(guild: discord.Guild, cat: discord.CategoryChannel, name: str) -> discord.TextChannel:
    existing = discord.utils.get(guild.text_channels, name=name)
    if existing:
        if existing.category != cat:
            await existing.edit(category=cat)
        return existing
    return await guild.create_text_channel(name=name, category=cat)


@bot.tree.command(name="setup_all", description="Создать и оформить все каналы с менюшками, формами и кнопками")
async def setup_all(interaction: discord.Interaction):
    guild = interaction.guild
    if guild is None:
        return
    await interaction.response.defer(ephemeral=True)

    count = 0
    for cat_name, channels in CHANNEL_MAP.items():
        cat = await get_or_create_category(guild, cat_name)
        for ch_name, kind in channels:
            ch = await get_or_create_channel(guild, cat, ch_name)
            embed = make_channel_embed(kind, guild.name)
            if kind == "forms":
                await ch.send(embed=embed, view=FormsHubView())
            elif kind in ("duels", "arcade", "tavern"):
                await ch.send(embed=embed, view=HubView())
            else:
                await ch.send(embed=embed)
            count += 1

    await interaction.followup.send(f"✅ Готово: оформлено каналов — {count}.", ephemeral=True)


@bot.tree.command(name="form_tryout", description="Открыть форму заявки на отбор")
async def form_tryout(interaction: discord.Interaction):
    await interaction.response.send_modal(TryoutModal())


@bot.tree.command(name="form_clip", description="Открыть форму отправки клипа/мема")
async def form_clip(interaction: discord.Interaction):
    await interaction.response.send_modal(ClipSubmitModal())


@bot.tree.command(name="post_embed", description="Открыть форму создания эмбеда")
async def post_embed(interaction: discord.Interaction):
    await interaction.response.send_modal(EmbedModal())


@bot.tree.command(name="poll", description="Создать быстрый опрос на кнопках")
async def poll(interaction: discord.Interaction, question: str):
    view = PollView(question)
    await interaction.response.send_message(embed=view._embed(), view=view)


@bot.tree.command(name="build", description="Собрать рандомный фановый билд для разминки")
async def build(interaction: discord.Interaction):
    embed = discord.Embed(title="⚙️ Рандомный билд", color=GOLD)
    embed.add_field(name="Титул", value=random.choice(TITLES), inline=True)
    embed.add_field(name="Стиль", value=random.choice(STYLES), inline=True)
    embed.add_field(name="Бонус", value=random.choice(["+Крит", "+Стойка", "+Скорость"]), inline=True)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="duel", description="Вызвать игрока на дуэль 1 на 1")
async def duel(interaction: discord.Interaction, opponent: discord.Member):
    if opponent.bot or opponent.id == interaction.user.id:
        await interaction.response.send_message("Выбери другого живого игрока.", ephemeral=True)
        return
    view = DuelView(interaction.user.id, opponent.id)
    await interaction.response.send_message(content=opponent.mention, embed=view.build_embed(), view=view)


@bot.tree.command(name="rps", description="Вызвать игрока на КНБ")
async def rps(interaction: discord.Interaction, opponent: discord.Member):
    if opponent.bot or opponent.id == interaction.user.id:
        await interaction.response.send_message("Выбери другого живого игрока.", ephemeral=True)
        return
    view = RPSView(interaction.user.id, opponent.id)
    embed = discord.Embed(title="✊ Дуэль в КНБ", description=f"{interaction.user.mention} вызывает {opponent.mention}.", color=CRIMSON)
    await interaction.response.send_message(content=opponent.mention, embed=embed, view=view)


@bot.tree.command(name="coin", description="Монетка")
async def coin(interaction: discord.Interaction):
    await interaction.response.send_message(f"🪙 **{random.choice(['Орёл', 'Решка'])}**")


@bot.tree.command(name="roll", description="Кубик")
async def roll(interaction: discord.Interaction, sides: int = 100):
    sides = max(2, min(sides, 10000))
    await interaction.response.send_message(f"🎲 Выпало **{random.randint(1, sides)}** (из {sides}).")


@bot.tree.command(name="card", description="Карточка бойца")
async def card(interaction: discord.Interaction, member: discord.Member | None = None):
    u = member or interaction.user
    st = DUEL_STATS.get(str(u.id), {"wins": 0, "losses": 0})
    embed = discord.Embed(title=f"🛡️ Досье: {u.display_name}", color=GOLD)
    embed.add_field(name="Титул", value=random.choice(TITLES), inline=True)
    embed.add_field(name="Стиль", value=random.choice(STYLES), inline=True)
    embed.add_field(name="W / L", value=f"{st['wins']} / {st['losses']}", inline=True)
    embed.set_thumbnail(url=u.display_avatar.url)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="quote", description="Боевая цитата")
async def quote(interaction: discord.Interaction):
    await interaction.response.send_message(f"📜 *{random.choice(QUOTES)}*")


@bot.tree.command(name="excuse", description="Шуточная отмазка")
async def excuse(interaction: discord.Interaction):
    await interaction.response.send_message(f"🤡 {interaction.user.mention}: *{random.choice(EXCUSES)}*")


@bot.tree.command(name="fortune", description="Предсказание")
async def fortune(interaction: discord.Interaction):
    await interaction.response.send_message(f"🔮 {interaction.user.mention}: *{random.choice(FORTUNES)}*")


@bot.tree.command(name="drama", description="Шуточная драма")
async def drama(interaction: discord.Interaction):
    await interaction.response.send_message(random.choice(DRAMAS))


@bot.tree.command(name="bonk", description="Шуточный бонк")
async def bonk(interaction: discord.Interaction, member: discord.Member):
    await interaction.response.send_message(f"🔨 {interaction.user.mention} бонкает {member.mention}!")


@bot.tree.command(name="flex", description="Уровень флекса")
async def flex(interaction: discord.Interaction):
    await interaction.response.send_message(f"💪 {interaction.user.mention} флексит на **{random.randint(1, 100)}%**.")


@bot.tree.command(name="matchup", description="Случайная пара")
async def matchup(interaction: discord.Interaction):
    guild = interaction.guild
    if guild is None:
        return
    humans = [m for m in guild.members if not m.bot]
    if len(humans) < 2:
        await interaction.response.send_message("Нужно минимум 2 участника.", ephemeral=True)
        return
    a, b = random.sample(humans, 2)
    await interaction.response.send_message(embed=discord.Embed(title="🎯 Спарринг-пара", description=f"{a.mention} **VS** {b.mention}", color=CRIMSON))


@bot.tree.command(name="top_duels", description="Топ побед")
async def top_duels(interaction: discord.Interaction):
    if not DUEL_STATS:
        await interaction.response.send_message("Пока нет дуэлей.", ephemeral=True)
        return
    ranked = sorted(DUEL_STATS.items(), key=lambda x: x[1].get("wins", 0), reverse=True)[:10]
    lines = [f"**{i}.** <@{uid}> — {st.get('wins', 0)}W / {st.get('losses', 0)}L" for i, (uid, st) in enumerate(ranked, 1)]
    await interaction.response.send_message(embed=discord.Embed(title="🏆 Таблица дуэлей", description="\n".join(lines), color=GOLD))


@bot.event
async def on_ready():
    print(f"Запущен: {bot.user} (ID: {bot.user.id})")


if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("Не задан DISCORD_TOKEN")
    start_health_server()
    bot.run(TOKEN)
