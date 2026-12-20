import asyncio
import json
import os
import random
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

PLAYERS_DB = "vault_players.json"
MATCHES_DB = "vault_matches.json"
GUILD_CONFIG_DB = "vault_guilds.json"
ARENA_STATE_DB = "vault_arena.json"

WIN_ELO_BASE = 100
LOSS_ELO_BASE = 100
FORFEIT_PENALTY = 100
DAILY_BASE_COINS = 80
STREAK_STEP_COINS = 25

TIERS: list[tuple[int, str, discord.Color]] = [
    (0, "Iron", discord.Color.from_rgb(120, 125, 135)),
    (500, "Cobalt", discord.Color.from_rgb(56, 132, 255)),
    (1500, "Crimson", discord.Color.from_rgb(205, 38, 62)),
    (3000, "Obsidian", discord.Color.from_rgb(25, 25, 30)),
    (5000, "Mythic", discord.Color.from_rgb(245, 185, 45)),
]

SHOP_CATALOG: dict[str, tuple[int, str]] = {
    "banner_boost": (200, "Ускоритель серии (+15% монет с дуэлей на 24ч)"),
    "shield_token": (350, "Щит от потери рейтинга при следующем поражении"),
    "title_vanguard": (500, "Титул Vanguard в профиле и карточке"),
    "crate_key": (150, "Ключ от сундука с случайной наградой"),
}

QUEST_POOL: list[tuple[str, str, int, int]] = [
    ("duel_1", "Провести 1 рейтинговый поиск (/queue)", 1, 120),
    ("win_1", "Одержать 1 победу в дуэли (/report)", 1, 200),
    ("coin_3", "Сыграть 3 раза в /flip", 3, 150),
    ("quiz_1", "Ответить на вопрос в /quiz", 1, 140),
]

QUIZ_DECK: list[tuple[str, str, list[str]]] = [
    ("Какой метод Python даёт криптографически стойкий рандом?", "systemrandom", ["system random", "random.systemrandom"]),
    ("Какой параметр в discord.py нужен для отслеживания статуса онлайн?", "presences", ["intents.presences", "presence intent"]),
    ("Какая структура данных хранит пары ключ-значение в JSON?", "object", ["словарь", "dict", "объект"]),
    ("Что делает атомарная замена через .tmp файл при сохранении?", "защита от повреждения", ["защищает от битого json", "безопасная запись"]),
]

SECTOR_MAP: dict[str, list[tuple[str, str, str]]] = {
    "⚔️ COMBAT SECTORS": [
        ("queue-desk", "text", "Поиск соперников 1v1, вызовы и статус очередей"),
        ("match-ledger", "text", "Протоколы побед, поражений и технических исходов"),
        ("standings-board", "text", "Живой рейтинг, сезонные очки и корона лидера"),
        ("replay-lab", "text", "Разборы матчей, билды и реванши"),
        ("Duel Chamber Alpha", "voice", "Голосовая комната для рейтинговых дуэлей"),
        ("Duel Chamber Beta", "voice", "Резервная голосовая арена"),
    ],
    "🎲 ARCADE & ECONOMY": [
        ("coin-exchange", "text", "Ставки, монетка, сундуки и маркетплейс"),
        ("daily-vault", "text", "Ежедневные выдачи, контракты и серии"),
        ("bracket-forge", "text", "Мини-турниры, сетки и быстрые кубки"),
        ("mind-arena", "text", "Викторины, рекорды и комьюнити-ивенты"),
        ("Broadcast Stage", "voice", "Сцена для турниров и разборов"),
    ],
    "🏛️ CITADEL & HUB": [
        ("dispatch", "text", "Анонсы сезонов, патчи и обновления"),
        ("codex", "text", "Правила, пороги тиров и экономика"),
        ("role-foundry", "text", "Самостоятельная выдача ролей кнопками"),
        ("commons", "text", "Основной чат участников"),
        ("highlights", "text", "Клипы, скриншоты и лучшие моменты"),
        ("help-desk", "text", "Тикеты, апелляции и связь с судьями"),
    ],
    "🔒 WATCHTOWER": [
        ("audit-stream", "text", "Журнал варнов, мутов, банов и системных действий"),
        ("tribunal", "text", "Разбор спорных встреч и отказов"),
        ("Council Voice", "voice", "Закрытый канал арбитров"),
    ],
}

FOUNDRY_ROLES: list[tuple[str, discord.Color, bool]] = [
    ("── TIER MARKERS ──", discord.Color.from_rgb(70, 75, 85), False),
    ("Grand Arbiter", discord.Color.gold(), True),
    ("Contender", discord.Color.from_rgb(220, 60, 85), False),
    ("In Match", discord.Color.from_rgb(120, 120, 130), False),
    ("── TRACKS ──", discord.Color.from_rgb(60, 95, 160), False),
    ("Duelist", discord.Color.from_rgb(56, 132, 255), False),
    ("Event Maker", discord.Color.from_rgb(245, 130, 32), True),
    ("Patron", discord.Color.from_rgb(155, 89, 182), False),
    ("── ACCESS ──", discord.Color.from_rgb(45, 140, 130), False),
    ("Citizen", discord.Color.from_rgb(46, 204, 113), False),
    ("Under Review", discord.Color.from_rgb(230, 126, 34), False),
]

IO_LOCK = threading.Lock()
ENTROPY = random.SystemRandom()


def _read_store(path: str, fallback: dict[str, Any]) -> dict[str, Any]:
    if not os.path.exists(path):
        return json.loads(json.dumps(fallback))
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
            return payload if isinstance(payload, dict) else json.loads(json.dumps(fallback))
    except (json.JSONDecodeError, OSError):
        return json.loads(json.dumps(fallback))


def _write_store(path: str, payload: dict[str, Any]) -> None:
    with IO_LOCK:
        stage_path = f"{path}.tmp"
        with open(stage_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(stage_path, path)


def load_bot_token() -> str:
    token_file = "token.txt"
    if os.path.exists(token_file):
        try:
            with open(token_file, "r", encoding="utf-8") as handle:
                raw = handle.read().strip()
            if raw:
                return raw
        except OSError:
            pass

    env_token = (os.getenv("DISCORD_TOKEN") or os.getenv("TOKEN") or "").strip()
    if not env_token:
        raise RuntimeError(
            "Токен не найден: добавьте token.txt или задайте DISCORD_TOKEN / TOKEN."
        )
    return env_token


def tier_for_rating(rating: int) -> tuple[str, discord.Color]:
    chosen_name, chosen_color = TIERS[0][1], TIERS[0][2]
    for threshold, name, color in TIERS:
        if rating >= threshold:
            chosen_name, chosen_color = name, color
    return chosen_name, chosen_color


def ensure_player(db: dict[str, Any], member: discord.abc.User) -> dict[str, Any]:
    key = str(member.id)
    current = db.get(key)
    if not isinstance(current, dict):
        current = {}
    rating = int(current.get("rating", 0))
    tier_name, _ = tier_for_rating(rating)
    record = {
        "name": getattr(member, "display_name", None) or member.name,
        "rating": rating,
        "wins": int(current.get("wins", 0)),
        "losses": int(current.get("losses", 0)),
        "forfeits": int(current.get("forfeits", 0)),
        "streak": int(current.get("streak", 0)),
        "best_streak": int(current.get("best_streak", 0)),
        "coins": int(current.get("coins", 300)),
        "shields": int(current.get("shields", 0)),
        "boost_until": int(current.get("boost_until", 0)),
        "titles": list(current.get("titles", [])),
        "active_title": current.get("active_title"),
        "warnings": int(current.get("warnings", 0)),
        "last_daily": int(current.get("last_daily", 0)),
        "pinned_tier": current.get("pinned_tier"),
        "quests": dict(current.get("quests", {})),
        "updated_at": int(time.time()),
    }
    if record["pinned_tier"] not in {t[1] for t in TIERS}:
        record["pinned_tier"] = None
    record["tier"] = record["pinned_tier"] or tier_name
    db[key] = record
    return record


def effective_tier(record: dict[str, Any]) -> tuple[str, discord.Color]:
    rating = int(record.get("rating", 0))
    auto_name, auto_color = tier_for_rating(rating)
    pinned = record.get("pinned_tier")
    if pinned:
        for threshold, name, color in TIERS:
            if name == pinned:
                return name, color
    return auto_name, auto_color


def advance_quest(record: dict[str, Any], quest_key: str) -> str | None:
    quests = record.setdefault("quests", {})
    for qid, title, target, reward in QUEST_POOL:
        if qid != quest_key:
            continue
        entry = quests.get(qid, {"progress": 0, "claimed": False})
        if entry.get("claimed"):
            return None
        progress = int(entry.get("progress", 0)) + 1
        entry["progress"] = progress
        quests[qid] = entry
        if progress >= target:
            entry["claimed"] = True
            record["coins"] = int(record.get("coins", 0)) + reward
            return f"Контракт выполнен: **{title}** (+{reward} монет)"
    return None


def guild_cfg(guild_id: int) -> dict[str, Any]:
    store = _read_store(GUILD_CONFIG_DB, {})
    key = str(guild_id)
    cfg = store.get(key)
    if not isinstance(cfg, dict):
        cfg = {
            "pool_role_id": None,
            "board_channel_id": None,
            "board_message_id": None,
            "log_channel_id": None,
            "roles": {},
            "channels": {},
        }
        store[key] = cfg
        _write_store(GUILD_CONFIG_DB, store)
    return cfg


def save_guild_cfg(guild_id: int, cfg: dict[str, Any]) -> None:
    store = _read_store(GUILD_CONFIG_DB, {})
    store[str(guild_id)] = cfg
    _write_store(GUILD_CONFIG_DB, store)


def get_active_locks() -> dict[str, Any]:
    store = _read_store(MATCHES_DB, {"locks": {}, "history": []})
    if not isinstance(store.get("locks"), dict):
        store["locks"] = {}
    if not isinstance(store.get("history"), list):
        store["history"] = []
    return store


def release_locks(*user_ids: int) -> None:
    store = get_active_locks()
    locks = store["locks"]
    changed = False
    for uid in user_ids:
        key = str(uid)
        if key in locks:
            locks.pop(key, None)
            changed = True
    if changed:
        _write_store(MATCHES_DB, store)


def append_match_history(entry: dict[str, Any]) -> None:
    store = get_active_locks()
    history = store["history"]
    history.append(entry)
    store["history"] = history[-250:]
    _write_store(MATCHES_DB, store)


class HealthServer(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ONLINE")

    def log_message(self, format: str, *args: Any) -> None:
        return


def launch_health_server() -> None:
    port = int(os.getenv("PORT", "10000"))
    server = HTTPServer(("0.0.0.0", port), HealthServer)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def is_arbiter(interaction: discord.Interaction) -> bool:
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False
    perms = interaction.user.guild_permissions
    if perms.administrator or perms.manage_guild:
        return True
    cfg = guild_cfg(interaction.guild.id)
    arbiter_role_id = cfg.get("roles", {}).get("Grand Arbiter")
    return bool(arbiter_role_id and any(r.id == int(arbiter_role_id) for r in interaction.user.roles))


def can_record_match(interaction: discord.Interaction) -> bool:
    if is_arbiter(interaction):
        return True
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False
    cfg = guild_cfg(interaction.guild.id)
    maker_id = cfg.get("roles", {}).get("Event Maker")
    return bool(maker_id and any(r.id == int(maker_id) for r in interaction.user.roles))


def can_moderate(interaction: discord.Interaction) -> bool:
    if is_arbiter(interaction):
        return True
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False
    perms = interaction.user.guild_permissions
    return bool(perms.moderate_members or perms.ban_members or perms.kick_members or perms.manage_messages)


class FoundryView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    async def _toggle(self, interaction: discord.Interaction, role_name: str) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        cfg = guild_cfg(interaction.guild.id)
        role_id = cfg.get("roles", {}).get(role_name)
        role = interaction.guild.get_role(int(role_id)) if role_id else None
        if role is None:
            await interaction.response.send_message(
                f"Роль **{role_name}** ещё не создана. Запусти `/forge` или `!старт`.",
                ephemeral=True,
            )
            return
        try:
            if role in interaction.user.roles:
                await interaction.user.remove_roles(role, reason="Foundry role toggle")
                await interaction.response.send_message(f"Снята роль **{role_name}**.", ephemeral=True)
            else:
                await interaction.user.add_roles(role, reason="Foundry role toggle")
                await interaction.response.send_message(f"Выдана роль **{role_name}**.", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("Недостаточно прав для изменения ролей.", ephemeral=True)

    @discord.ui.button(label="Duelist", style=discord.ButtonStyle.primary, custom_id="vlt_role_duelist")
    async def duelist(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._toggle(interaction, "Duelist")

    @discord.ui.button(label="Contender", style=discord.ButtonStyle.danger, custom_id="vlt_role_contender")
    async def contender(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._toggle(interaction, "Contender")

    @discord.ui.button(label="Patron", style=discord.ButtonStyle.secondary, custom_id="vlt_role_patron")
    async def patron(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._toggle(interaction, "Patron")


class WagerView(discord.ui.View):
    def __init__(self, challenger_id: int, target_id: int, stake: int) -> None:
        super().__init__(timeout=180)
        self.challenger_id = challenger_id
        self.target_id = target_id
        self.stake = stake

    @discord.ui.button(label="Принять ставку", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id != self.target_id or not interaction.guild:
            await interaction.response.send_message("Этот вызов не для вас.", ephemeral=True)
            return
        p1 = interaction.guild.get_member(self.challenger_id)
        p2 = interaction.guild.get_member(self.target_id)
        if not p1 or not p2:
            return

        db = _read_store(PLAYERS_DB, {})
        r1 = ensure_player(db, p1)
        r2 = ensure_player(db, p2)
        if r1["coins"] < self.stake or r2["coins"] < self.stake:
            await interaction.response.send_message("Недостаточно монет у одного из игроков.", ephemeral=True)
            return

        winner, loser = (p1, p2) if ENTROPY.choice([True, False]) else (p2, p1)
        rw = ensure_player(db, winner)
        rl = ensure_player(db, loser)

        now = int(time.time())
        bonus = 1.15 if int(rw.get("boost_until", 0)) > now else 1.0
        payout = int(self.stake * bonus)

        rw["coins"] += payout
        rw["rating"] += 30
        rl["coins"] = max(0, rl["coins"] - self.stake)
        db[str(winner.id)] = rw
        db[str(loser.id)] = rl
        _write_store(PLAYERS_DB, db)

        for item in self.children:
            item.disabled = True

        embed = discord.Embed(
            title="⚡ Исход дуэли",
            description=f"{winner.mention} побеждает {loser.mention} · выплата **+{payout}** монет и **+30** рейтинга.",
            color=discord.Color.gold(),
        )
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Отклонить", style=discord.ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id not in (self.challenger_id, self.target_id):
            await interaction.response.send_message("Вы не участник вызова.", ephemeral=True)
            return
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content="Вызов отклонён.", view=self)


class VoteBoardView(discord.ui.View):
    def __init__(self, vote_id: str, choices: list[str]) -> None:
        super().__init__(timeout=None)
        self.vote_id = vote_id
        for idx, label in enumerate(choices[:4]):
            btn = discord.ui.Button(
                label=f"{idx + 1}. {label[:68]}",
                style=discord.ButtonStyle.secondary,
                custom_id=f"vlt_vote_{vote_id}_{idx}",
            )
            btn.callback = self._handler(idx)
            self.add_item(btn)

    def _handler(self, idx: int):
        async def callback(interaction: discord.Interaction) -> None:
            arena = _read_store(ARENA_STATE_DB, {"votes": {}, "active_quiz": None, "audit": []})
            vote = arena.get("votes", {}).get(self.vote_id)
            if not vote:
                await interaction.response.send_message("Голосование не найдено.", ephemeral=True)
                return
            ballots = vote.setdefault("ballots", {})
            ballots[str(interaction.user.id)] = idx
            _write_store(ARENA_STATE_DB, arena)

            tallies = [0] * len(vote["choices"])
            for v in ballots.values():
                if 0 <= v < len(tallies):
                    tallies[v] += 1
            body = "\n".join(f"**{i + 1}.** {opt} — **{tallies[i]}**" for i, opt in enumerate(vote["choices"]))
            emb = interaction.message.embeds[0] if interaction.message.embeds else discord.Embed(title=vote["title"])
            emb.description = body
            await interaction.response.edit_message(embed=emb, view=self)

        return callback


class VaultBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True
        intents.presences = True
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self) -> None:
        self.add_view(FoundryView())
        if not self.board_refresh_task.is_running():
            self.board_refresh_task.start()
        try:
            await self.tree.sync()
        except Exception as exc:
            print(f"Command sync error: {exc}")

    @tasks.loop(minutes=25)
    async def board_refresh_task(self) -> None:
        for guild in self.guilds:
            await publish_standings(guild)

    @board_refresh_task.before_loop
    async def before_board_refresh(self) -> None:
        await self.wait_until_ready()


bot = VaultBot()


def log_audit(guild_id: int, actor_id: int, event: str, meta: str) -> None:
    arena = _read_store(ARENA_STATE_DB, {"votes": {}, "active_quiz": None, "audit": []})
    audit = arena.setdefault("audit", [])
    audit.append({"ts": int(time.time()), "guild": guild_id, "actor": actor_id, "event": event, "meta": meta})
    arena["audit"] = audit[-200:]
    _write_store(ARENA_STATE_DB, arena)


async def send_sector_embed(guild: discord.Guild, sector_name: str, embed: discord.Embed) -> None:
    cfg = guild_cfg(guild.id)
    ch_id = cfg.get("channels", {}).get(sector_name)
    if not ch_id:
        return
    ch = guild.get_channel(int(ch_id))
    if isinstance(ch, discord.TextChannel):
        try:
            await ch.send(embed=embed)
        except discord.Forbidden:
            pass


async def sync_tier_role(member: discord.Member, tier_name: str) -> None:
    cfg = guild_cfg(member.guild.id)
    role_ids = cfg.get("roles", {})
    managed_ids = {int(role_ids[name]) for _, name, _ in TIERS if name in role_ids}
    target_id = int(role_ids[tier_name]) if tier_name in role_ids else None

    if managed_ids:
        remove_list = [r for r in member.roles if r.id in managed_ids and r.id != target_id]
        if remove_list:
            try:
                await member.remove_roles(*remove_list, reason="Tier sync")
            except discord.Forbidden:
                pass
    if target_id:
        role = member.guild.get_role(target_id)
        if role and role not in member.roles:
            try:
                await member.add_roles(role, reason="Tier sync")
            except discord.Forbidden:
                pass


async def provision_guild_blueprint(
    guild: discord.Guild, actor_id: int, fallback_channel: discord.abc.Messageable | None = None
) -> tuple[int, int]:
    cfg = guild_cfg(guild.id)
    roles_map = cfg.setdefault("roles", {})
    channels_map = cfg.setdefault("channels", {})

    existing_roles = {r.name: r for r in guild.roles}
    new_roles = 0
    for r_name, r_color, is_hoisted in FOUNDRY_ROLES:
        role = existing_roles.get(r_name)
        if role is None:
            try:
                role = await guild.create_role(
                    name=r_name,
                    color=r_color,
                    hoist=is_hoisted,
                    reason="VaultBot provisioning",
                )
                new_roles += 1
            except discord.Forbidden:
                continue
        roles_map[r_name] = role.id

    existing_cats = {c.name: c for c in guild.categories}
    arbiter_role = guild.get_role(int(roles_map["Grand Arbiter"])) if roles_map.get("Grand Arbiter") else None
    new_channels = 0

    for cat_name, specs in SECTOR_MAP.items():
        cat = existing_cats.get(cat_name)
        if cat is None:
            overwrites: dict[discord.abc.Snowflake, discord.PermissionOverwrite] = {}
            if "WATCHTOWER" in cat_name:
                overwrites[guild.default_role] = discord.PermissionOverwrite(view_channel=False)
                if arbiter_role:
                    overwrites[arbiter_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
            try:
                cat = await guild.create_category(cat_name, overwrites=overwrites)
            except discord.Forbidden:
                continue

        existing_in_cat = {ch.name: ch for ch in cat.channels}
        for ch_name, kind, topic in specs:
            slug = ch_name.lower().replace(" ", "-") if kind == "text" else ch_name
            if slug in existing_in_cat:
                channels_map[ch_name] = existing_in_cat[slug].id
                continue
            try:
                if kind == "voice":
                    ch = await guild.create_voice_channel(ch_name, category=cat)
                else:
                    ch = await guild.create_text_channel(ch_name, category=cat, topic=topic)
                channels_map[ch_name] = ch.id
                new_channels += 1
            except discord.Forbidden:
                continue

    save_guild_cfg(guild.id, cfg)
    log_audit(guild.id, actor_id, "provision", f"roles={new_roles}, channels={new_channels}")

    foundry_ch = guild.get_channel(int(channels_map["role-foundry"])) if channels_map.get("role-foundry") else fallback_channel
    if isinstance(foundry_ch, discord.TextChannel):
        panel = discord.Embed(
            title="Литейная ролей",
            description="Нажмите кнопку, чтобы выдать или снять роль доступа.",
            color=discord.Color.from_rgb(56, 132, 255),
        )
        await foundry_ch.send(embed=panel, view=FoundryView())

    return new_roles, new_channels


async def publish_standings(guild: discord.Guild, target_channel: discord.TextChannel | None = None) -> str:
    cfg = guild_cfg(guild.id)
    channel = target_channel
    if channel is None:
        ch_id = cfg.get("board_channel_id") or cfg.get("channels", {}).get("standings-board")
        if not ch_id:
            return "Канал таблицы ещё не настроен."
        fetched = guild.get_channel(int(ch_id))
        if not isinstance(fetched, discord.TextChannel):
            return "Не удалось найти текстовый канал таблицы."
        channel = fetched

    db = _read_store(PLAYERS_DB, {})
    ranked = sorted(
        db.items(),
        key=lambda item: int(item[1].get("rating", 0)) if isinstance(item[1], dict) else 0,
        reverse=True,
    )[:15]

    lines: list[str] = []
    for idx, (uid, info) in enumerate(ranked, start=1):
        if not isinstance(info, dict):
            continue
        rating = int(info.get("rating", 0))
        wins = int(info.get("wins", 0))
        losses = int(info.get("losses", 0))
        streak = int(info.get("streak", 0))
        tier_name, _ = effective_tier(info)
        member = guild.get_member(int(uid)) if uid.isdigit() else None
        display = member.display_name if member else info.get("name", f"Player {uid}")
        badge = " 👑" if idx == 1 and rating > 0 else ""
        streak_txt = f" · 🔥{streak}" if streak >= 2 else ""
        lines.append(f"**{idx}.** {display}{badge} — **{rating}** ELO ({wins}W/{losses}L) · *{tier_name}*{streak_txt}")

    embed = discord.Embed(
        title="📊 Рейтинг арены",
        description="\n".join(lines) if lines else "Пока нет зарегистрированных дуэлянтов.",
        color=discord.Color.from_rgb(205, 38, 62),
        timestamp=datetime.now(timezone.utc),
    )

    old_msg_id = cfg.get("board_message_id")
    if old_msg_id:
        try:
            old_msg = await channel.fetch_message(int(old_msg_id))
            await old_msg.delete()
        except Exception:
            pass

    sent = await channel.send(embed=embed)
    cfg["board_channel_id"] = channel.id
    cfg["board_message_id"] = sent.id
    save_guild_cfg(guild.id, cfg)
    return f"Таблица обновлена в {channel.mention}."


@bot.event
async def on_ready() -> None:
    print(f"VaultBot online: {bot.user} ({bot.user.id})")


@bot.event
async def on_member_join(member: discord.Member) -> None:
    if member.bot:
        return
    db = _read_store(PLAYERS_DB, {})
    record = ensure_player(db, member)
    _write_store(PLAYERS_DB, db)

    cfg = guild_cfg(member.guild.id)
    citizen_id = cfg.get("roles", {}).get("Citizen")
    if citizen_id:
        role = member.guild.get_role(int(citizen_id))
        if role:
            try:
                await member.add_roles(role, reason="Auto citizen role")
            except discord.Forbidden:
                pass

    embed = discord.Embed(
        title="Новый участник",
        description=f"{member.mention} зарегистрирован в системе. Стартовый баланс: **{record['coins']}** монет.",
        color=discord.Color.from_rgb(56, 132, 255),
    )
    await send_sector_embed(member.guild, "commons", embed)


@bot.event
async def on_message(message: discord.Message) -> None:
    if message.author.bot or not message.guild:
        return

    arena = _read_store(ARENA_STATE_DB, {"votes": {}, "active_quiz": None, "audit": []})
    quiz = arena.get("active_quiz")
    if isinstance(quiz, dict) and message.channel.id == quiz.get("channel_id"):
        guess = message.content.strip().lower()
        accepted = {str(quiz.get("answer", "")).lower()} | {str(x).lower() for x in quiz.get("aliases", [])}
        if guess in accepted:
            arena["active_quiz"] = None
            _write_store(ARENA_STATE_DB, arena)

            db = _read_store(PLAYERS_DB, {})
            record = ensure_player(db, message.author)
            record["coins"] += 160
            record["rating"] += 35
            quest_note = advance_quest(record, "quiz_1")
            db[str(message.author.id)] = record
            _write_store(PLAYERS_DB, db)

            extra = f"\n{quest_note}" if quest_note else ""
            await message.reply(f"Точный ответ! {message.author.mention} получает **160** монет и **+35** ELO.{extra}")

    await bot.process_commands(message)


@bot.command(name="старт")
async def prefix_start(ctx: commands.Context) -> None:
    if not ctx.guild or not isinstance(ctx.author, discord.Member):
        return
    perms = ctx.author.guild_permissions
    if not (perms.administrator or perms.manage_guild):
        await ctx.reply("Недостаточно прав для запуска инфраструктуры.", mention_author=False)
        return
    status = await ctx.reply("Создаю категории, каналы и роли...", mention_author=False)
    new_roles, new_channels = await provision_guild_blueprint(ctx.guild, ctx.author.id, ctx.channel)
    await status.edit(content=f"Готово: создано ролей **{new_roles}**, каналов **{new_channels}**.")


@bot.tree.command(name="start", description="Создать категории, каналы, роли и панель ролей на сервере")
async def start_slash(interaction: discord.Interaction) -> None:
    if not is_arbiter(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    new_roles, new_channels = await provision_guild_blueprint(interaction.guild, interaction.user.id, interaction.channel)
    await interaction.followup.send(f"Готово: создано ролей **{new_roles}**, каналов **{new_channels}**.", ephemeral=True)


@bot.tree.command(name="forge", description="Пересоздать/дополнить категории, каналы и роли")
async def forge(interaction: discord.Interaction) -> None:
    await start_slash(interaction)


@bot.tree.command(name="mute", description="Выдать тайм-аут участнику (в минутах)")
@app_commands.describe(member="Участник", minutes="Длительность в минутах", reason="Причина")
async def mute_cmd(interaction: discord.Interaction, member: discord.Member, minutes: int = 10, reason: str = "Нарушение правил") -> None:
    if not can_moderate(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    minutes = max(1, min(minutes, 40320))
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    try:
        await member.timeout(until, reason=reason)
    except discord.Forbidden:
        await interaction.response.send_message("Не удалось выдать мут (проверьте иерархию ролей).", ephemeral=True)
        return
    log_audit(interaction.guild.id, interaction.user.id, "mute", f"{member.id} {minutes}m: {reason}")
    embed = discord.Embed(title="🔇 Мут", description=f"{member.mention} замучен на **{minutes} мин.** · {reason}", color=discord.Color.orange())
    await send_sector_embed(interaction.guild, "audit-stream", embed)
    await interaction.response.send_message(f"{member.mention} замучен на **{minutes} мин.**", ephemeral=True)


@bot.tree.command(name="unmute", description="Снять тайм-аут с участника")
@app_commands.describe(member="Участник", reason="Причина")
async def unmute_cmd(interaction: discord.Interaction, member: discord.Member, reason: str = "Снятие мута") -> None:
    if not can_moderate(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    try:
        await member.timeout(None, reason=reason)
    except discord.Forbidden:
        await interaction.response.send_message("Не удалось снять мут.", ephemeral=True)
        return
    log_audit(interaction.guild.id, interaction.user.id, "unmute", f"{member.id}: {reason}")
    await interaction.response.send_message(f"Мут снят с {member.mention}.", ephemeral=True)


@bot.tree.command(name="kick", description="Кикнуть участника с сервера")
@app_commands.describe(member="Участник", reason="Причина")
async def kick_cmd(interaction: discord.Interaction, member: discord.Member, reason: str = "Кик модератором") -> None:
    if not can_moderate(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    try:
        await member.kick(reason=reason)
    except discord.Forbidden:
        await interaction.response.send_message("Не удалось кикнуть участника.", ephemeral=True)
        return
    log_audit(interaction.guild.id, interaction.user.id, "kick", f"{member.id}: {reason}")
    embed = discord.Embed(title="👢 Кик", description=f"{member.mention} кикнут · {reason}", color=discord.Color.red())
    await send_sector_embed(interaction.guild, "audit-stream", embed)
    await interaction.response.send_message(f"{member.mention} кикнут.", ephemeral=True)


@bot.tree.command(name="ban", description="Забанить участника на сервере")
@app_commands.describe(member="Участник", reason="Причина")
async def ban_cmd(interaction: discord.Interaction, member: discord.Member, reason: str = "Бан модератором") -> None:
    if not is_arbiter(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    try:
        await member.ban(reason=reason, delete_message_days=0)
    except discord.Forbidden:
        await interaction.response.send_message("Не удалось забанить участника.", ephemeral=True)
        return
    log_audit(interaction.guild.id, interaction.user.id, "ban", f"{member.id}: {reason}")
    embed = discord.Embed(title="🔨 Бан", description=f"{member.mention} забанен · {reason}", color=discord.Color.dark_red())
    await send_sector_embed(interaction.guild, "audit-stream", embed)
    await interaction.response.send_message(f"{member.mention} забанен.", ephemeral=True)


@bot.tree.command(name="unban", description="Разбанить пользователя по ID")
@app_commands.describe(user_id="Discord ID пользователя", reason="Причина")
async def unban_cmd(interaction: discord.Interaction, user_id: str, reason: str = "Разбан") -> None:
    if not is_arbiter(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    if not user_id.isdigit():
        await interaction.response.send_message("Укажите корректный числовой ID.", ephemeral=True)
        return
    user = discord.Object(id=int(user_id))
    try:
        await interaction.guild.unban(user, reason=reason)
    except Exception:
        await interaction.response.send_message("Не удалось разбанить пользователя.", ephemeral=True)
        return
    log_audit(interaction.guild.id, interaction.user.id, "unban", f"{user_id}: {reason}")
    await interaction.response.send_message(f"Пользователь `{user_id}` разбанен.", ephemeral=True)


@bot.tree.command(name="purge", description="Удалить последние N сообщений в канале")
@app_commands.describe(amount="Количество сообщений (1-100)")
async def purge_cmd(interaction: discord.Interaction, amount: int = 10) -> None:
    if not can_moderate(interaction) or not isinstance(interaction.channel, discord.TextChannel):
        await interaction.response.send_message("Команда доступна только в текстовом канале для модерации.", ephemeral=True)
        return
    amount = max(1, min(amount, 100))
    deleted = await interaction.channel.purge(limit=amount)
    if interaction.guild:
        log_audit(interaction.guild.id, interaction.user.id, "purge", f"ch={interaction.channel.id} count={len(deleted)}")
    await interaction.response.send_message(f"Удалено сообщений: **{len(deleted)}**.", ephemeral=True)


@bot.tree.command(name="slowmode", description="Установить кулдаун сообщений в канале (в секундах)")
@app_commands.describe(seconds="0 для отключения, до 21600")
async def slowmode_cmd(interaction: discord.Interaction, seconds: int = 0) -> None:
    if not can_moderate(interaction) or not isinstance(interaction.channel, discord.TextChannel):
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    seconds = max(0, min(seconds, 21600))
    await interaction.channel.edit(slowmode_delay=seconds)
    await interaction.response.send_message(f"Slowmode установлен: **{seconds} сек.**", ephemeral=True)


@bot.tree.command(name="lock", description="Закрыть текущий канал для отправки сообщений")
async def lock_cmd(interaction: discord.Interaction) -> None:
    if not is_arbiter(interaction) or not interaction.guild or not isinstance(interaction.channel, discord.TextChannel):
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    ow = interaction.channel.overwrites_for(interaction.guild.default_role)
    ow.send_messages = False
    await interaction.channel.set_permissions(interaction.guild.default_role, overwrite=ow)
    await interaction.response.send_message("Канал заблокирован.", ephemeral=True)


@bot.tree.command(name="unlock", description="Открыть текущий канал для отправки сообщений")
async def unlock_cmd(interaction: discord.Interaction) -> None:
    if not is_arbiter(interaction) or not interaction.guild or not isinstance(interaction.channel, discord.TextChannel):
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    ow = interaction.channel.overwrites_for(interaction.guild.default_role)
    ow.send_messages = None
    await interaction.channel.set_permissions(interaction.guild.default_role, overwrite=ow)
    await interaction.response.send_message("Канал разблокирован.", ephemeral=True)


@bot.tree.command(name="strike", description="Выдать предупреждение с записью в аудит")
@app_commands.describe(member="Участник", note="Причина")
async def strike(interaction: discord.Interaction, member: discord.Member, note: str) -> None:
    if not is_arbiter(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    db = _read_store(PLAYERS_DB, {})
    rec = ensure_player(db, member)
    rec["warnings"] += 1
    db[str(member.id)] = rec
    _write_store(PLAYERS_DB, db)
    log_audit(interaction.guild.id, interaction.user.id, "strike", f"{member.id}: {note}")
    embed = discord.Embed(title="⚠️ Предупреждение", description=f"{member.mention} · всего **{rec['warnings']}** · {note}", color=discord.Color.orange())
    await send_sector_embed(interaction.guild, "audit-stream", embed)
    await interaction.response.send_message("Предупреждение записано.", ephemeral=True)


@bot.tree.command(name="clear_strikes", description="Сбросить предупреждения участнику")
@app_commands.describe(member="Участник")
async def clear_strikes(interaction: discord.Interaction, member: discord.Member) -> None:
    if not is_arbiter(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    db = _read_store(PLAYERS_DB, {})
    rec = ensure_player(db, member)
    rec["warnings"] = 0
    db[str(member.id)] = rec
    _write_store(PLAYERS_DB, db)
    await interaction.response.send_message(f"Предупреждения {member.mention} обнулены.", ephemeral=True)


@bot.tree.command(name="role_grant", description="Выдать роль участнику")
@app_commands.describe(member="Участник", role="Роль")
async def role_grant(interaction: discord.Interaction, member: discord.Member, role: discord.Role) -> None:
    if not is_arbiter(interaction):
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    try:
        await member.add_roles(role, reason="Moderation role grant")
    except discord.Forbidden:
        await interaction.response.send_message("Недостаточно прав у бота.", ephemeral=True)
        return
    await interaction.response.send_message(f"Выдана роль {role.mention} участнику {member.mention}.", ephemeral=True)


@bot.tree.command(name="role_revoke", description="Снять роль с участника")
@app_commands.describe(member="Участник", role="Роль")
async def role_revoke(interaction: discord.Interaction, member: discord.Member, role: discord.Role) -> None:
    if not is_arbiter(interaction):
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    try:
        await member.remove_roles(role, reason="Moderation role revoke")
    except discord.Forbidden:
        await interaction.response.send_message("Недостаточно прав у бота.", ephemeral=True)
        return
    await interaction.response.send_message(f"Снята роль {role.mention} с {member.mention}.", ephemeral=True)


@bot.tree.command(name="audit_log", description="Показать последние записи модерации и аудита")
async def audit_log(interaction: discord.Interaction, limit: int = 10) -> None:
    if not is_arbiter(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    arena = _read_store(ARENA_STATE_DB, {"votes": {}, "active_quiz": None, "audit": []})
    items = [x for x in arena.get("audit", []) if x.get("guild") == interaction.guild.id][-max(1, min(limit, 25)):]
    if not items:
        await interaction.response.send_message("Журнал пуст.", ephemeral=True)
        return
    lines = [f"• **{x['event']}** (<@{x['actor']}>): {x['meta']}" for x in reversed(items)]
    await interaction.response.send_message("\n".join(lines), ephemeral=True)


@bot.tree.command(name="pool_role", description="Задать роль пула для рейтингового поиска 1v1")
@app_commands.describe(role="Роль участников сезона")
async def pool_role(interaction: discord.Interaction, role: discord.Role) -> None:
    if not is_arbiter(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    cfg = guild_cfg(interaction.guild.id)
    cfg["pool_role_id"] = role.id
    save_guild_cfg(interaction.guild.id, cfg)
    await interaction.response.send_message(f"Роль пула установлена: {role.mention}", ephemeral=True)


@bot.tree.command(name="queue", description="Найти соперника в сети по ближайшему ELO из роли пула")
@app_commands.describe(loadout="Формат или сетап боя")
async def queue_cmd(interaction: discord.Interaction, loadout: str = "Standard 1v1") -> None:
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return

    cfg = guild_cfg(interaction.guild.id)
    pool_role_id = cfg.get("pool_role_id")
    if not pool_role_id:
        await interaction.response.send_message("Сначала задайте роль пула через `/pool_role`.", ephemeral=True)
        return

    pool_role = interaction.guild.get_role(int(pool_role_id))
    if pool_role is None:
        await interaction.response.send_message("Настроенная роль пула не найдена.", ephemeral=True)
        return

    locks_store = get_active_locks()
    locks = locks_store["locks"]
    challenger = interaction.user

    if str(challenger.id) in locks:
        await interaction.response.send_message(
            "У вас уже открыт матч. Завершите его через `/report` или `/forfeit`.",
            ephemeral=True,
        )
        return

    online_candidates = [
        m
        for m in pool_role.members
        if not m.bot and m.id != challenger.id and m.status != discord.Status.offline
    ]
    if not online_candidates:
        await interaction.response.send_message("В сети нет доступных соперников с ролью пула.", ephemeral=True)
        return

    db = _read_store(PLAYERS_DB, {})
    caller_rec = ensure_player(db, challenger)
    caller_elo = int(caller_rec["rating"])

    scored: list[tuple[int, discord.Member, int]] = []
    for candidate in online_candidates:
        cand_rec = ensure_player(db, candidate)
        cand_elo = int(cand_rec["rating"])
        scored.append((abs(cand_elo - caller_elo), candidate, cand_elo))

    best_gap = min(item[0] for item in scored)
    ties = [(m, elo) for gap, m, elo in scored if gap == best_gap]
    ENTROPY.shuffle(ties)
    opponent, opponent_elo = ENTROPY.choice(ties)

    quest_note = advance_quest(caller_rec, "duel_1")
    db[str(challenger.id)] = caller_rec
    _write_store(PLAYERS_DB, db)

    locks[str(challenger.id)] = {"opponent_id": opponent.id, "loadout": loadout, "ts": int(time.time())}
    _write_store(MATCHES_DB, locks_store)

    embed = discord.Embed(title="🎯 Пара подобрана", color=discord.Color.from_rgb(205, 38, 62))
    embed.add_field(
        name="Дуэль",
        value=f"{challenger.mention} (**{caller_elo}** ELO) vs {opponent.mention} (**{opponent_elo}** ELO)",
        inline=False,
    )
    embed.add_field(name="Разница ELO", value=f"**{best_gap}**", inline=True)
    embed.add_field(name="Формат", value=f"**{loadout}**", inline=True)
    embed.set_footer(text="Только онлайн · Снятие блокировки через /report или /forfeit")

    await interaction.response.send_message(embed=embed)
    await send_sector_embed(interaction.guild, "queue-desk", embed)
    if quest_note:
        await interaction.followup.send(quest_note, ephemeral=True)


@bot.tree.command(name="report", description="Зафиксировать результат матча 1v1 и снять блокировку")
@app_commands.describe(winner="Победитель", loser="Проигравший", score="Счёт", loadout="Формат")
async def report(
    interaction: discord.Interaction,
    winner: discord.Member,
    loser: discord.Member,
    score: str,
    loadout: str = "Standard 1v1",
) -> None:
    if not can_record_match(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    if winner.id == loser.id:
        await interaction.response.send_message("Участники должны быть разными.", ephemeral=True)
        return

    db = _read_store(PLAYERS_DB, {})
    w_rec = ensure_player(db, winner)
    l_rec = ensure_player(db, loser)

    w_before = int(w_rec["rating"])
    l_before = int(l_rec["rating"])

    w_rec["wins"] += 1
    w_rec["streak"] += 1
    w_rec["best_streak"] = max(int(w_rec["best_streak"]), int(w_rec["streak"]))
    w_rec["rating"] = w_before + WIN_ELO_BASE
    w_rec["coins"] += 110
    w_quest = advance_quest(w_rec, "win_1")

    l_rec["losses"] += 1
    l_rec["streak"] = 0
    if int(l_rec.get("shields", 0)) > 0:
        l_rec["shields"] -= 1
        l_after = l_before
        shield_used = True
    else:
        l_after = max(0, l_before - LOSS_ELO_BASE)
        shield_used = False
    l_rec["rating"] = l_after

    w_tier, _ = effective_tier(w_rec)
    l_tier, _ = effective_tier(l_rec)
    w_rec["tier"] = w_tier
    l_rec["tier"] = l_tier

    db[str(winner.id)] = w_rec
    db[str(loser.id)] = l_rec
    _write_store(PLAYERS_DB, db)

    release_locks(winner.id, loser.id)
    append_match_history({
        "type": "win",
        "winner": winner.id,
        "loser": loser.id,
        "score": score,
        "loadout": loadout,
        "ts": int(time.time()),
    })

    await sync_tier_role(winner, w_tier)
    await sync_tier_role(loser, l_tier)

    shield_note = " (щит спас ELO)" if shield_used else ""
    embed = discord.Embed(title="⚔️ Протокол дуэли", color=discord.Color.from_rgb(205, 38, 62))
    embed.description = (
        f"**{winner.mention}** побеждает {loser.mention} со счётом **{score}** ({loadout})\n"
        f"• {winner.display_name}: **{w_before}** → **{w_rec['rating']}** ELO (*{w_tier}*)\n"
        f"• {loser.display_name}: **{l_before}** → **{l_rec['rating']}** ELO (*{l_tier}*){shield_note}"
    )
    await interaction.response.send_message(embed=embed)
    await send_sector_embed(interaction.guild, "match-ledger", embed)
    await publish_standings(interaction.guild)
    if w_quest:
        await interaction.followup.send(w_quest, ephemeral=True)


@bot.tree.command(name="forfeit", description="Зафиксировать неявку/отказ: штраф нарушителю и победа сопернику")
@app_commands.describe(offender="Отказавшийся", opponent="Соперник", reason="Причина")
async def forfeit(
    interaction: discord.Interaction,
    offender: discord.Member,
    opponent: discord.Member,
    reason: str = "Технический отказ",
) -> None:
    if not can_record_match(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    if offender.id == opponent.id:
        await interaction.response.send_message("Участники должны быть разными.", ephemeral=True)
        return

    db = _read_store(PLAYERS_DB, {})
    o_rec = ensure_player(db, offender)
    p_rec = ensure_player(db, opponent)

    o_before = int(o_rec["rating"])
    p_before = int(p_rec["rating"])

    o_rec["losses"] += 1
    o_rec["forfeits"] += 1
    o_rec["streak"] = 0
    o_rec["rating"] = max(0, o_before - FORFEIT_PENALTY)

    p_rec["wins"] += 1
    p_rec["streak"] += 1
    p_rec["best_streak"] = max(int(p_rec["best_streak"]), int(p_rec["streak"]))
    p_rec["rating"] = p_before + WIN_ELO_BASE
    p_rec["coins"] += 100

    o_tier, _ = effective_tier(o_rec)
    p_tier, _ = effective_tier(p_rec)
    o_rec["tier"] = o_tier
    p_rec["tier"] = p_tier

    db[str(offender.id)] = o_rec
    db[str(opponent.id)] = p_rec
    _write_store(PLAYERS_DB, db)

    release_locks(offender.id, opponent.id)
    append_match_history({"type": "forfeit", "offender": offender.id, "opponent": opponent.id, "reason": reason, "ts": int(time.time())})

    await sync_tier_role(offender, o_tier)
    await sync_tier_role(opponent, p_tier)

    embed = discord.Embed(
        title="🚫 Технический исход",
        description=f"{offender.mention} не вышел против {opponent.mention} ({reason}).\n• {offender.display_name}: {o_before} → **{o_rec['rating']}** ELO\n• {opponent.display_name}: {p_before} → **{p_rec['rating']}** ELO",
        color=discord.Color.orange(),
    )
    await interaction.response.send_message(embed=embed)
    await send_sector_embed(interaction.guild, "match-ledger", embed)
    await publish_standings(interaction.guild)


@bot.tree.command(name="release_queue", description="Снять блокировки поиска у всех или конкретного игрока")
@app_commands.describe(member="Игрок (если пусто — сбросить всем)")
async def release_queue(interaction: discord.Interaction, member: discord.Member | None = None) -> None:
    if not is_arbiter(interaction):
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    if member:
        release_locks(member.id)
        await interaction.response.send_message(f"Блокировка снята с {member.mention}.", ephemeral=True)
    else:
        _write_store(MATCHES_DB, {"locks": {}, "history": get_active_locks()["history"]})
        await interaction.response.send_message("Все блокировки поиска сняты.", ephemeral=True)


@bot.tree.command(name="profile", description="Карточка игрока: ELO, тир, серия, баланс и контракты")
@app_commands.describe(member="Игрок")
async def profile(interaction: discord.Interaction, member: discord.Member | None = None) -> None:
    target = member or interaction.user
    db = _read_store(PLAYERS_DB, {})
    rec = ensure_player(db, target)
    _write_store(PLAYERS_DB, db)
    tier_name, tier_color = effective_tier(rec)

    title_line = f"\nТитул: **{rec['active_title']}**" if rec.get("active_title") else ""
    embed = discord.Embed(
        title=f"🪪 {target.display_name}",
        description=f"Тир: **{tier_name}** · ELO: **{rec['rating']}** · W/L: **{rec['wins']}/{rec['losses']}**{title_line}",
        color=tier_color,
    )
    embed.add_field(name="Монеты", value=str(rec["coins"]), inline=True)
    embed.add_field(name="Серия", value=f"{rec['streak']} (макс {rec['best_streak']})", inline=True)
    embed.add_field(name="Щиты", value=str(rec["shields"]), inline=True)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="claim", description="Ежедневная награда с учётом серии")
async def claim(interaction: discord.Interaction) -> None:
    if not isinstance(interaction.user, discord.Member):
        return
    db = _read_store(PLAYERS_DB, {})
    rec = ensure_player(db, interaction.user)
    now = int(time.time())
    left = 86400 - (now - int(rec["last_daily"]))
    if left > 0:
        await interaction.response.send_message(f"Доступно через **{left // 3600}ч {(left % 3600) // 60}м**.", ephemeral=True)
        return
    payout = DAILY_BASE_COINS + min(int(rec["streak"]), 12) * STREAK_STEP_COINS
    rec["coins"] += payout
    rec["rating"] += 20
    rec["last_daily"] = now
    db[str(interaction.user.id)] = rec
    _write_store(PLAYERS_DB, db)
    await interaction.response.send_message(f"Получено **+{payout}** монет и **+20** ELO.", ephemeral=True)


@bot.tree.command(name="flip", description="Ставка на монетку")
@app_commands.describe(choice="сторона", amount="сумма")
@app_commands.choices(
    choice=[
        app_commands.Choice(name="орёл", value="heads"),
        app_commands.Choice(name="решка", value="tails"),
    ]
)
async def flip(interaction: discord.Interaction, choice: str, amount: int) -> None:
    if not isinstance(interaction.user, discord.Member) or amount <= 0:
        await interaction.response.send_message("Укажите сумму больше нуля.", ephemeral=True)
        return
    db = _read_store(PLAYERS_DB, {})
    rec = ensure_player(db, interaction.user)
    if rec["coins"] < amount:
        await interaction.response.send_message("Недостаточно монет.", ephemeral=True)
        return
    result = ENTROPY.choice(["heads", "tails"])
    if result == choice:
        rec["coins"] += amount
        msg = f"Выпало **{'орёл' if result == 'heads' else 'решка'}**. Выигрыш **+{amount}** монет."
    else:
        rec["coins"] -= amount
        msg = f"Выпало **{'орёл' if result == 'heads' else 'решка'}**. Потеря **-{amount}** монет."
    q_msg = advance_quest(rec, "coin_3")
    db[str(interaction.user.id)] = rec
    _write_store(PLAYERS_DB, db)
    await interaction.response.send_message(f"{msg} (баланс: **{rec['coins']}**)" + (f"\n{q_msg}" if q_msg else ""))


@bot.tree.command(name="shop", description="Купить предмет или ключ в магазине")
@app_commands.describe(item="Товар")
@app_commands.choices(
    item=[app_commands.Choice(name=f"{desc} ({price})", value=key) for key, (price, desc) in SHOP_CATALOG.items()]
)
async def shop(interaction: discord.Interaction, item: str) -> None:
    if not isinstance(interaction.user, discord.Member) or item not in SHOP_CATALOG:
        return
    price, desc = SHOP_CATALOG[item]
    db = _read_store(PLAYERS_DB, {})
    rec = ensure_player(db, interaction.user)
    if rec["coins"] < price:
        await interaction.response.send_message("Недостаточно монет.", ephemeral=True)
        return
    rec["coins"] -= price
    now = int(time.time())
    if item == "banner_boost":
        rec["boost_until"] = max(now, int(rec["boost_until"])) + 86400
    elif item == "shield_token":
        rec["shields"] += 1
    elif item == "title_vanguard":
        if "Vanguard" not in rec["titles"]:
            rec["titles"].append("Vanguard")
        rec["active_title"] = "Vanguard"
    elif item == "crate_key":
        loot = ENTROPY.choice([80, 180, 320, 500])
        rec["coins"] += loot
        db[str(interaction.user.id)] = rec
        _write_store(PLAYERS_DB, db)
        await interaction.response.send_message(f"Сундук открыт: выпало **{loot}** монет!", ephemeral=True)
        return
    db[str(interaction.user.id)] = rec
    _write_store(PLAYERS_DB, db)
    await interaction.response.send_message(f"Куплено: **{desc}**.", ephemeral=True)


@bot.tree.command(name="wager", description="Бросить вызов на монеты с кнопками")
@app_commands.describe(opponent="Соперник", stake="Ставка")
async def wager(interaction: discord.Interaction, opponent: discord.Member, stake: int = 50) -> None:
    if not isinstance(interaction.user, discord.Member) or opponent.bot or opponent.id == interaction.user.id or stake <= 0:
        await interaction.response.send_message("Некорректные параметры дуэли.", ephemeral=True)
        return
    embed = discord.Embed(
        title="🎲 Вызов на ставку",
        description=f"{interaction.user.mention} предлагает {opponent.mention} дуэль на **{stake}** монет.",
        color=discord.Color.gold(),
    )
    await interaction.response.send_message(embed=embed, view=WagerView(interaction.user.id, opponent.id, stake))


@bot.tree.command(name="vote", description="Создать голосование с кнопками")
@app_commands.describe(title="Тема", options="Варианты через точку с запятой (;)")
async def vote(interaction: discord.Interaction, title: str, options: str) -> None:
    choices = [x.strip() for x in options.split(";") if x.strip()][:4]
    if len(choices) < 2:
        await interaction.response.send_message("Укажите минимум 2 варианта через `;`.", ephemeral=True)
        return
    vote_id = str(int(time.time() * 1000))
    arena = _read_store(ARENA_STATE_DB, {"votes": {}, "active_quiz": None, "audit": []})
    arena.setdefault("votes", {})[vote_id] = {"title": title, "choices": choices, "ballots": {}}
    _write_store(ARENA_STATE_DB, arena)
    embed = discord.Embed(
        title=f"🗳️ {title}",
        description="\n".join(f"**{i + 1}.** {opt} — **0**" for i, opt in enumerate(choices)),
        color=discord.Color.from_rgb(56, 132, 255),
    )
    await interaction.response.send_message(embed=embed, view=VoteBoardView(vote_id, choices))


@bot.tree.command(name="quiz", description="Запустить быстрый вопрос с призом")
async def quiz_cmd(interaction: discord.Interaction) -> None:
    if not interaction.channel:
        return
    prompt, answer, aliases = ENTROPY.choice(QUIZ_DECK)
    arena = _read_store(ARENA_STATE_DB, {"votes": {}, "active_quiz": None, "audit": []})
    arena["active_quiz"] = {"channel_id": interaction.channel.id, "answer": answer, "aliases": aliases}
    _write_store(ARENA_STATE_DB, arena)
    await interaction.response.send_message(f"🧩 **Вопрос:** {prompt}\nПервый верный ответ в чате получит **160** монет и **+35** ELO.")


@bot.tree.command(name="cup_grid", description="Собрать сетку мини-турнира из участников в сети")
@app_commands.describe(slots="4 или 8")
async def cup_grid(interaction: discord.Interaction, slots: int = 8) -> None:
    if not interaction.guild:
        return
    online = [m for m in interaction.guild.members if not m.bot and m.status != discord.Status.offline]
    ENTROPY.shuffle(online)
    size = 4 if slots <= 4 else 8
    roster = online[:size]
    if len(roster) < 2:
        await interaction.response.send_message("Недостаточно игроков в сети.", ephemeral=True)
        return
    matchups = [f"**{i // 2 + 1}.** {roster[i].mention} vs {roster[i + 1].mention}" for i in range(0, len(roster) - 1, 2)]
    embed = discord.Embed(title="🏆 Сетка кубка", description="\n".join(matchups), color=discord.Color.gold())
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="open_ticket", description="Создать приватный тикет с арбитрами")
@app_commands.describe(subject="Тема обращения")
async def open_ticket(interaction: discord.Interaction, subject: str) -> None:
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return
    cfg = guild_cfg(interaction.guild.id)
    arbiter_role = interaction.guild.get_role(int(cfg["roles"]["Grand Arbiter"])) if cfg.get("roles", {}).get("Grand Arbiter") else None
    overwrites: dict[discord.abc.Snowflake, discord.PermissionOverwrite] = {
        interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
        interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True),
        interaction.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True),
    }
    if arbiter_role:
        overwrites[arbiter_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
    ch = await interaction.guild.create_text_channel(f"case-{interaction.user.name[:10]}".lower(), overwrites=overwrites)
    await ch.send(f"{interaction.user.mention} открыл обращение: **{subject}**")
    await interaction.response.send_message(f"Канал создан: {ch.mention}", ephemeral=True)


@bot.tree.command(name="pin_tier", description="Закрепить тир игроку вручную")
@app_commands.describe(member="Игрок", tier="Тир")
@app_commands.choices(tier=[app_commands.Choice(name=name, value=name) for _, name, _ in TIERS])
async def pin_tier(interaction: discord.Interaction, member: discord.Member, tier: str) -> None:
    if not is_arbiter(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    db = _read_store(PLAYERS_DB, {})
    rec = ensure_player(db, member)
    rec["pinned_tier"] = tier
    rec["tier"] = tier
    db[str(member.id)] = rec
    _write_store(PLAYERS_DB, db)
    await sync_tier_role(member, tier)
    log_audit(interaction.guild.id, interaction.user.id, "pin_tier", f"{member.id} -> {tier}")
    await interaction.response.send_message(f"Для {member.mention} закреплён тир **{tier}**.", ephemeral=True)


@bot.tree.command(name="season_wipe", description="Обнулить статистику участников роли пула и выдать стартовый тир")
async def season_wipe(interaction: discord.Interaction) -> None:
    if not is_arbiter(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    cfg = guild_cfg(interaction.guild.id)
    pool_role_id = cfg.get("pool_role_id")
    if not pool_role_id:
        await interaction.response.send_message("Роль пула не задана.", ephemeral=True)
        return
    pool_role = interaction.guild.get_role(int(pool_role_id))
    if not pool_role:
        await interaction.response.send_message("Роль пула не найдена.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    db = _read_store(PLAYERS_DB, {})
    count = 0
    for member in pool_role.members:
        if member.bot:
            continue
        rec = ensure_player(db, member)
        rec["rating"] = 0
        rec["wins"] = 0
        rec["losses"] = 0
        rec["forfeits"] = 0
        rec["streak"] = 0
        rec["pinned_tier"] = None
        rec["tier"] = TIERS[0][1]
        db[str(member.id)] = rec
        await sync_tier_role(member, TIERS[0][1])
        count += 1
    _write_store(PLAYERS_DB, db)
    _write_store(MATCHES_DB, {"locks": {}, "history": get_active_locks()["history"]})
    log_audit(interaction.guild.id, interaction.user.id, "season_wipe", f"members={count}")
    await publish_standings(interaction.guild)
    await interaction.followup.send(f"Сезон обнулён для **{count}** участников.", ephemeral=True)


@bot.tree.command(name="board_sync", description="Принудительно перерисовать таблицу лидеров")
async def board_sync(interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
    if not is_arbiter(interaction) or not interaction.guild:
        await interaction.response.send_message("Недостаточно прав.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    status = await publish_standings(interaction.guild, target_channel=channel)
    await interaction.followup.send(status, ephemeral=True)


def main() -> None:
    token = load_bot_token()
    launch_health_server()
    bot.run(token)


if __name__ == "__main__":
    main()
