import os
import random
import asyncio
import logging
import re
import io
import textwrap
import urllib.request
from datetime import datetime, timedelta, timezone

import asyncpg
import discord
from discord import app_commands
from discord.ext import commands, tasks
import pytz
import emoji
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

# -----------------------------------------
# LOGGING
# -----------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("crown-bot")

# Title graphics (application/server emojis — side-by-side banner)
EMOJI_LB_TITLE = (
    "<:Lb1:1571043671888101426>"
    "<:Lb2:1571043673146269736>"
    "<:Lb3:1571043674022739968>"
    "<:Lb4:1571043676078080000>"
    "<:Lb5:1571043677130854500>"
    "<:Lb6:1571043677713997845>"
    "<:Lb7:1571043675209863288>"
)
EMOJI_CROWN_TITLE = (
    "<:C1:1571044410626539560>"
    "<:C2:1571044411381649508>"
    "<:C3:1571044412497203250>"
    "<:C4:1571044413835182120>"
    "<:C5:1571044414628040734>"
)
EMOJI_POWERS_TITLE = (
    "<:P1:1571190312016290003>"
    "<:P2:1571190307998015498>"
    "<:P3:1571190313039564970>"
    "<:P4:1571190309726195763>"
    "<:P5:1571190308593606757>"
)
EMOJI_CURSE_TITLE = (
    "<:Curse1:1571286924017012858>"
    "<:Curse2:1571286926336589964>"
    "<:Curse3:1571286927125254254>"
    "<:Curse4:1571286927921905714>"
    "<:Curse5:1571286925480824954>"
)
EMOJI_TARGET_TITLE = (
    "<:Target1:1571286987346940076>"
    "<:Target2:1571286986331918497>"
    "<:Target3:1571286990031298590>"
    "<:Target4:1571286990496993323>"
    "<:Target5:1571286988647170210>"
)
EMOJI_JESTER_TITLE = (
    "<:Jester1:1571287039775604948>"
    "<:Jester2:1571287042300711042>"
    "<:Jester3:1571287041550065784>"
    "<:Jester4:1571287043198160936>"
    "<:Jester5:1571287040610533537>"
)
EMOJI_MIME_TITLE = (
    "<:Mime1:1571287087288946708>"
    "<:Mime2:1571287090254188584>"
    "<:Mime3:1571287089188835348>"
    "<:Mime4:1571287091160158430>"
    "<:Mime5:1571287092183699557>"
)
EMOJI_CRINGE_TITLE = (
    "<:Cringe1:1571287157291618455>"
    "<:Cringe2:1571287158269149204>"
    "<:Cringe3:1571287156293378108>"
    "<:Cringe4:1571287160852844565>"
    "<:Cringe5:1571287159514726460>"
)



# -----------------------------------------
# BOT + INTENTS
# -----------------------------------------

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree

# -----------------------------------------
# DATABASE CONNECTION
# -----------------------------------------

# Require the env var — never hardcode credentials in source.
DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL environment variable is required. "
        "Do not hardcode credentials in the source code."
    )

pool: asyncpg.Pool | None = None


async def init_db():
    global pool
    if pool is not None:
        return

    pool = await asyncpg.create_pool(DATABASE_URL)

    async with pool.acquire() as conn:
        # Guild settings
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS guild_settings (
            guild_id BIGINT PRIMARY KEY,
            announce_channel_id BIGINT,
            champion_vc_id BIGINT,
            sticky_channel_id BIGINT,
            sticky_webhook_url TEXT,
            timezone_str TEXT DEFAULT 'EST',
            reset_hour INT DEFAULT 0,
            reset_minute INT DEFAULT 0,
            current_champion_id BIGINT,
            last_reset_date DATE,
            speak_minutes INT DEFAULT 20160,
            speak_enabled BOOLEAN DEFAULT FALSE,
            kicker_bypass_role BIGINT
        );
        """)

        # Ensure sticky columns exist on older databases
        await conn.execute("""
        ALTER TABLE guild_settings
        ADD COLUMN IF NOT EXISTS sticky_channel_id BIGINT;
        """)
        await conn.execute("""
        ALTER TABLE guild_settings
        ADD COLUMN IF NOT EXISTS sticky_webhook_url TEXT;
        """)

        # Daily message counts (now with last_message)
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS message_counts (
            guild_id BIGINT,
            user_id BIGINT,
            count BIGINT DEFAULT 0,
            last_message TIMESTAMP,
            PRIMARY KEY (guild_id, user_id)
        );
        """)

        # Ensure last_message exists even if table pre-existed
        await conn.execute("""
        ALTER TABLE message_counts
        ADD COLUMN IF NOT EXISTS last_message TIMESTAMP;
        """)

        # All-time wins
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS all_time_wins (
            guild_id BIGINT,
            user_id BIGINT,
            wins BIGINT DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """)

        # Crown uses
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS crown_uses (
            guild_id BIGINT,
            user_id BIGINT,
            curse_used BIGINT DEFAULT 0,
            mime_used BIGINT DEFAULT 0,
            jester_used BIGINT DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """)

        # Victim stats
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS victim_stats (
            guild_id BIGINT,
            user_id BIGINT,
            cursed BIGINT DEFAULT 0,
            mimed BIGINT DEFAULT 0,
            jestered BIGINT DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """)

        # Active effects
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS active_effects (
            guild_id BIGINT PRIMARY KEY,
            cursed_user BIGINT,
            curse_until TIMESTAMP,
            mimed_user BIGINT,
            mime_until TIMESTAMP,
            jester_user BIGINT,
            jester_until TIMESTAMP
        );
        """)

        # Champion role settings
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS crown_settings (
            guild_id BIGINT PRIMARY KEY,
            role_id BIGINT
        );
        """)

        # Daily power usage
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS daily_power_usage (
            guild_id BIGINT,
            user_id BIGINT,
            curse_used_today BOOLEAN DEFAULT FALSE,
            mime_used_today BOOLEAN DEFAULT FALSE,
            jester_used_today BOOLEAN DEFAULT FALSE,
            cringe_uses_today INT DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """)

        await conn.execute("""
        ALTER TABLE daily_power_usage
        ADD COLUMN IF NOT EXISTS cringe_uses_today INT DEFAULT 0;
        """)
        await conn.execute("""
        ALTER TABLE daily_power_usage
        ADD COLUMN IF NOT EXISTS target_used_today BOOLEAN DEFAULT FALSE;
        """)
        await conn.execute("""
        ALTER TABLE active_effects
        ADD COLUMN IF NOT EXISTS targeted_user BIGINT;
        """)
        await conn.execute("""
        ALTER TABLE active_effects
        ADD COLUMN IF NOT EXISTS target_until TIMESTAMP;
        """)
        await conn.execute("""
        ALTER TABLE crown_uses
        ADD COLUMN IF NOT EXISTS target_used BIGINT DEFAULT 0;
        """)
        await conn.execute("""
        ALTER TABLE victim_stats
        ADD COLUMN IF NOT EXISTS targeted BIGINT DEFAULT 0;
        """)

        # D_ZLove total tracker
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS d_zlove_total (
            id INT PRIMARY KEY,
            total BIGINT DEFAULT 0
        );
        """)

        # Ensure a single row exists
        await conn.execute("""
        INSERT INTO d_zlove_total (id, total)
        VALUES (1, 0)
        ON CONFLICT (id) DO NOTHING;
        """)

        # Sticky note balances (earned by winning the crown)
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS sticky_balances (
            guild_id BIGINT,
            user_id BIGINT,
            balance INT DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """)

        # Ghost mode — admins hidden from crown / message counts
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS ghosted_users (
            guild_id BIGINT,
            user_id BIGINT,
            PRIMARY KEY (guild_id, user_id)
        );
        """)

        # Cringe power — forced Halloween nicknames
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS cringe_effects (
            guild_id BIGINT,
            user_id BIGINT,
            original_nick TEXT,
            cringe_nick TEXT NOT NULL,
            until_ts TIMESTAMP NOT NULL,
            PRIMARY KEY (guild_id, user_id)
        );
        """)

        # Who has already been cringed today (unique targets only)
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS cringe_targets_today (
            guild_id BIGINT,
            target_id BIGINT,
            PRIMARY KEY (guild_id, target_id)
        );
        """)

        # Optional all-time cringe cast/victim counters
        await conn.execute("""
        ALTER TABLE crown_uses
        ADD COLUMN IF NOT EXISTS cringe_used BIGINT DEFAULT 0;
        """)
        await conn.execute("""
        ALTER TABLE victim_stats
        ADD COLUMN IF NOT EXISTS cringed BIGINT DEFAULT 0;
        """)

        # Hangouts
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS hangouts (
            guild_id BIGINT NOT NULL,
            hangout_id TEXT NOT NULL,
            creator_id BIGINT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            starts_at TIMESTAMP NOT NULL,
            timezone_str TEXT NOT NULL,
            color INT,
            is_public BOOLEAN NOT NULL DEFAULT TRUE,
            channel_id BIGINT,
            message_id BIGINT,
            reminded BOOLEAN NOT NULL DEFAULT FALSE,
            closed BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP NOT NULL DEFAULT (NOW() AT TIME ZONE 'UTC'),
            PRIMARY KEY (guild_id, hangout_id)
        );
        """)
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS hangout_attendees (
            guild_id BIGINT NOT NULL,
            hangout_id TEXT NOT NULL,
            user_id BIGINT NOT NULL,
            PRIMARY KEY (guild_id, hangout_id, user_id)
        );
        """)

    log.info("Database initialized and tables ensured.")


async def ensure_db():
    global pool
    if pool is None:
        await init_db()


# -----------------------------------------
# GUILD SETTINGS + HELPERS
# -----------------------------------------

async def get_guild_settings(guild_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM guild_settings WHERE guild_id = $1", guild_id)

        if row is None:
            await conn.execute("""
                INSERT INTO guild_settings (guild_id)
                VALUES ($1)
            """, guild_id)

            return {
                "guild_id": guild_id,
                "announce_channel_id": None,
                "champion_vc_id": None,
                "sticky_channel_id": None,
                "sticky_webhook_url": None,
                "timezone_str": "EST",
                "reset_hour": 0,
                "reset_minute": 0,
                "current_champion_id": None,
                "last_reset_date": None,
                "speak_minutes": 20160,
                "speak_enabled": False,
                "kicker_bypass_role": None
            }

        return dict(row)


def get_tz(settings: dict):
    try:
        return pytz.timezone(settings["timezone_str"])
    except Exception:
        return pytz.timezone("EST")


def clean_display_name(name: str) -> str:
    return name.replace(" 🤡", "").replace("🤡", "").strip()


def utcnow() -> datetime:
    """Timezone-aware UTC now."""
    return datetime.now(timezone.utc)


def to_naive_utc(dt: datetime) -> datetime:
    """Convert aware datetime to naive UTC for storage (asyncpg TIMESTAMP)."""
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


# -----------------------------------------
# MESSAGE + STATS HELPERS
# -----------------------------------------

async def increment_message_count(guild_id: int, user_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO message_counts (guild_id, user_id, count, last_message)
            VALUES ($1, $2, 1, NOW())
            ON CONFLICT (guild_id, user_id)
            DO UPDATE SET
                count = message_counts.count + 1,
                last_message = NOW()
        """, guild_id, user_id)


async def reset_daily_counts(guild_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM message_counts WHERE guild_id = $1", guild_id)


async def get_top_user(guild_id: int):
    """Top non-ghosted user by daily message count."""
    await ensure_db()
    async with pool.acquire() as conn:
        return await conn.fetchrow("""
            SELECT mc.user_id, mc.count
            FROM message_counts mc
            WHERE mc.guild_id = $1
              AND NOT EXISTS (
                  SELECT 1 FROM ghosted_users g
                  WHERE g.guild_id = mc.guild_id AND g.user_id = mc.user_id
              )
            ORDER BY mc.count DESC
            LIMIT 1
        """, guild_id)


# -----------------------------------------
# GHOST MODE (admin — hidden from crown)
# -----------------------------------------

async def is_ghosted(guild_id: int, user_id: int) -> bool:
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT 1 FROM ghosted_users
            WHERE guild_id = $1 AND user_id = $2
        """, guild_id, user_id)
    return row is not None


async def set_ghosted(guild_id: int, user_id: int, enabled: bool):
    await ensure_db()
    async with pool.acquire() as conn:
        if enabled:
            await conn.execute("""
                INSERT INTO ghosted_users (guild_id, user_id)
                VALUES ($1, $2)
                ON CONFLICT (guild_id, user_id) DO NOTHING
            """, guild_id, user_id)
            # Drop any existing daily count so leftover scores can't win the crown
            await conn.execute("""
                DELETE FROM message_counts
                WHERE guild_id = $1 AND user_id = $2
            """, guild_id, user_id)
        else:
            await conn.execute("""
                DELETE FROM ghosted_users
                WHERE guild_id = $1 AND user_id = $2
            """, guild_id, user_id)


# -----------------------------------------
# STICKY BALANCE HELPERS
# -----------------------------------------

STICKY_MAX_BALANCE = 100
STICKY_REWARD_ON_CROWN = 2


async def get_sticky_balance(guild_id: int, user_id: int) -> int:
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT balance FROM sticky_balances
            WHERE guild_id = $1 AND user_id = $2
        """, guild_id, user_id)
    return row["balance"] if row else 0


async def add_stickies(guild_id: int, user_id: int, amount: int) -> int:
    """Add stickies, capped at STICKY_MAX_BALANCE. Returns new balance."""
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            INSERT INTO sticky_balances (guild_id, user_id, balance)
            VALUES ($1, $2, $3)
            ON CONFLICT (guild_id, user_id)
            DO UPDATE SET balance = LEAST(sticky_balances.balance + $3, $4)
            RETURNING balance
        """, guild_id, user_id, amount, STICKY_MAX_BALANCE)
    return row["balance"]


async def spend_sticky(guild_id: int, user_id: int) -> bool:
    """Spend 1 sticky if available. Returns True on success."""
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            UPDATE sticky_balances
            SET balance = balance - 1
            WHERE guild_id = $1 AND user_id = $2 AND balance > 0
            RETURNING balance
        """, guild_id, user_id)
    return row is not None


def format_sticky_count(n: int) -> str:
    """Display 💯 when at max, otherwise the number."""
    if n >= STICKY_MAX_BALANCE:
        return "💯"
    return str(n)


async def increment_crown_use(guild_id: int, user_id: int, power: str):
    col = {
        "curse": "curse_used",
        "mime": "mime_used",
        "jester": "jester_used",
        "cringe": "cringe_used",
        "target": "target_used",
    }.get(power)
    if not col:
        return

    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute(f"""
            INSERT INTO crown_uses (guild_id, user_id, {col})
            VALUES ($1, $2, 1)
            ON CONFLICT (guild_id, user_id)
            DO UPDATE SET {col} = crown_uses.{col} + 1
        """, guild_id, user_id)


async def increment_victim_stat(guild_id: int, user_id: int, power: str):
    col = {
        "curse": "cursed",
        "mime": "mimed",
        "jester": "jestered",
        "cringe": "cringed",
        "target": "targeted",
    }.get(power)
    if not col:
        return

    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute(f"""
            INSERT INTO victim_stats (guild_id, user_id, {col})
            VALUES ($1, $2, 1)
            ON CONFLICT (guild_id, user_id)
            DO UPDATE SET {col} = victim_stats.{col} + 1
        """, guild_id, user_id)


async def set_active_effect(guild_id: int, effect_type: str, user_id: int, until_utc: datetime):
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT * FROM active_effects WHERE guild_id = $1
        """, guild_id)

        cursed_user = row["cursed_user"] if row else None
        curse_until = row["curse_until"] if row else None
        mimed_user = row["mimed_user"] if row else None
        mime_until = row["mime_until"] if row else None
        jester_user = row["jester_user"] if row else None
        jester_until = row["jester_until"] if row else None
        targeted_user = row["targeted_user"] if row and "targeted_user" in row.keys() else None
        target_until = row["target_until"] if row and "target_until" in row.keys() else None

        naive_until = to_naive_utc(until_utc)

        if effect_type == "curse":
            cursed_user = user_id
            curse_until = naive_until
        elif effect_type == "mime":
            mimed_user = user_id
            mime_until = naive_until
        elif effect_type == "jester":
            jester_user = user_id
            jester_until = naive_until
        elif effect_type == "target":
            targeted_user = user_id
            target_until = naive_until

        await conn.execute("""
            INSERT INTO active_effects (
                guild_id, cursed_user, curse_until, mimed_user, mime_until,
                jester_user, jester_until, targeted_user, target_until
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ON CONFLICT (guild_id)
            DO UPDATE SET
                cursed_user = EXCLUDED.cursed_user,
                curse_until = EXCLUDED.curse_until,
                mimed_user = EXCLUDED.mimed_user,
                mime_until = EXCLUDED.mime_until,
                jester_user = EXCLUDED.jester_user,
                jester_until = EXCLUDED.jester_until,
                targeted_user = EXCLUDED.targeted_user,
                target_until = EXCLUDED.target_until
        """, guild_id, cursed_user, curse_until, mimed_user, mime_until,
           jester_user, jester_until, targeted_user, target_until)


async def reset_daily_power_usage(guild_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute("""
            DELETE FROM daily_power_usage WHERE guild_id = $1
        """, guild_id)


# -----------------------------------------
# CHAMPION ROLE
# -----------------------------------------

async def apply_champion_role(guild: discord.Guild, new_champion: discord.Member):
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT role_id FROM crown_settings WHERE guild_id = $1",
            guild.id
        )

    if not row or not row["role_id"]:
        return

    role = guild.get_role(row["role_id"])
    if not role:
        return

    for member in role.members:
        if member != new_champion:
            try:
                await member.remove_roles(role, reason="New champion crowned")
            except Exception as e:
                log.warning("Failed to remove champion role from %s: %s", member.id, e)

    if new_champion and role not in new_champion.roles:
        try:
            await new_champion.add_roles(role, reason="Champion crowned")
        except Exception as e:
            log.warning("Failed to add champion role to %s: %s", new_champion.id, e)


# -----------------------------------------
# DAILY RESET LOGIC + LOOP
# -----------------------------------------

async def clear_nickname_effects_for_guild(guild: discord.Guild):
    """
    Lift jester / cringe nicks before crowning so role, VC, and presence
    use real names — not temporary power nicknames.

    Order matters: restore cringe originals FIRST, then strip leftover 🤡
    from jester-only users. Doing jester cleanup first used to leave people
    stuck on the mid-stack name (e.g. cringe name without the clown).
    """
    await ensure_db()

    # Snapshot cringe rows, then delete them
    async with pool.acquire() as conn:
        cringe_rows = await conn.fetch("""
            SELECT user_id, original_nick FROM cringe_effects
            WHERE guild_id = $1
        """, guild.id)
        await conn.execute(
            "DELETE FROM cringe_effects WHERE guild_id = $1", guild.id
        )

    # Clear jester flags in DB
    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE active_effects
            SET jester_user = NULL,
                jester_until = NULL
            WHERE guild_id = $1
        """, guild.id)

    cringed_ids = {row["user_id"] for row in cringe_rows}

    # 1) Full restore for everyone who was cringed (ignores current 🤡 / forced name)
    for row in cringe_rows:
        member = guild.get_member(row["user_id"])
        if member:
            await restore_cringe_nick(member, row["original_nick"])

    # 2) Jester-only: strip 🤡 from people who were NOT cringed
    for member in guild.members:
        if member.id in cringed_ids:
            continue
        if "🤡" in (member.display_name or ""):
            try:
                new_name = clean_display_name(member.display_name)
                # If stripping leaves nothing useful, clear the nick
                nick_to_set = new_name if new_name else None
                if member.nick != nick_to_set:
                    await member.edit(nick=nick_to_set)
            except Exception as e:
                log.warning("Failed to clean jester nick for %s: %s", member.id, e)


async def perform_reset_for_guild(guild: discord.Guild, settings: dict, now: datetime):
    await ensure_db()

    # Mark today as handled unconditionally — otherwise a day with zero
    # messages would leave last_reset_date unchanged, and the catch-up
    # check in daily_reset_loop would re-trigger this function every
    # single minute for the rest of that day.
    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE guild_settings
            SET last_reset_date = $1
            WHERE guild_id = $2
        """, now.date(), guild.id)

    # Strip jester/cringe nicks FIRST so the crown uses real display names
    await clear_nickname_effects_for_guild(guild)

    top = await get_top_user(guild.id)

    if top:
        winner_id = top["user_id"]

        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO all_time_wins (guild_id, user_id, wins)
                VALUES ($1, $2, 1)
                ON CONFLICT (guild_id, user_id)
                DO UPDATE SET wins = all_time_wins.wins + 1
            """, guild.id, winner_id)

            await conn.execute("""
                UPDATE guild_settings
                SET current_champion_id = $1
                WHERE guild_id = $2
            """, winner_id, guild.id)

        # Award sticky notes for winning the crown
        await add_stickies(guild.id, winner_id, STICKY_REWARD_ON_CROWN)

        winner_member = guild.get_member(winner_id)

        if winner_member:
            await apply_champion_role(guild, winner_member)

            display_name = clean_display_name(winner_member.display_name)

            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT role_id FROM crown_settings WHERE guild_id = $1",
                    guild.id
                )

            if row and row["role_id"]:
                role = guild.get_role(row["role_id"])
                if role:
                    try:
                        await role.edit(name=f"👑 {display_name}")
                    except Exception as e:
                        log.warning("Failed to rename champion role: %s", e)

            if settings["champion_vc_id"]:
                vc = guild.get_channel(settings["champion_vc_id"])
                if isinstance(vc, discord.VoiceChannel):
                    try:
                        await vc.edit(name=f"👑: {display_name}")
                    except Exception as e:
                        log.warning("Failed to rename champion VC: %s", e)

            try:
                await bot.change_presence(
                    activity=discord.Activity(
                        type=discord.ActivityType.playing,
                        name=f"👑 {display_name}"
                    )
                )
            except Exception as e:
                log.warning("Failed to update presence: %s", e)

        if settings["announce_channel_id"]:
            channel = guild.get_channel(settings["announce_channel_id"])
            if channel:
                # Next reset as Discord timestamp (short time for each viewer)
                tz = get_tz(settings)
                local_now = datetime.now(tz)
                next_reset = local_now.replace(
                    hour=settings["reset_hour"],
                    minute=settings["reset_minute"],
                    second=0,
                    microsecond=0,
                )
                if next_reset <= local_now:
                    next_reset += timedelta(days=1)
                next_unix = int(next_reset.timestamp())

                embed = discord.Embed(color=discord.Color.from_str("#F1B24F"))
                embed.description = (
                    f"# {EMOJI_CROWN_TITLE}\n"
                    f"## All hail <@{winner_id}>!\n"
                    f"Today’s champion with **{top['count']}** messages\n"
                    f"-# Next reset: <t:{next_unix}:t>"
                )
                if winner_member:
                    embed.set_thumbnail(url=winner_member.display_avatar.url)
                try:
                    await channel.send(embed=embed)
                except Exception as e:
                    log.warning("Failed to send champion announcement: %s", e)

    await reset_daily_counts(guild.id)
    await reset_daily_power_usage(guild.id)
    await clear_cringe_targets_today(guild.id)

    # Clear remaining non-nick effects (nicks already restored before crowning)
    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE active_effects
            SET cursed_user = NULL,
                curse_until = NULL,
                mimed_user = NULL,
                mime_until = NULL,
                jester_user = NULL,
                jester_until = NULL,
                targeted_user = NULL,
                target_until = NULL
            WHERE guild_id = $1
        """, guild.id)


@tasks.loop(minutes=1)
async def daily_reset_loop():
    await ensure_db()

    for guild in bot.guilds:
        try:
            settings = await get_guild_settings(guild.id)
            tz = get_tz(settings)

            now = datetime.now(tz)
            reset_hour = settings["reset_hour"]
            reset_minute = settings["reset_minute"]
            today = now.date()

            already_reset_today = settings["last_reset_date"] == today
            past_reset_time = (now.hour, now.minute) >= (reset_hour, reset_minute)

            if past_reset_time and not already_reset_today:
                await perform_reset_for_guild(guild, settings, now)
        except Exception as e:
            # Never let one guild's failure take down the loop for every other guild.
            log.error("[daily_reset_loop] error processing guild %s: %s", guild.id, e)
            continue


@daily_reset_loop.error
async def daily_reset_loop_error(error):
    log.error("[daily_reset_loop] loop crashed, restarting: %s", error)
    if not daily_reset_loop.is_running():
        daily_reset_loop.start()


# -----------------------------------------
# LEADERBOARD
# -----------------------------------------

def _format_lb_lines(rows, guild, value_key: str) -> list[str]:
    """Top 3 medal lines + ranks 4–10 as small text."""
    lines: list[str] = []
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    for i, row in enumerate(rows, start=1):
        user = guild.get_member(row["user_id"]) if guild else None
        name = user.display_name if user else f"User {row['user_id']}"
        value = row[value_key]
        if i in medals:
            lines.append(f"`{medals[i]}`** {name} - {value}**")
        else:
            lines.append(f"-# ▪️ {name} - {value}")
    return lines


@tree.command(name="leaderboard", description="View the daily and all-time leaderboards.")
async def leaderboard(interaction: discord.Interaction):
    guild_id = interaction.guild_id
    guild = interaction.guild

    await ensure_db()
    async with pool.acquire() as conn:
        daily_rows = await conn.fetch("""
            SELECT mc.user_id, mc.count
            FROM message_counts mc
            WHERE mc.guild_id = $1
              AND NOT EXISTS (
                  SELECT 1 FROM ghosted_users g
                  WHERE g.guild_id = mc.guild_id AND g.user_id = mc.user_id
              )
            ORDER BY mc.count DESC
            LIMIT 10
        """, guild_id)

        all_rows = await conn.fetch("""
            SELECT user_id, wins
            FROM all_time_wins
            WHERE guild_id = $1
            ORDER BY wins DESC
            LIMIT 10
        """, guild_id)

    daily_lines = _format_lb_lines(daily_rows, guild, "count")
    if not daily_lines:
        daily_lines = ["-# ▪️ No messages today."]

    all_lines = _format_lb_lines(all_rows, guild, "wins")
    if not all_lines:
        all_lines = ["-# ▪️ No champions yet."]

    embed = discord.Embed(color=discord.Color.from_str("#FFA51F"))
    embed.description = (
        f"# {EMOJI_LB_TITLE}\n"
        "-# — Today’s Top Chatters —\n"
        + "\n".join(daily_lines)
        + "\n\n-# — Overall Top Chatters —\n"
        + "\n".join(all_lines)
    )

    await interaction.response.send_message(embed=embed)


# -----------------------------------------
# /stats — VIEW USER STATS
# -----------------------------------------

@tree.command(name="stats", description="View your stats or another member's stats.")
async def stats(interaction: discord.Interaction, member: discord.Member | None = None):

    guild = interaction.guild
    user = member or interaction.user
    guild_id = guild.id
    user_id = user.id

    await ensure_db()

    # Daily messages
    async with pool.acquire() as conn:
        daily = await conn.fetchrow("""
            SELECT count FROM message_counts
            WHERE guild_id = $1 AND user_id = $2
        """, guild_id, user_id)
    daily_count = daily["count"] if daily else 0

    # Sticky balance
    sticky_count = await get_sticky_balance(guild_id, user_id)
    sticky_display = format_sticky_count(sticky_count)

    # All-time wins
    async with pool.acquire() as conn:
        wins = await conn.fetchrow("""
            SELECT wins FROM all_time_wins
            WHERE guild_id = $1 AND user_id = $2
        """, guild_id, user_id)
    win_count = wins["wins"] if wins else 0

    # Casted stats
    async with pool.acquire() as conn:
        uses = await conn.fetchrow("""
            SELECT curse_used, mime_used, jester_used, cringe_used, target_used
            FROM crown_uses
            WHERE guild_id = $1 AND user_id = $2
        """, guild_id, user_id)

    curse_casted = uses["curse_used"] if uses else 0
    mime_casted = uses["mime_used"] if uses else 0
    jester_casted = uses["jester_used"] if uses else 0
    cringe_casted = (uses["cringe_used"] if uses and uses["cringe_used"] is not None else 0)
    target_casted = (uses["target_used"] if uses and uses["target_used"] is not None else 0)

    # Received stats
    async with pool.acquire() as conn:
        victim = await conn.fetchrow("""
            SELECT cursed, mimed, jestered, cringed, targeted
            FROM victim_stats
            WHERE guild_id = $1 AND user_id = $2
        """, guild_id, user_id)

    cursed_on = victim["cursed"] if victim else 0
    mimed_on = victim["mimed"] if victim else 0
    jestered_on = victim["jestered"] if victim else 0
    cringed_on = (victim["cringed"] if victim and victim["cringed"] is not None else 0)
    targeted_on = (victim["targeted"] if victim and victim["targeted"] is not None else 0)

    total_casted = curse_casted + mime_casted + jester_casted + cringe_casted + target_casted

    user_color = user.color if getattr(user, "color", None) and user.color.value != 0 else discord.Color.teal()

    embed = discord.Embed(color=user_color)
    embed.set_thumbnail(url=user.display_avatar.url)

    embed.description = (
        f"# {EMOJI_CROWN_TITLE}\n"
        f"-# {user.mention}'s Stats\n"
        f"\n"
        f"`📝` Stickies:  **{sticky_display}**\n"
        f"`💬` Today’s Messages: **{daily_count}**\n"
        f"`👑` Crowned: **{win_count}**\n"
        f"`🪄` Powers Used: **{total_casted}**\n"
        f"# {EMOJI_POWERS_TITLE}\n"
        f"`🙊` Mime: **{mime_casted}** | **{mimed_on}**\n"
        f"`🤡` Jester:  **{jester_casted}** | **{jestered_on}**\n"
        f"`🔮` Cursed:  **{curse_casted}** | **{cursed_on}**\n"
        f"`✨` Cringe:  **{cringe_casted}** | **{cringed_on}**\n"
        f"`💩` Target:  **{target_casted}** | **{targeted_on}**\n"
        f"-# ⇥ Stats are **Sent** | **Received**"
    )

    await interaction.response.send_message(embed=embed)


# -----------------------------------------
# /cringe — RETRO / THROWBACK NICKNAMES (3 / day)
# -----------------------------------------

CRINGE_MAX_USES = 3

CRINGE_NAMES = [
    # Christmas / winter cringe
    "🎄FestiveMistake🎄",
    "XxEggnogAddictxX",
    "✨NaughtyListLegend✨",
    "❄️SnowAngelReject❄️",
    "🎁GiftWrapDisaster🎁",
    "XxTinselTraumaXx",
    "🦌RudolphReject🦌",
    "✨FruitcakeForever✨",
    "🎄UglySweaterKing🎄",
    "XxMistletoeMenacexX",
    "❄️IceOnMyRizz❄️",
    "🎅SantaClauseless🎅",
    "✨JingleBellJerk✨",
    "🍪CookieCrumble🍪",
    "XxStockingStufferXx",
    "🎄TreeHuggerReject🎄",
    "❄️BlizzardOfCringe❄️",
    "✨CandyCaneCrisis✨",
    "🦌SleighWhat🦌",
    "XxCoalCollectorxX",
    "🎁PresentTension🎁",
    "🎄HoHoHoldUp🎄",
    "❄️FrostbitePersonality❄️",
    "✨YuleLogLoser✨",
    "🎅NaughtyByNature🎅",
    "XxCarolOfTheBellsXx",
    "🍪MilkAndCookies🍪",
    "🎄DeckTheHalls🎄",
    "❄️FrozenAssets❄️",
    "✨WinterWonderFail✨",
    "🦌AntlerProblems🦌",
    "XxSleighRideSoloXx",
    "🎁BowOnMyEgo🎁",
    "🎄TinselTownReject🎄",
    "❄️SnowedInLoser❄️",
    "✨PeppermintProblem✨",
    "🎅ClausForConcern🎅",
    "XxHallmarkRejectxX",
    "🍪GingerbreadGone🍪",
    "🎄FaLaLaLoser🎄",
    "❄️ChillButCringe❄️",
    "✨HolidaySpiritless✨",
    "🦌ReindeerGames🦌",
    "XxNorthPoleNoobXx",
    "🎁UnwrappedDrama🎁",
    "🎄WreathOfShame🎄",
    "❄️IceQueenReject❄️",
    "✨SleighAllDay✨",
    "🎅KrisKringleFail🎅",
    "XxEggnogNightmareXx",
    "🍪OvenMittMenace🍪",
    "🎄ChimneyStuffer🎄",
    "❄️SnowGlobeNobody❄️",
    "✨FestiveFraud✨",
    "🦌DasherDashed🦌",
    "XxMistleToedXx",
    "🎁RegiftKing🎁",
    "🎄PineconePersonality🎄",
    "❄️BlizzardBuddy❄️",
    "✨CocoaNoRizz✨",
    "🎅SantaBabyNo🎅",
    "XxStockingStankXx",
    "🍪CookieCutup🍪",
    "🎄JingleAllTheYap🎄",
    "❄️FrozenSmile❄️",
    "✨WinterIsCringe✨",
    "🦌VixenVictim🦌",
    "XxElfOnTheShelfXx",
    "🎁BowTiedLoser🎁",
    "🎄MerryMess🎄",
    "❄️Snowflakey❄️",
    "✨TisTheSeason✨",
    "🎅HoHoHorrible🎅",
]


def _clamp_nick(name: str) -> str:
    """Discord nicknames max out at 32 characters."""
    if len(name) <= 32:
        return name
    return name[:32]


async def get_cringe_uses_today(guild_id: int, user_id: int) -> int:
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT cringe_uses_today FROM daily_power_usage
            WHERE guild_id = $1 AND user_id = $2
        """, guild_id, user_id)
    return int(row["cringe_uses_today"]) if row and row["cringe_uses_today"] is not None else 0


async def mark_cringe_used(guild_id: int, user_id: int) -> int:
    """Increment cringe uses; returns new count."""
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            INSERT INTO daily_power_usage (guild_id, user_id, cringe_uses_today)
            VALUES ($1, $2, 1)
            ON CONFLICT (guild_id, user_id)
            DO UPDATE SET cringe_uses_today = COALESCE(daily_power_usage.cringe_uses_today, 0) + 1
            RETURNING cringe_uses_today
        """, guild_id, user_id)
    return int(row["cringe_uses_today"])


async def set_cringe_effect(
    guild_id: int,
    user_id: int,
    original_nick: str | None,
    cringe_nick: str,
    until_utc: datetime,
):
    await ensure_db()
    naive_until = to_naive_utc(until_utc)
    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO cringe_effects (guild_id, user_id, original_nick, cringe_nick, until_ts)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (guild_id, user_id)
            DO UPDATE SET
                cringe_nick = EXCLUDED.cringe_nick,
                until_ts = EXCLUDED.until_ts
                -- original_nick is intentionally NOT overwritten
        """, guild_id, user_id, original_nick, cringe_nick, naive_until)


async def get_cringe_effect(guild_id: int, user_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        return await conn.fetchrow("""
            SELECT original_nick, cringe_nick, until_ts
            FROM cringe_effects
            WHERE guild_id = $1 AND user_id = $2
        """, guild_id, user_id)


async def clear_cringe_effect(guild_id: int, user_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute("""
            DELETE FROM cringe_effects
            WHERE guild_id = $1 AND user_id = $2
        """, guild_id, user_id)


def snapshot_original_nick(member: discord.Member) -> str | None:
    """
    Nickname to restore after crown powers end.
    Strips jester 🤡 so we never save a mid-power name as the original.
    None means the member had no server nickname (use username).
    """
    if member.nick is None:
        return None
    cleaned = clean_display_name(member.nick).strip()
    return cleaned if cleaned else None


async def restore_cringe_nick(member: discord.Member, original_nick: str | None):
    """Restore pre-cringe nickname (None clears nick → username shows)."""
    try:
        if original_nick is not None:
            original_nick = clean_display_name(original_nick).strip() or None
        if member.nick == original_nick:
            return
        await member.edit(nick=original_nick)
    except Exception as e:
        log.warning("Failed to restore nick for %s: %s", member.id, e)


async def was_cringed_today(guild_id: int, target_id: int) -> bool:
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT 1 FROM cringe_targets_today
            WHERE guild_id = $1 AND target_id = $2
        """, guild_id, target_id)
    return row is not None


async def mark_cringe_target_today(guild_id: int, target_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO cringe_targets_today (guild_id, target_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id, target_id) DO NOTHING
        """, guild_id, target_id)


async def clear_cringe_targets_today(guild_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM cringe_targets_today WHERE guild_id = $1", guild_id
        )


async def member_has_active_crown_effect(guild_id: int, member_id: int) -> str | None:
    """
    Returns the name of an active crown effect on this member, or None.
    Used so powers cannot stack on the same person.
    """
    await ensure_db()
    now_naive = utcnow().replace(tzinfo=None)

    cringe = await get_cringe_effect(guild_id, member_id)
    if cringe and cringe["until_ts"] and cringe["until_ts"] >= now_naive:
        return "cringe"

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM active_effects WHERE guild_id = $1", guild_id
        )
    if not row:
        return None
    if row["cursed_user"] == member_id and row["curse_until"] and row["curse_until"] >= now_naive:
        return "curse"
    if row["mimed_user"] == member_id and row["mime_until"] and row["mime_until"] >= now_naive:
        return "mime"
    if row["jester_user"] == member_id and row["jester_until"] and row["jester_until"] >= now_naive:
        return "jester"
    return None


# -----------------------------------------
# DAILY POWER USAGE HELPERS
# -----------------------------------------

async def check_power_used(guild_id: int, user_id: int, power: str) -> bool:
    column = {
        "curse": "curse_used_today",
        "mime": "mime_used_today",
        "jester": "jester_used_today",
        "target": "target_used_today",
    }.get(power)

    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(f"""
            SELECT {column} FROM daily_power_usage
            WHERE guild_id = $1 AND user_id = $2
        """, guild_id, user_id)

    return row and row[column]


async def mark_power_used(guild_id: int, user_id: int, power: str):
    column = {
        "curse": "curse_used_today",
        "mime": "mime_used_today",
        "jester": "jester_used_today",
        "target": "target_used_today",
    }.get(power)

    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute(f"""
            INSERT INTO daily_power_usage (guild_id, user_id, {column})
            VALUES ($1, $2, TRUE)
            ON CONFLICT (guild_id, user_id)
            DO UPDATE SET {column} = TRUE
        """, guild_id, user_id)


# -----------------------------------------
# CROWN POWER PERMISSION CHECK
# -----------------------------------------

async def ensure_champion_role_holder(interaction: discord.Interaction) -> bool:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("❌ This command can only be used in a server.")
        return False

    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT role_id FROM crown_settings WHERE guild_id = $1",
            guild.id
        )

    if not row or not row["role_id"]:
        await interaction.response.send_message(
            "❌ No champion role is set. Use `/settings` to set one first."
        )
        return False

    champion_role = guild.get_role(row["role_id"])
    if not champion_role:
        await interaction.response.send_message(
            "❌ The champion role no longer exists. Set it again with `/settings`."
        )
        return False

    if champion_role not in interaction.user.roles:
        await interaction.response.send_message(
            "❌ Only the current champion can use crown powers."
        )
        return False

    return True


# -----------------------------------------
# /curse — ONCE PER RESET
# -----------------------------------------

@tree.command(name="curse", description="Curse a user until the daily reset (20% chance of quack replies).")
async def curse(interaction: discord.Interaction, member: discord.Member):

    if not await ensure_champion_role_holder(interaction):
        return

    guild_id = interaction.guild_id
    user_id = interaction.user.id

    if await check_power_used(guild_id, user_id, "curse"):
        await interaction.response.send_message("❌ You have already used **Curse** today.")
        return


    await mark_power_used(guild_id, user_id, "curse")
    await increment_crown_use(guild_id, user_id, "curse")
    await increment_victim_stat(guild_id, member.id, "curse")

    settings = await get_guild_settings(guild_id)
    tz = get_tz(settings)
    now = datetime.now(tz)
    reset_time = now.replace(
        hour=settings["reset_hour"],
        minute=settings["reset_minute"],
        second=0,
        microsecond=0
    )
    if reset_time <= now:
        reset_time += timedelta(days=1)

    until_utc = reset_time.astimezone(timezone.utc)
    await set_active_effect(guild_id, "curse", member.id, until_utc)

    embed = discord.Embed(color=discord.Color.purple())
    embed.description = (
        f"# {EMOJI_CURSE_TITLE}\n"
        "-# Duration: Until daily reset\n"
        "-# Effect: 20% chance the bot **replies** with quack\n\n"
        f"**{member.mention}** has been **cursed**."
    )

    await interaction.response.send_message(embed=embed)


# -----------------------------------------
# /target — ONCE PER RESET
# -----------------------------------------

@tree.command(
    name="target",
    description="Mark a user as the ducks' 💩 target until daily reset.",
)
async def target(interaction: discord.Interaction, member: discord.Member):
    if not await ensure_champion_role_holder(interaction):
        return

    guild_id = interaction.guild_id
    user_id = interaction.user.id

    if await check_power_used(guild_id, user_id, "target"):
        await interaction.response.send_message("❌ You have already used **Target** today.")
        return

    await mark_power_used(guild_id, user_id, "target")
    await increment_crown_use(guild_id, user_id, "target")
    await increment_victim_stat(guild_id, member.id, "target")

    settings = await get_guild_settings(guild_id)
    tz = get_tz(settings)
    now = datetime.now(tz)
    reset_time = now.replace(
        hour=settings["reset_hour"],
        minute=settings["reset_minute"],
        second=0,
        microsecond=0,
    )
    if reset_time <= now:
        reset_time += timedelta(days=1)

    until_utc = reset_time.astimezone(timezone.utc)
    await set_active_effect(guild_id, "target", member.id, until_utc)

    embed = discord.Embed(color=discord.Color.from_str("#8B4513"))  # brown
    embed.description = (
        f"# {EMOJI_TARGET_TITLE}\n"
        "-# Duration: Until daily reset\n"
        "-# Effect: 20% chance their messages get 💩\n\n"
        f"The ducks were given **laxatives**.\n"
        f"They are now hunting {member.mention}."
    )
    await interaction.response.send_message(embed=embed)


# -----------------------------------------
# /mime — ONCE PER RESET
# -----------------------------------------

@tree.command(name="mime", description="Silence a user for 30 minutes (emoji-only messages allowed).")
async def mime(interaction: discord.Interaction, member: discord.Member):

    if not await ensure_champion_role_holder(interaction):
        return

    guild_id = interaction.guild_id
    user_id = interaction.user.id

    if await check_power_used(guild_id, user_id, "mime"):
        await interaction.response.send_message("❌ You have already used **Mime** today.")
        return


    await mark_power_used(guild_id, user_id, "mime")
    await increment_crown_use(guild_id, user_id, "mime")
    await increment_victim_stat(guild_id, member.id, "mime")

    until = utcnow() + timedelta(minutes=30)
    await set_active_effect(guild_id, "mime", member.id, until)

    embed = discord.Embed(color=discord.Color.from_str("#000000"))  # black
    embed.description = (
        f"# {EMOJI_MIME_TITLE}\n"
        "-# Duration: 30 minutes\n"
        "-# Effect: Typed text is deleted after ~1s "
        "(emoji, stickers, images, and GIFs allowed)\n\n"
        f"**{member.mention}** has been **mimed**."
    )

    await interaction.response.send_message(embed=embed)


# -----------------------------------------
# /jester — ONCE PER RESET
# -----------------------------------------

@tree.command(name="jester", description="Turn a user into a jester until 5 minutes before the daily reset.")
async def jester(interaction: discord.Interaction, member: discord.Member):

    if not await ensure_champion_role_holder(interaction):
        return

    guild_id = interaction.guild_id
    user_id = interaction.user.id

    if await check_power_used(guild_id, user_id, "jester"):
        await interaction.response.send_message("❌ You have already used **Jester** today.")
        return


    await mark_power_used(guild_id, user_id, "jester")
    await increment_crown_use(guild_id, user_id, "jester")
    await increment_victim_stat(guild_id, member.id, "jester")

    settings = await get_guild_settings(guild_id)
    tz = get_tz(settings)
    now = datetime.now(tz)
    reset_time = now.replace(
        hour=settings["reset_hour"],
        minute=settings["reset_minute"],
        second=0,
        microsecond=0
    )
    if reset_time <= now:
        reset_time += timedelta(days=1)

    jester_end_local = reset_time - timedelta(minutes=5)
    until_utc = jester_end_local.astimezone(timezone.utc)

    await set_active_effect(guild_id, "jester", member.id, until_utc)

    # If they're already cringed, append 🤡 to the forced Halloween nick
    # so both effects show without nick-flipping.
    cringe_row = await get_cringe_effect(guild_id, member.id)
    if cringe_row and cringe_row["until_ts"] and cringe_row["until_ts"] >= utcnow().replace(tzinfo=None):
        base = clean_display_name(cringe_row["cringe_nick"])
        with_jester = _clamp_nick(f"{base} 🤡")
        if with_jester != cringe_row["cringe_nick"]:
            until_aware = cringe_row["until_ts"]
            if until_aware.tzinfo is None:
                until_aware = until_aware.replace(tzinfo=timezone.utc)
            await set_cringe_effect(
                guild_id,
                member.id,
                cringe_row["original_nick"],
                with_jester,
                until_aware,
            )
            try:
                await member.edit(nick=with_jester)
            except Exception as e:
                log.warning("Failed to apply jester onto cringe nick: %s", e)

    embed = discord.Embed(color=discord.Color.from_str("#FF69B4"))  # hot pink
    embed.description = (
        f"# {EMOJI_JESTER_TITLE}\n"
        "-# Duration: Until 5 minutes before daily reset\n"
        "-# Effect: Adds 🤡 to their nickname while active\n\n"
        f"**{member.mention}** has been **jestered**."
    )

    await interaction.response.send_message(embed=embed)


# -----------------------------------------
# /cringe — 3 USES PER RESET
# -----------------------------------------

@tree.command(
    name="cringe",
    description="Force a painfully cringe retro nickname until near daily reset. (3 different people/day)",
)
async def cringe(interaction: discord.Interaction, member: discord.Member):
    if not await ensure_champion_role_holder(interaction):
        return

    guild = interaction.guild
    guild_id = guild.id
    user_id = interaction.user.id

    if member.bot:
        await interaction.response.send_message("❌ You can’t cringe a bot.", ephemeral=True)
        return

    if member.id == guild.owner_id:
        await interaction.response.send_message("❌ You can’t cringe the server owner.", ephemeral=True)
        return

    if member.id == user_id:
        await interaction.response.send_message("❌ You can’t cringe yourself.", ephemeral=True)
        return

    if member.top_role >= guild.me.top_role:
        await interaction.response.send_message(
            "❌ I can’t change that member’s nickname (my role is too low).",
            ephemeral=True,
        )
        return

    uses = await get_cringe_uses_today(guild_id, user_id)
    if uses >= CRINGE_MAX_USES:
        await interaction.response.send_message(
            f"❌ You’ve already used **Cringe** on **{CRINGE_MAX_USES} different people** today."
        )
        return

    # Never the same person twice in one day (also blocks while still active)
    if await was_cringed_today(guild_id, member.id):
        await interaction.response.send_message(
            f"❌ **{member.display_name}** was already cringed today — pick someone else.\n"
            "-# Cringe is **3 different people** per day."
        )
        return


    settings = await get_guild_settings(guild_id)
    tz = get_tz(settings)
    now = datetime.now(tz)
    reset_time = now.replace(
        hour=settings["reset_hour"],
        minute=settings["reset_minute"],
        second=0,
        microsecond=0,
    )
    if reset_time <= now:
        reset_time += timedelta(days=1)

    # Same window as jester — lifts 5 minutes before reset
    end_local = reset_time - timedelta(minutes=5)
    until_utc = end_local.astimezone(timezone.utc)

    # Save true pre-power identity (never store a jester/cringe mid-name)
    original_nick = snapshot_original_nick(member)
    old_display = clean_display_name(member.display_name)
    cringe_nick = _clamp_nick(random.choice(CRINGE_NAMES))

    # If they're already jestered, fold 🤡 into the forced nick so the
    # two powers don't fight over the name.
    await ensure_db()
    async with pool.acquire() as conn:
        active = await conn.fetchrow(
            "SELECT jester_user, jester_until FROM active_effects WHERE guild_id = $1",
            guild_id,
        )
    if active and active["jester_user"] == member.id:
        j_until = active["jester_until"]
        if j_until and j_until >= utcnow().replace(tzinfo=None):
            if "🤡" not in cringe_nick:
                cringe_nick = _clamp_nick(f"{cringe_nick} 🤡")

    try:
        await member.edit(nick=cringe_nick)
    except discord.Forbidden:
        await interaction.response.send_message(
            "❌ Missing permission to change that nickname.",
            ephemeral=True,
        )
        return
    except Exception as e:
        log.warning("Cringe nick failed for %s: %s", member.id, e)
        await interaction.response.send_message(
            "❌ Couldn’t change their nickname.",
            ephemeral=True,
        )
        return

    await mark_cringe_used(guild_id, user_id)
    await mark_cringe_target_today(guild_id, member.id)
    await increment_crown_use(guild_id, user_id, "cringe")
    await increment_victim_stat(guild_id, member.id, "cringe")
    await set_cringe_effect(guild_id, member.id, original_nick, cringe_nick, until_utc)

    uses_left = CRINGE_MAX_USES - (uses + 1)
    embed = discord.Embed(color=discord.Color.from_str("#FF0000"))  # red
    embed.description = (
        f"# {EMOJI_CRINGE_TITLE}\n"
        "-# Duration: Until 5 minutes before daily reset\n"
        "-# Effect: Forced retro nickname (re-applies if they change it)\n\n"
        f"**{old_display}** is now {member.mention}\n"
        f"-# Cringe uses left today: **{uses_left}**"
    )
    await interaction.response.send_message(embed=embed)


# -----------------------------------------
# /reseteffects — ADMIN
# -----------------------------------------

def admin_only():
    async def predicate(interaction: discord.Interaction):
        return interaction.user.guild_permissions.administrator
    return app_commands.check(predicate)


@tree.command(
    name="ghost",
    description="Toggle ghost mode (admin only).",
)
@app_commands.default_permissions(administrator=True)
@admin_only()
async def ghost(interaction: discord.Interaction):
    """
    Admin-only. When enabled for you:
    - Your messages are not counted toward the daily leaderboard
    - You cannot win the crown
    Everything else (powers if champion already, stickies you already own, etc.) still works.
    Responses are ephemeral so others don't see the toggle.
    """
    if interaction.guild is None:
        await interaction.response.send_message(
            "❌ Server only.", ephemeral=True
        )
        return

    guild_id = interaction.guild.id
    user_id = interaction.user.id
    currently = await is_ghosted(guild_id, user_id)
    await set_ghosted(guild_id, user_id, not currently)

    if not currently:
        await interaction.response.send_message(
            "👻 **Ghost on** — your messages no longer count toward the crown, "
            "and you can’t be crowned.\n"
            "-# Only you can see this.",
            ephemeral=True,
        )
    else:
        await interaction.response.send_message(
            "👁 **Ghost off** — your messages count for the crown again.\n"
            "-# Only you can see this.",
            ephemeral=True,
        )


@tree.command(name="reseteffects", description="Reset all crown effects or a specific user's effects.")
@admin_only()
async def reseteffects(interaction: discord.Interaction, member: discord.Member | None = None):

    guild = interaction.guild
    settings = await get_guild_settings(guild.id)

    await ensure_db()
    async with pool.acquire() as conn:
        effect = await conn.fetchrow("""
            SELECT * FROM active_effects WHERE guild_id = $1
        """, guild.id)

    # RESET ALL EFFECTS
    if member is None:
        mimed_users = []
        jester_users = []

        if effect:
            if effect["mimed_user"]:
                mimed_users.append(effect["mimed_user"])
            if effect["jester_user"]:
                jester_users.append(effect["jester_user"])

        for uid in mimed_users:
            user = guild.get_member(uid)
            if user:
                try:
                    await user.send("🙊 You have done well mime. You may now speak!")
                except Exception:
                    pass

        # Restore nicks in the correct order (cringe originals first, then jester-only)
        await clear_nickname_effects_for_guild(guild)

        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute("""
                UPDATE active_effects
                SET cursed_user = NULL,
                    curse_until = NULL,
                    mimed_user = NULL,
                    mime_until = NULL,
                    jester_user = NULL,
                    jester_until = NULL,
                    targeted_user = NULL,
                    target_until = NULL
                WHERE guild_id = $1
            """, guild.id)

        await reset_daily_power_usage(guild.id)
        await clear_cringe_targets_today(guild.id)

        if settings["announce_channel_id"]:
            channel = guild.get_channel(settings["announce_channel_id"])
            if channel:
                try:
                    await channel.send("🔧 All crown effects have been reset by an admin.")
                except Exception as e:
                    log.warning("Failed to send effects-reset announcement: %s", e)

        await interaction.response.send_message("✅ All effects have been reset.")
        return

    # RESET ONE USER'S EFFECTS
    target = member
    cringe_row = await get_cringe_effect(guild.id, target.id)
    targeted_id = effect["targeted_user"] if effect and "targeted_user" in effect.keys() else None
    if (
        not effect
        or (
            effect["cursed_user"] != target.id
            and effect["mimed_user"] != target.id
            and effect["jester_user"] != target.id
            and targeted_id != target.id
        )
    ) and not cringe_row:
        await interaction.response.send_message("❌ That member has no active effects.")
        return

    if effect:
        if effect["mimed_user"] == target.id:
            try:
                await target.send("🙊 You have done well mime. You may now speak!")
            except Exception:
                pass

        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute("""
                UPDATE active_effects
                SET cursed_user = CASE WHEN cursed_user = $2 THEN NULL ELSE cursed_user END,
                    curse_until = CASE WHEN cursed_user = $2 THEN NULL ELSE curse_until END,
                    mimed_user = CASE WHEN mimed_user = $2 THEN NULL ELSE mimed_user END,
                    mime_until = CASE WHEN mimed_user = $2 THEN NULL ELSE mime_until END,
                    jester_user = CASE WHEN jester_user = $2 THEN NULL ELSE jester_user END,
                    jester_until = CASE WHEN jester_user = $2 THEN NULL ELSE jester_until END,
                    targeted_user = CASE WHEN targeted_user = $2 THEN NULL ELSE targeted_user END,
                    target_until = CASE WHEN targeted_user = $2 THEN NULL ELSE target_until END
                WHERE guild_id = $1
            """, guild.id, target.id)

    # Cringe restore first (true original), then strip jester if still present
    if cringe_row:
        await clear_cringe_effect(guild.id, target.id)
        await restore_cringe_nick(target, cringe_row["original_nick"])
    elif effect and effect["jester_user"] == target.id:
        try:
            new_name = clean_display_name(target.display_name)
            nick_to_set = new_name if new_name else None
            if target.nick != nick_to_set:
                await target.edit(nick=nick_to_set)
        except Exception as e:
            log.warning("Failed to clean jester nick for single reset: %s", e)

    if settings["announce_channel_id"]:
        channel = guild.get_channel(settings["announce_channel_id"])
        if channel:
            try:
                await channel.send(f"🔧 Crown effects have been reset for {target.mention} by an admin.")
            except Exception as e:
                log.warning("Failed to send single-user effects-reset announcement: %s", e)

    await interaction.response.send_message(f"✅ All effects cleared for {target.mention}.")


# -----------------------------------------
# ADMIN COMMANDS
# -----------------------------------------

@tree.command(name="forcereset", description="Force the daily reset now.")
@admin_only()
async def forcereset(interaction: discord.Interaction):

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("❌ This command can only be used in a server.")
        return

    settings = await get_guild_settings(guild.id)
    tz = get_tz(settings)
    now = datetime.now(tz)

    await perform_reset_for_guild(guild, settings, now)

    embed = discord.Embed(color=discord.Color.red())
    embed.description = (
        "# 🔁 Manual Reset Triggered\n"
        "-# The daily reset has been forced for this server."
    )

    await interaction.response.send_message(embed=embed)


@tree.command(name="setchampion", description="Manually set the current champion and award them a win.")
@admin_only()
async def setchampion(interaction: discord.Interaction, member: discord.Member):

    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("❌ This command can only be used in a server.")
        return

    settings = await get_guild_settings(guild.id)
    tz = get_tz(settings)
    now = datetime.now(tz)

    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO all_time_wins (guild_id, user_id, wins)
            VALUES ($1, $2, 1)
            ON CONFLICT (guild_id, user_id)
            DO UPDATE SET wins = all_time_wins.wins + 1
        """, guild.id, member.id)

        await conn.execute("""
            UPDATE guild_settings
            SET current_champion_id = $1,
                last_reset_date = $2
            WHERE guild_id = $3
        """, member.id, now.date(), guild.id)

    # Award sticky notes for being set as champion
    await add_stickies(guild.id, member.id, STICKY_REWARD_ON_CROWN)

    await apply_champion_role(guild, member)

    display_name = clean_display_name(member.display_name)

    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT role_id FROM crown_settings WHERE guild_id = $1",
            guild.id
        )

    if row and row["role_id"]:
        role = guild.get_role(row["role_id"])
        if role:
            try:
                await role.edit(name=f"👑 {display_name}")
            except Exception as e:
                log.warning("Failed to rename champion role in setchampion: %s", e)

    if settings["champion_vc_id"]:
        vc = guild.get_channel(settings["champion_vc_id"])
        if isinstance(vc, discord.VoiceChannel):
            try:
                await vc.edit(name=f"👑: {display_name}")
            except Exception as e:
                log.warning("Failed to rename champion VC in setchampion: %s", e)

    try:
        await bot.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.playing,
                name=f"👑 {display_name}"
            )
        )
    except Exception as e:
        log.warning("Failed to update presence in setchampion: %s", e)

    embed = discord.Embed(color=discord.Color.gold())
    embed.description = (
        "# 👑 Champion Updated\n"
        f"-# New Champion: {member.mention}"
    )

    await interaction.response.send_message(embed=embed)


async def get_champion_role_id(guild_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT role_id FROM crown_settings WHERE guild_id = $1", guild_id
        )
    return row["role_id"] if row else None


async def build_settings_embed(guild_id: int) -> discord.Embed:
    settings = await get_guild_settings(guild_id)
    role_id = await get_champion_role_id(guild_id)

    role = f"<@&{role_id}>" if role_id else "Not set"
    announce = f"<#{settings['announce_channel_id']}>" if settings["announce_channel_id"] else "Not set"
    vc = f"<#{settings['champion_vc_id']}>" if settings["champion_vc_id"] else "Not set"
    webhook = settings.get("sticky_webhook_url")
    if webhook:
        sticky = "Webhook set ✅"
    else:
        sticky = "Not set"
    champion = f"<@{settings['current_champion_id']}>" if settings["current_champion_id"] else "None"

    embed = discord.Embed(color=discord.Color.blue())
    embed.description = (
        "# ⚙️ Server Settings\n"
        f"-# Champion Role: {role}\n"
        f"-# Announce Channel: {announce}\n"
        f"-# Champion VC: {vc}\n"
        f"-# Sticky Webhook: {sticky}\n"
        f"-# Timezone: **{settings['timezone_str']}**\n"
        f"-# Reset Time: **{settings['reset_hour']:02d}:{settings['reset_minute']:02d}**\n"
        f"-# Current Champion: {champion}\n\n"
        f"## 🛡️ Kicker System\n"
        f"-# 24h New-Account Barrier: **Always Enabled**"
    )
    embed.set_footer(text="Pick an option below to update a setting.")
    return embed


class TimezoneModal(discord.ui.Modal, title="Edit Timezone"):
    timezone_input = discord.ui.TextInput(
        label="Timezone", placeholder="EST, UTC, America/New_York", max_length=50
    )

    def __init__(self, guild_id: int, parent_view: "SettingsView"):
        super().__init__()
        self.guild_id = guild_id
        self.parent_view = parent_view

    async def on_submit(self, interaction: discord.Interaction):
        tz_str = str(self.timezone_input).strip()
        try:
            pytz.timezone(tz_str)
        except Exception:
            return await interaction.response.send_message(
                "❌ Invalid timezone. Example: `EST`, `UTC`, `America/New_York`", ephemeral=True
            )

        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_settings SET timezone_str = $1 WHERE guild_id = $2",
                tz_str, self.guild_id
            )

        embed = await build_settings_embed(self.guild_id)
        await interaction.response.edit_message(embed=embed, view=self.parent_view)


class ResetTimeModal(discord.ui.Modal, title="Edit Daily Reset Time"):
    hour_input = discord.ui.TextInput(label="Hour (0-23)", max_length=2)
    minute_input = discord.ui.TextInput(label="Minute (0-59)", max_length=2)

    def __init__(self, guild_id: int, parent_view: "SettingsView"):
        super().__init__()
        self.guild_id = guild_id
        self.parent_view = parent_view

    async def on_submit(self, interaction: discord.Interaction):
        try:
            hour = int(str(self.hour_input))
            minute = int(str(self.minute_input))
        except ValueError:
            return await interaction.response.send_message(
                "❌ Hour and minute must be numbers.", ephemeral=True
            )

        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return await interaction.response.send_message(
                "❌ Invalid time. Use 24-hour format.", ephemeral=True
            )

        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute("""
                UPDATE guild_settings
                SET reset_hour = $1, reset_minute = $2
                WHERE guild_id = $3
            """, hour, minute, self.guild_id)

        embed = await build_settings_embed(self.guild_id)
        await interaction.response.edit_message(embed=embed, view=self.parent_view)



class StickyWebhookModal(discord.ui.Modal, title="Sticky Notes Webhook"):
    webhook_input = discord.ui.TextInput(
        label="Webhook URL",
        placeholder="https://discord.com/api/webhooks/...",
        style=discord.TextStyle.paragraph,
        required=True,
        max_length=200,
    )

    def __init__(self, guild_id: int, parent_view: "SettingsView"):
        super().__init__()
        self.guild_id = guild_id
        self.parent_view = parent_view

    async def on_submit(self, interaction: discord.Interaction):
        url = str(self.webhook_input).strip()
        if not (
            url.startswith("https://discord.com/api/webhooks/")
            or url.startswith("https://discordapp.com/api/webhooks/")
        ):
            return await interaction.response.send_message(
                "❌ That doesn’t look like a Discord webhook URL.",
                ephemeral=True,
            )

        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_settings SET sticky_webhook_url = $1 WHERE guild_id = $2",
                url, self.guild_id,
            )

        embed = await build_settings_embed(self.guild_id)
        await interaction.response.edit_message(embed=embed, view=self.parent_view)


class SettingsView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id

        self.role_select = discord.ui.RoleSelect(
            placeholder="👑 Set Champion Role", min_values=1, max_values=1
        )
        self.role_select.callback = self.on_role_select
        self.add_item(self.role_select)

        self.announce_select = discord.ui.ChannelSelect(
            placeholder="📢 Set Announce Channel",
            channel_types=[discord.ChannelType.text],
            min_values=1, max_values=1,
        )
        self.announce_select.callback = self.on_announce_select
        self.add_item(self.announce_select)

        self.vc_select = discord.ui.ChannelSelect(
            placeholder="🎧 Set Champion VC",
            channel_types=[discord.ChannelType.voice],
            min_values=1, max_values=1,
        )
        self.vc_select.callback = self.on_vc_select
        self.add_item(self.vc_select)


    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                "❌ You do not have permission to change these settings.", ephemeral=True
            )
            return False
        return True

    async def _refresh(self, interaction: discord.Interaction):
        embed = await build_settings_embed(self.guild_id)
        await interaction.response.edit_message(embed=embed, view=self)

    async def on_role_select(self, interaction: discord.Interaction):
        role = self.role_select.values[0]
        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO crown_settings (guild_id, role_id)
                VALUES ($1, $2)
                ON CONFLICT (guild_id) DO UPDATE SET role_id = EXCLUDED.role_id
            """, self.guild_id, role.id)
        await self._refresh(interaction)

    async def on_announce_select(self, interaction: discord.Interaction):
        channel = self.announce_select.values[0]
        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_settings SET announce_channel_id = $1 WHERE guild_id = $2",
                channel.id, self.guild_id
            )
        await self._refresh(interaction)

    async def on_vc_select(self, interaction: discord.Interaction):
        channel = self.vc_select.values[0]
        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE guild_settings SET champion_vc_id = $1 WHERE guild_id = $2",
                channel.id, self.guild_id
            )
        await self._refresh(interaction)


    @discord.ui.button(label="Edit Timezone", style=discord.ButtonStyle.secondary, emoji="⏰", row=4)
    async def edit_timezone_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(TimezoneModal(self.guild_id, self))

    @discord.ui.button(label="Edit Reset Time", style=discord.ButtonStyle.secondary, emoji="⏳", row=4)
    async def edit_reset_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ResetTimeModal(self.guild_id, self))

    @discord.ui.button(label="Sticky Webhook", style=discord.ButtonStyle.secondary, emoji="📝", row=4)
    async def sticky_webhook_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(StickyWebhookModal(self.guild_id, self))


@tree.command(name="settings", description="View and edit the server's crown and kicker settings.")
@admin_only()
async def settings_cmd(interaction: discord.Interaction):
    embed = await build_settings_embed(interaction.guild_id)
    view = SettingsView(interaction.guild_id)
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


# ---------------------------------------------------------
# 24H ACCOUNT-AGE KICKER
# ---------------------------------------------------------

ACCOUNT_AGE_LIMIT_MINUTES = 24 * 60  # 24 hours

# Optional: override the rejoin invite via env var (recommended)
KICKER_REJOIN_INVITE = os.getenv("KICKER_REJOIN_INVITE", "https://discord.gg/BqYVrX8rPK")


# ---------------------------------------------------------
# MEMBER JOIN HANDLER
# ---------------------------------------------------------

@bot.event
async def on_member_join(member: discord.Member):
    if member.bot:
        return

    # -----------------------------------------------------
    # STRICT 24H AUTO-KICK (DM → Kick instantly)
    # -----------------------------------------------------
    account_age_minutes = (discord.utils.utcnow() - member.created_at).total_seconds() / 60

    if account_age_minutes < ACCOUNT_AGE_LIMIT_MINUTES:
        # DM first (failure does NOT block kick)
        try:
            await member.send(
                f"Hey! Your Discord account is too new to join **{member.guild.name}**.\n"
                f"Please wait until your account is at least **24 hours old**, then rejoin using this link:\n"
                f"{KICKER_REJOIN_INVITE}"
            )
        except Exception:
            pass

        # Kick instantly
        try:
            await member.kick(reason="Account under 24 hours old (auto-kick)")
        except Exception as e:
            log.warning("Failed to kick new account %s: %s", member.id, e)
        return


# -----------------------------------------
# ON MESSAGE — COUNT + EFFECTS
# -----------------------------------------

# Regex for Discord custom emojis (static + animated)
CUSTOM_EMOJI_RE = re.compile(r"<a?:\w+:\d+>")


def is_emoji_only(text: str) -> bool:
    """
    Return True if the message contains only Unicode emoji, custom Discord
    emojis, and whitespace. Everything else (letters, numbers, punctuation
    outside of emoji syntax) is considered text and should be deleted under mime.
    """
    if not text or not text.strip():
        return True

    # Remove custom emoji syntax first
    cleaned = CUSTOM_EMOJI_RE.sub("", text)

    for c in cleaned:
        if c.isspace():
            continue
        if c in emoji.EMOJI_DATA:
            continue
        # Anything left is considered real text
        return False
    return True


# Crown leaderboard quality barrier
CROWN_MIN_ALNUM = 8
_MENTION_RE = re.compile(r"<(@[!&]?|#)\d+>")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def counts_for_crown(message: discord.Message) -> bool:
    """
    Whether this message should increment the daily crown / leaderboard count.

    After stripping mentions, custom emoji, unicode emoji, and URLs, the
    remaining text must contain at least CROWN_MIN_ALNUM letters or digits.
    Stickers / attachments alone do not count. Failures are silent.
    """
    content = message.content or ""

    # Strip structural noise
    cleaned = _MENTION_RE.sub("", content)
    cleaned = CUSTOM_EMOJI_RE.sub("", cleaned)
    cleaned = _URL_RE.sub("", cleaned)

    # Drop unicode emoji + non-alphanumeric (keep letters/digits only)
    alnum_chars: list[str] = []
    for ch in cleaned:
        if ch.isspace():
            continue
        if ch in emoji.EMOJI_DATA:
            continue
        if ch.isalnum():
            alnum_chars.append(ch)

    return len(alnum_chars) >= CROWN_MIN_ALNUM


_GIF_LINK_RE = re.compile(
    r"(tenor\.com|giphy\.com|media\.tenor\.com|c\.tenor\.com|"
    r"media\.discordapp\.net|cdn\.discordapp\.com)",
    re.IGNORECASE,
)


def _mime_should_delete(message: discord.Message) -> bool:
    """
    Mime rules:
    - Always allow stickers, attachments, and GIF/Tenor/Giphy links
    - Allow emoji-only messages (unicode + custom)
    - Delete any message that still has real typed text (no short-text loophole)
    """
    if message.stickers:
        return False
    if message.attachments:
        return False

    content = message.content or ""
    if not content.strip():
        return False

    # GIF picker / Tenor / Giphy style messages
    if _GIF_LINK_RE.search(content):
        return False

    if is_emoji_only(content):
        return False

    # Any leftover non-emoji text after stripping custom emoji + URLs → delete
    text_only = CUSTOM_EMOJI_RE.sub("", content)
    text_only = re.sub(r"https?://\S+", "", text_only)
    text_only = "".join(ch for ch in text_only if not ch.isspace())
    # Drop unicode emoji so "hi 😂" still counts as text
    text_only = "".join(ch for ch in text_only if ch not in emoji.EMOJI_DATA)

    return bool(text_only)


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    guild = message.guild
    if guild is None:
        return

    await ensure_db()

    # Ghost mode + quality barrier: only solid chat counts toward the crown
    if not await is_ghosted(guild.id, message.author.id) and counts_for_crown(message):
        await increment_message_count(guild.id, message.author.id)

    async with pool.acquire() as conn:
        effect = await conn.fetchrow("""
            SELECT * FROM active_effects WHERE guild_id = $1
        """, guild.id)

    now_utc = utcnow().replace(tzinfo=None)  # naive for comparison with stored TIMESTAMP

    if effect:
        cursed_user = effect["cursed_user"]
        curse_until = effect["curse_until"]
        mimed_user = effect["mimed_user"]
        mime_until = effect["mime_until"]
        jester_user = effect["jester_user"]
        jester_until = effect["jester_until"]
        targeted_user = effect["targeted_user"] if "targeted_user" in effect.keys() else None
        target_until = effect["target_until"] if "target_until" in effect.keys() else None

        update_needed = False

        if curse_until and curse_until < now_utc:
            cursed_user = None
            curse_until = None
            update_needed = True

        if mime_until and mime_until < now_utc:
            if mimed_user:
                member = guild.get_member(mimed_user)
                if member:
                    try:
                        await member.send("🙊 You have done well mime. You may now speak!")
                    except Exception:
                        pass
            mimed_user = None
            mime_until = None
            update_needed = True

        if jester_until and jester_until < now_utc:
            if jester_user:
                member = guild.get_member(jester_user)
                if member:
                    try:
                        # If they're also cringed, strip 🤡 from the forced
                        # Halloween nick instead of wiping the whole name.
                        cringe_row = await get_cringe_effect(guild.id, member.id)
                        if cringe_row and cringe_row["until_ts"] and cringe_row["until_ts"] >= now_utc:
                            base = clean_display_name(cringe_row["cringe_nick"])
                            base = _clamp_nick(base)
                            await set_cringe_effect(
                                guild.id,
                                member.id,
                                cringe_row["original_nick"],
                                base,
                                cringe_row["until_ts"].replace(tzinfo=timezone.utc)
                                if cringe_row["until_ts"].tzinfo is None
                                else cringe_row["until_ts"],
                            )
                            if member.nick != base:
                                await member.edit(nick=base)
                        else:
                            new_name = clean_display_name(member.display_name)
                            if new_name != member.display_name:
                                await member.edit(nick=new_name)
                    except Exception as e:
                        log.warning("Failed to clean expired jester nick: %s", e)
            jester_user = None
            jester_until = None
            update_needed = True

        if target_until and target_until < now_utc:
            targeted_user = None
            target_until = None
            update_needed = True

        if update_needed:
            await ensure_db()
            async with pool.acquire() as conn:
                await conn.execute("""
                    UPDATE active_effects
                    SET cursed_user = $2,
                        curse_until = $3,
                        mimed_user = $4,
                        mime_until = $5,
                        jester_user = $6,
                        jester_until = $7,
                        targeted_user = $8,
                        target_until = $9
                    WHERE guild_id = $1
                """, guild.id,
                   cursed_user, curse_until,
                   mimed_user, mime_until,
                   jester_user, jester_until,
                   targeted_user, target_until)

        # Curse effect — reply with quack (no reaction)
        if cursed_user == message.author.id and curse_until and curse_until >= now_utc:
            if random.random() < 0.20:
                try:
                    await message.reply("quack", mention_author=False)
                except Exception:
                    try:
                        await message.channel.send("quack")
                    except Exception:
                        pass

        # Target effect — 20% chance of 💩 reaction
        if targeted_user == message.author.id and target_until and target_until >= now_utc:
            if random.random() < 0.20:
                try:
                    await message.add_reaction("💩")
                except Exception:
                    pass

        # Mime effect (soft): delay ~1s, only long-ish text, allow GIFs/media
        if mimed_user == message.author.id and mime_until and mime_until >= now_utc:
            if _mime_should_delete(message):
                async def _delayed_mime_delete(msg: discord.Message):
                    await asyncio.sleep(1.0)
                    try:
                        await msg.delete()
                    except Exception as e:
                        log.warning("Failed to delete mimed message: %s", e)

                asyncio.create_task(_delayed_mime_delete(message))
                # Still count the message / process commands; delete is delayed

        jester_active = (
            jester_user == message.author.id
            and jester_until
            and jester_until >= now_utc
        )
    else:
        jester_active = False

    # Nick powers: cringe owns the full nickname; jester only adds 🤡.
    # Never let both fight each other (that caused an infinite nick loop).
    if isinstance(message.author, discord.Member):
        cringe = await get_cringe_effect(guild.id, message.author.id)
        if cringe:
            until_ts = cringe["until_ts"]
            if until_ts and until_ts < now_utc:
                await clear_cringe_effect(guild.id, message.author.id)
                await restore_cringe_nick(message.author, cringe["original_nick"])
                # After cringe ends, jester can still apply if active
                if jester_active:
                    try:
                        if "🤡" not in message.author.display_name:
                            base = snapshot_original_nick(message.author) or clean_display_name(
                                message.author.display_name
                            )
                            await message.author.edit(nick=_clamp_nick(f"{base} 🤡"))
                    except Exception as e:
                        log.warning("Failed to apply jester nick after cringe ended: %s", e)
            else:
                want = cringe["cringe_nick"]
                if jester_active and "🤡" not in want:
                    want = _clamp_nick(f"{clean_display_name(want)} 🤡")
                    # Persist so we don't re-edit every message
                    try:
                        until_aware = until_ts
                        if until_aware.tzinfo is None:
                            until_aware = until_aware.replace(tzinfo=timezone.utc)
                        await set_cringe_effect(
                            guild.id,
                            message.author.id,
                            cringe["original_nick"],
                            want,
                            until_aware,
                        )
                    except Exception as e:
                        log.warning("Failed to sync cringe+jester nick: %s", e)
                if message.author.nick != want:
                    try:
                        await message.author.edit(nick=want)
                    except Exception as e:
                        log.warning("Failed to re-apply cringe nick: %s", e)
        elif jester_active:
            try:
                if "🤡" not in message.author.display_name:
                    base = snapshot_original_nick(message.author) or clean_display_name(
                        message.author.display_name
                    )
                    await message.author.edit(nick=_clamp_nick(f"{base} 🤡"))
            except Exception as e:
                log.warning("Failed to apply jester nick: %s", e)

    await bot.process_commands(message)


# ------------------------------------------------------------
# ❤️ D_ZLOVE REACTION TRACKER
# ------------------------------------------------------------

# Prefer environment variables so the bot is not tied to one server.
TARGET_CHANNEL_ID = int(os.getenv("LOVE_CHANNEL_ID", "1500998760875167744"))
TARGET_EMOJI_NAME = os.getenv("LOVE_EMOJI_NAME", "D_ZLove")
TARGET_EMOJI_ID = int(os.getenv("LOVE_EMOJI_ID", "1295255068483784786"))


async def get_love_total():
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT total FROM d_zlove_total WHERE id = 1;")
        return row["total"] if row else 0


async def set_love_total(value: int):
    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE d_zlove_total
            SET total = $1
            WHERE id = 1;
        """, value)


@bot.event
async def on_reaction_add(reaction, user):
    if user.bot:
        return

    emoji_obj = reaction.emoji
    if (
        getattr(emoji_obj, "name", None) != TARGET_EMOJI_NAME
        and getattr(emoji_obj, "id", None) != TARGET_EMOJI_ID
    ):
        return

    total = await get_love_total()
    await set_love_total(total + 1)


@bot.event
async def on_reaction_remove(reaction, user):
    if user.bot:
        return

    emoji_obj = reaction.emoji
    if (
        getattr(emoji_obj, "name", None) != TARGET_EMOJI_NAME
        and getattr(emoji_obj, "id", None) != TARGET_EMOJI_ID
    ):
        return

    total = await get_love_total()
    await set_love_total(max(0, total - 1))


async def update_love_channel():
    global pool
    await bot.wait_until_ready()

    while pool is None:
        log.info("Waiting for database pool for love tracker...")
        await asyncio.sleep(1)

    channel = bot.get_channel(TARGET_CHANNEL_ID)

    while True:
        total = await get_love_total()
        if channel:
            try:
                await channel.edit(name=f"❤️: {total}")
            except Exception as e:
                log.warning("Failed to update love channel name: %s", e)
        await asyncio.sleep(300)  # 5 minutes


# -----------------------------------------
# /forcesync + on_ready
# -----------------------------------------

@tree.command(name="forcesync", description="Force sync slash commands.")
async def forcesync(interaction: discord.Interaction):
    await tree.sync()
    await interaction.response.send_message("Slash commands synced.")


async def restore_champion_presence():
    """Re-apply the current champion's status on startup — otherwise a
    restart/redeploy leaves the bot blank until the next daily reset,
    which could be up to 24 hours away.
    """
    await ensure_db()
    for guild in bot.guilds:
        settings = await get_guild_settings(guild.id)
        champion_id = settings["current_champion_id"]
        if not champion_id:
            continue

        member = guild.get_member(champion_id)
        if not member:
            continue

        display_name = clean_display_name(member.display_name)
        try:
            await bot.change_presence(
                activity=discord.Activity(
                    type=discord.ActivityType.playing,
                    name=f"👑 {display_name}"
                )
            )
        except Exception as e:
            log.warning("Failed to restore champion presence: %s", e)
        return  # presence is bot-wide, not per-guild — first champion found wins


@bot.event
async def on_ready():
    await init_db()
    await tree.sync()

    if not daily_reset_loop.is_running():
        daily_reset_loop.start()

    if not hangout_loop.is_running():
        hangout_loop.start()

    await register_open_hangout_views()

    asyncio.create_task(update_love_channel())
    await restore_champion_presence()

    log.info("Bot is online as %s", bot.user)


# -----------------------------------------
# HANGOUTS
# -----------------------------------------

HANGOUT_ID_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I
HANGOUT_TITLE_MAX = 80
HANGOUT_DESC_MAX = 400
HANGOUT_REMIND_MINUTES = 5
HANGOUT_CLOSE_MINUTES = 30

# Common timezone aliases → pytz names
HANGOUT_TZ_ALIASES = {
    "EST": "US/Eastern",
    "EDT": "US/Eastern",
    "ET": "US/Eastern",
    "CST": "US/Central",
    "CDT": "US/Central",
    "CT": "US/Central",
    "MST": "US/Mountain",
    "MDT": "US/Mountain",
    "MT": "US/Mountain",
    "PST": "US/Pacific",
    "PDT": "US/Pacific",
    "PT": "US/Pacific",
    "UTC": "UTC",
    "GMT": "UTC",
    "BST": "Europe/London",
    "CET": "Europe/Paris",
    "CEST": "Europe/Paris",
}


def _resolve_hangout_tz(raw: str):
    """Return a pytz timezone or None if unrecognized."""
    key = (raw or "").strip()
    if not key:
        return None
    mapped = HANGOUT_TZ_ALIASES.get(key.upper())
    name = mapped or key
    try:
        return pytz.timezone(name)
    except Exception:
        return None


async def _generate_hangout_id(guild_id: int) -> str:
    await ensure_db()
    for _ in range(40):
        code = "".join(random.choice(HANGOUT_ID_CHARS) for _ in range(4))
        async with pool.acquire() as conn:
            exists = await conn.fetchval(
                "SELECT 1 FROM hangouts WHERE guild_id = $1 AND hangout_id = $2",
                guild_id,
                code,
            )
        if not exists:
            return code
    raise RuntimeError("Could not allocate hangout ID")


async def get_hangout(guild_id: int, hangout_id: str):
    await ensure_db()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            """
            SELECT * FROM hangouts
            WHERE guild_id = $1 AND hangout_id = $2
            """,
            guild_id,
            hangout_id.upper(),
        )


async def get_hangout_attendee_ids(guild_id: int, hangout_id: str) -> list[int]:
    await ensure_db()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT user_id FROM hangout_attendees
            WHERE guild_id = $1 AND hangout_id = $2
            """,
            guild_id,
            hangout_id.upper(),
        )
    return [int(r["user_id"]) for r in rows]


async def is_hangout_attending(guild_id: int, hangout_id: str, user_id: int) -> bool:
    await ensure_db()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT 1 FROM hangout_attendees
            WHERE guild_id = $1 AND hangout_id = $2 AND user_id = $3
            """,
            guild_id,
            hangout_id.upper(),
            user_id,
        )
    return row is not None


async def add_hangout_attendee(guild_id: int, hangout_id: str, user_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO hangout_attendees (guild_id, hangout_id, user_id)
            VALUES ($1, $2, $3)
            ON CONFLICT DO NOTHING
            """,
            guild_id,
            hangout_id.upper(),
            user_id,
        )


async def remove_hangout_attendee(guild_id: int, hangout_id: str, user_id: int):
    await ensure_db()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            DELETE FROM hangout_attendees
            WHERE guild_id = $1 AND hangout_id = $2 AND user_id = $3
            """,
            guild_id,
            hangout_id.upper(),
            user_id,
        )


def hangout_starts_unix(row) -> int:
    starts = row["starts_at"]
    if starts.tzinfo is None:
        starts = starts.replace(tzinfo=timezone.utc)
    else:
        starts = starts.astimezone(timezone.utc)
    return int(starts.timestamp())


def build_hangout_embed(row, attendee_count: int | None = None) -> discord.Embed:
    unix = hangout_starts_unix(row)
    color_val = row["color"]
    if color_val is not None and int(color_val) != 0:
        color = discord.Color(int(color_val))
    else:
        color = discord.Color.blurple()

    visibility = "Public" if row["is_public"] else "Private"
    attending = 0 if attendee_count is None else int(attendee_count)

    desc = (row["description"] or "").strip()
    if len(desc) > 400:
        desc = desc[:397] + "…"

    # Discord timestamps auto-convert to each viewer's local timezone:
    # :D = date only, :t = time only, :R = relative
    lines = [
        desc,
        "",
        f"-# 🗓️ When: <t:{unix}:D>",
        f"-# ⏰ Time: <t:{unix}:t>",
        f"-# ⚡️ Starts: <t:{unix}:R>",
        f"-# 👁️ Visible: {visibility}",
        f"-# 👤 Attending: {attending}",
        "",
        f"-# ID: `{row['hangout_id']}`",
    ]

    embed = discord.Embed(
        title=row["title"],
        description="\n".join(lines),
        color=color,
    )
    return embed


HANGOUT_ATTENDEE_PAGE_SIZE = 50


async def _hangout_attendee_page_embed(
    guild: discord.Guild,
    hangout_id: str,
    creator_id: int,
    title: str,
    page: int,
) -> tuple[discord.Embed, int, int]:
    """
    Build an ephemeral attendee-list embed for one page.
    Returns (embed, page_index, total_pages).
    """
    ids = await get_hangout_attendee_ids(guild.id, hangout_id)
    # Host first, then everyone else in stable order
    ordered: list[int] = []
    if creator_id in ids:
        ordered.append(creator_id)
    for uid in ids:
        if uid != creator_id:
            ordered.append(uid)

    total = len(ordered)
    total_pages = max(1, (total + HANGOUT_ATTENDEE_PAGE_SIZE - 1) // HANGOUT_ATTENDEE_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start = page * HANGOUT_ATTENDEE_PAGE_SIZE
    chunk = ordered[start : start + HANGOUT_ATTENDEE_PAGE_SIZE]

    if not chunk:
        body = "-# No one is attending yet."
    else:
        lines = []
        for uid in chunk:
            member = guild.get_member(uid)
            label = member.mention if member else f"<@{uid}>"
            if uid == creator_id:
                lines.append(f"• {label} *(host)*")
            else:
                lines.append(f"• {label}")
        body = "\n".join(lines)

    header = f"👥 **Attending** — **{title}** (`{hangout_id}`)\n"
    header += f"-# {total} member{'s' if total != 1 else ''}"
    if total_pages > 1:
        header += f" · Page {page + 1}/{total_pages}"

    embed = discord.Embed(
        description=f"{header}\n\n{body}",
        color=discord.Color.blurple(),
    )
    return embed, page, total_pages


class HangoutAttendeeListView(discord.ui.View):
    """Ephemeral pagination for the attendee list (not persistent)."""

    def __init__(
        self,
        hangout_id: str,
        creator_id: int,
        title: str,
        page: int,
        total_pages: int,
    ):
        super().__init__(timeout=180)
        self.hangout_id = hangout_id.upper()
        self.creator_id = creator_id
        self.title = title
        self.page = page
        self.total_pages = total_pages
        self._sync_buttons()

    def _sync_buttons(self):
        self.clear_items()
        if self.total_pages <= 1:
            return
        prev_btn = discord.ui.Button(
            label="Previous",
            style=discord.ButtonStyle.secondary,
            emoji="◀️",
            disabled=self.page <= 0,
        )
        next_btn = discord.ui.Button(
            label="Next",
            style=discord.ButtonStyle.secondary,
            emoji="▶️",
            disabled=self.page >= self.total_pages - 1,
        )
        prev_btn.callback = self._prev
        next_btn.callback = self._next
        self.add_item(prev_btn)
        self.add_item(next_btn)

    async def _prev(self, interaction: discord.Interaction):
        await self._goto(interaction, self.page - 1)

    async def _next(self, interaction: discord.Interaction):
        await self._goto(interaction, self.page + 1)

    async def _goto(self, interaction: discord.Interaction, page: int):
        if interaction.guild is None:
            await interaction.response.defer()
            return
        embed, page, total_pages = await _hangout_attendee_page_embed(
            interaction.guild,
            self.hangout_id,
            self.creator_id,
            self.title,
            page,
        )
        self.page = page
        self.total_pages = total_pages
        self._sync_buttons()
        await interaction.response.edit_message(embed=embed, view=self)


class HangoutAttendView(discord.ui.View):
    """Persistent attend/leave/who's-going controls for a hangout."""

    def __init__(self, hangout_id: str):
        super().__init__(timeout=None)
        self.hangout_id = hangout_id.upper()
        attend_btn = discord.ui.Button(
            label="Attend",
            style=discord.ButtonStyle.success,
            emoji="✅",
            custom_id=f"hangout:{self.hangout_id}:attend",
        )
        leave_btn = discord.ui.Button(
            label="Leave",
            style=discord.ButtonStyle.secondary,
            emoji="🚪",
            custom_id=f"hangout:{self.hangout_id}:leave",
        )
        list_btn = discord.ui.Button(
            label="Who’s going?",
            style=discord.ButtonStyle.primary,
            emoji="👥",
            custom_id=f"hangout:{self.hangout_id}:list",
        )
        attend_btn.callback = self._attend
        leave_btn.callback = self._leave
        list_btn.callback = self._list
        self.add_item(attend_btn)
        self.add_item(leave_btn)
        self.add_item(list_btn)

    async def _attend(self, interaction: discord.Interaction):
        await self._handle(interaction, joining=True)

    async def _leave(self, interaction: discord.Interaction):
        await self._handle(interaction, joining=False)

    async def _list(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message(
                "❌ Hangouts only work in a server.", ephemeral=True
            )
            return

        row = await get_hangout(interaction.guild.id, self.hangout_id)
        if not row:
            await interaction.response.send_message(
                "❌ That hangout doesn’t exist.", ephemeral=True
            )
            return

        embed, page, total_pages = await _hangout_attendee_page_embed(
            interaction.guild,
            self.hangout_id,
            int(row["creator_id"]),
            row["title"],
            0,
        )
        view = HangoutAttendeeListView(
            hangout_id=self.hangout_id,
            creator_id=int(row["creator_id"]),
            title=row["title"],
            page=page,
            total_pages=total_pages,
        )
        await interaction.response.send_message(
            embed=embed, view=view if total_pages > 1 else None, ephemeral=True
        )

    async def _handle(self, interaction: discord.Interaction, joining: bool):
        if interaction.guild is None:
            await interaction.response.send_message(
                "❌ Hangouts only work in a server.", ephemeral=True
            )
            return

        guild_id = interaction.guild.id
        user_id = interaction.user.id
        row = await get_hangout(guild_id, self.hangout_id)
        if not row:
            await interaction.response.send_message(
                "❌ That hangout doesn’t exist.", ephemeral=True
            )
            return
        if row["closed"]:
            await interaction.response.send_message(
                "❌ This hangout has ended.", ephemeral=True
            )
            return

        already = await is_hangout_attending(guild_id, self.hangout_id, user_id)
        if joining:
            if already:
                await interaction.response.send_message(
                    "You’re already attending this hangout.", ephemeral=True
                )
                return
            await add_hangout_attendee(guild_id, self.hangout_id, user_id)
            await interaction.response.send_message(
                f"✅ You’re attending **{row['title']}** (`{self.hangout_id}`).",
                ephemeral=True,
            )
        else:
            if not already:
                await interaction.response.send_message(
                    "You’re not attending this hangout.", ephemeral=True
                )
                return
            if user_id == row["creator_id"]:
                await interaction.response.send_message(
                    "❌ The creator can’t leave their own hangout.", ephemeral=True
                )
                return
            await remove_hangout_attendee(guild_id, self.hangout_id, user_id)
            await interaction.response.send_message(
                f"🚪 You left **{row['title']}**.",
                ephemeral=True,
            )


async def register_open_hangout_views():
    """Re-bind Attend/Leave buttons after bot restart."""
    await ensure_db()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT hangout_id FROM hangouts WHERE closed = FALSE"
        )
    for row in rows:
        bot.add_view(HangoutAttendView(row["hangout_id"]))
    if rows:
        log.info("Registered %d open hangout view(s)", len(rows))


class HangoutVisibilityView(discord.ui.View):
    """After the create modal: choose Public or Private."""

    def __init__(self, payload: dict):
        super().__init__(timeout=180)
        self.payload = payload
        self._used = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.payload["creator_id"]:
            await interaction.response.send_message(
                "❌ Only the creator can choose visibility.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Public", style=discord.ButtonStyle.primary, emoji="📢")
    async def public_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._finish(interaction, is_public=True)

    @discord.ui.button(label="Private", style=discord.ButtonStyle.secondary, emoji="🔒")
    async def private_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._finish(interaction, is_public=False)

    async def _finish(self, interaction: discord.Interaction, is_public: bool):
        if self._used:
            await interaction.response.send_message("❌ Already created.", ephemeral=True)
            return
        self._used = True
        for child in self.children:
            child.disabled = True

        guild = interaction.guild
        if guild is None:
            await interaction.response.edit_message(
                content="❌ Hangouts only work in a server.", view=self
            )
            return

        guild_id = guild.id
        creator_id = self.payload["creator_id"]
        try:
            hangout_id = await _generate_hangout_id(guild_id)
        except Exception as e:
            log.error("Hangout ID alloc failed: %s", e)
            await interaction.response.edit_message(
                content="❌ Couldn’t create a hangout ID. Try again.", view=self
            )
            return

        color = self.payload.get("color")
        starts_at = self.payload["starts_at"]  # naive UTC

        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO hangouts (
                    guild_id, hangout_id, creator_id, title, description,
                    starts_at, timezone_str, color, is_public, closed, reminded
                )
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9, FALSE, FALSE)
                """,
                guild_id,
                hangout_id,
                creator_id,
                self.payload["title"],
                self.payload["description"],
                starts_at,
                self.payload["timezone_str"],
                color,
                is_public,
            )
        await add_hangout_attendee(guild_id, hangout_id, creator_id)

        row = await get_hangout(guild_id, hangout_id)
        embed = build_hangout_embed(row, attendee_count=1)
        view = HangoutAttendView(hangout_id)
        bot.add_view(view)

        # DM creator
        dm_ok = False
        try:
            user = interaction.user
            await user.send(
                content=(
                    f"Your hangout **{row['title']}** is ready.\n"
                    f"Share this ID: `{hangout_id}`\n"
                    f"Others can run `/hangout view {hangout_id}`"
                ),
                embed=embed,
            )
            dm_ok = True
        except Exception:
            dm_ok = False

        channel_id = None
        message_id = None
        if is_public and interaction.channel is not None:
            try:
                posted = await interaction.channel.send(embed=embed, view=view)
                channel_id = posted.channel.id
                message_id = posted.id
            except Exception as e:
                log.warning("Failed to post public hangout: %s", e)

        if channel_id and message_id:
            async with pool.acquire() as conn:
                await conn.execute(
                    """
                    UPDATE hangouts
                    SET channel_id = $3, message_id = $4
                    WHERE guild_id = $1 AND hangout_id = $2
                    """,
                    guild_id,
                    hangout_id,
                    channel_id,
                    message_id,
                )

        note = ""
        if not dm_ok:
            note = (
                "\n-# Couldn’t DM you — enable **Server Members DMs** "
                "if you want the 5-minute reminder."
            )

        await interaction.response.edit_message(
            content=(
                f"✅ Hangout **{row['title']}** created (`{hangout_id}`).\n"
                f"-# {'Public post sent in channel.' if is_public else 'Private — share the ID with friends.'}"
                f"{note}"
            ),
            embed=embed,
            view=view if not is_public else None,
        )


class HangoutCreateModal(discord.ui.Modal, title="Create a Hangout"):
    title_input = discord.ui.TextInput(
        label="Title",
        placeholder="Friday game night",
        max_length=HANGOUT_TITLE_MAX,
        required=True,
    )
    description_input = discord.ui.TextInput(
        label="Description",
        placeholder="What are we doing? (max 400 characters)",
        style=discord.TextStyle.paragraph,
        max_length=HANGOUT_DESC_MAX,
        required=True,
    )
    date_input = discord.ui.TextInput(
        label="Date",
        placeholder="2026-11-20",
        max_length=10,
        required=True,
    )
    time_input = discord.ui.TextInput(
        label="Time (24h)",
        placeholder="19:30",
        max_length=5,
        required=True,
    )
    timezone_input = discord.ui.TextInput(
        label="Timezone",
        placeholder="EST or America/New_York",
        max_length=40,
        required=True,
    )

    def __init__(self, creator_id: int, color: int | None):
        super().__init__()
        self.creator_id = creator_id
        self.color = color

    async def on_submit(self, interaction: discord.Interaction):
        title = str(self.title_input).strip()
        description = str(self.description_input).strip()
        date_raw = str(self.date_input).strip()
        time_raw = str(self.time_input).strip()
        tz_raw = str(self.timezone_input).strip()

        if not title:
            await interaction.response.send_message("❌ Title is required.", ephemeral=True)
            return
        if not description:
            await interaction.response.send_message("❌ Description is required.", ephemeral=True)
            return

        tz = _resolve_hangout_tz(tz_raw)
        if tz is None:
            await interaction.response.send_message(
                "❌ Timezone not recognized.\n"
                "-# Try `EST`, `PST`, `UTC`, or `America/New_York`.",
                ephemeral=True,
            )
            return

        try:
            date_part = datetime.strptime(date_raw, "%Y-%m-%d").date()
        except ValueError:
            await interaction.response.send_message(
                "❌ Invalid date. Use `YYYY-MM-DD` (e.g. `2026-11-20`).",
                ephemeral=True,
            )
            return

        try:
            time_part = datetime.strptime(time_raw, "%H:%M").time()
        except ValueError:
            await interaction.response.send_message(
                "❌ Invalid time. Use 24h `HH:MM` (e.g. `19:30`).",
                ephemeral=True,
            )
            return

        local_dt = tz.localize(datetime.combine(date_part, time_part))
        starts_utc = local_dt.astimezone(timezone.utc)
        if starts_utc <= utcnow():
            await interaction.response.send_message(
                "❌ That time is in the past. Pick a future date/time.",
                ephemeral=True,
            )
            return

        payload = {
            "creator_id": self.creator_id,
            "title": title[:HANGOUT_TITLE_MAX],
            "description": description[:HANGOUT_DESC_MAX],
            "starts_at": starts_utc.replace(tzinfo=None),
            "timezone_str": tz_raw,
            "color": self.color,
        }
        view = HangoutVisibilityView(payload)
        await interaction.response.send_message(
            "Almost done — is this hangout **public** or **private**?\n"
            "-# Public: posted in this channel\n"
            "-# Private: only people with the ID can view it",
            view=view,
            ephemeral=True,
        )



def _parse_hangout_schedule(date_raw: str, time_raw: str, tz_raw: str):
    """
    Validate date/time/timezone. Returns (starts_utc_naive, tz_raw, error_message).
    """
    tz = _resolve_hangout_tz(tz_raw)
    if tz is None:
        return None, None, (
            "❌ Timezone not recognized.\n"
            "-# Try `EST`, `PST`, `UTC`, or `America/New_York`."
        )
    try:
        date_part = datetime.strptime(date_raw.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None, None, "❌ Invalid date. Use `YYYY-MM-DD` (e.g. `2026-11-20`)."
    try:
        time_part = datetime.strptime(time_raw.strip(), "%H:%M").time()
    except ValueError:
        return None, None, "❌ Invalid time. Use 24h `HH:MM` (e.g. `19:30`)."
    local_dt = tz.localize(datetime.combine(date_part, time_part))
    starts_utc = local_dt.astimezone(timezone.utc)
    if starts_utc <= utcnow():
        return None, None, "❌ That time is in the past. Pick a future date/time."
    return starts_utc.replace(tzinfo=None), tz_raw.strip(), None


def _hangout_local_parts(row) -> tuple[str, str, str]:
    """Return (date_str, time_str, tz_str) for pre-filling the edit modal."""
    tz_raw = row["timezone_str"] or "UTC"
    tz = _resolve_hangout_tz(tz_raw) or pytz.UTC
    starts = row["starts_at"]
    if starts.tzinfo is None:
        starts = starts.replace(tzinfo=timezone.utc)
    else:
        starts = starts.astimezone(timezone.utc)
    local = starts.astimezone(tz)
    return local.strftime("%Y-%m-%d"), local.strftime("%H:%M"), tz_raw


async def _dm_hangout_attendees(
    guild: discord.Guild,
    hangout_id: str,
    *,
    exclude_user_id: int | None = None,
    content: str | None = None,
    embed: discord.Embed | None = None,
) -> tuple[int, int]:
    """DM current attendees. Returns (sent, failed)."""
    ids = await get_hangout_attendee_ids(guild.id, hangout_id)
    sent = failed = 0
    for uid in ids:
        if exclude_user_id is not None and uid == exclude_user_id:
            continue
        member = guild.get_member(uid)
        if member is None:
            try:
                member = await guild.fetch_member(uid)
            except Exception:
                failed += 1
                continue
        try:
            await member.send(content=content, embed=embed)
            sent += 1
        except Exception:
            failed += 1
    return sent, failed


async def _try_update_public_hangout_message(guild: discord.Guild, row, embed: discord.Embed, view=None):
    """Edit the original public post if we still can."""
    channel_id = row["channel_id"]
    message_id = row["message_id"]
    if not channel_id or not message_id:
        return
    channel = guild.get_channel(channel_id)
    if channel is None:
        return
    try:
        msg = await channel.fetch_message(message_id)
        kwargs = {"embed": embed}
        if view is not None:
            kwargs["view"] = view
        await msg.edit(**kwargs)
    except Exception as e:
        log.warning("Could not edit public hangout message: %s", e)


async def _try_delete_public_hangout_message(guild: discord.Guild, row):
    channel_id = row["channel_id"]
    message_id = row["message_id"]
    if not channel_id or not message_id:
        return
    channel = guild.get_channel(channel_id)
    if channel is None:
        return
    try:
        msg = await channel.fetch_message(message_id)
        await msg.delete()
    except Exception as e:
        log.warning("Could not delete public hangout message: %s", e)


class HangoutEditConfirmView(discord.ui.View):
    """
    Save changes or delete. Timeout = nothing is applied.
    """

    def __init__(self, guild_id: int, hangout_id: str, creator_id: int, pending: dict, original: dict):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        self.hangout_id = hangout_id.upper()
        self.creator_id = creator_id
        self.pending = pending
        self.original = original
        self._done = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.creator_id:
            await interaction.response.send_message(
                "❌ Only the host can confirm these changes.", ephemeral=True
            )
            return False
        return True

    async def on_timeout(self):
        self._done = True

    def _changes_made(self) -> bool:
        o, p = self.original, self.pending
        if (o["title"] or "") != (p["title"] or ""):
            return True
        if (o["description"] or "") != (p["description"] or ""):
            return True
        if (o["timezone_str"] or "") != (p["timezone_str"] or ""):
            return True
        # Compare starts_at to the minute
        os_ = o["starts_at"]
        ps_ = p["starts_at"]
        if hasattr(os_, "replace"):
            os_ = os_.replace(tzinfo=None, second=0, microsecond=0) if os_.tzinfo is None else os_
        if os_ != ps_:
            # normalize
            def _naive(dt):
                if dt is None:
                    return None
                if getattr(dt, "tzinfo", None) is not None:
                    dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
                return dt.replace(second=0, microsecond=0)
            if _naive(o["starts_at"]) != _naive(p["starts_at"]):
                return True
        return False

    @discord.ui.button(label="Save changes", style=discord.ButtonStyle.success, emoji="💾")
    async def save_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._done:
            await interaction.response.send_message("❌ This menu expired.", ephemeral=True)
            return
        if not self._changes_made():
            self._done = True
            for c in self.children:
                c.disabled = True
            await interaction.response.edit_message(
                content="No changes detected — nothing was updated.",
                embed=None,
                view=self,
            )
            return

        self._done = True
        for c in self.children:
            c.disabled = True

        guild = interaction.guild
        p = self.pending
        time_changed = False
        def _naive(dt):
            if dt is None:
                return None
            if getattr(dt, "tzinfo", None) is not None:
                dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
            return dt.replace(second=0, microsecond=0)
        if _naive(self.original["starts_at"]) != _naive(p["starts_at"]):
            time_changed = True

        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE hangouts
                SET title = $3,
                    description = $4,
                    starts_at = $5,
                    timezone_str = $6,
                    reminded = CASE WHEN $7 THEN FALSE ELSE reminded END
                WHERE guild_id = $1 AND hangout_id = $2
                """,
                self.guild_id,
                self.hangout_id,
                p["title"],
                p["description"],
                p["starts_at"],
                p["timezone_str"],
                time_changed,
            )

        row = await get_hangout(self.guild_id, self.hangout_id)
        attendees = await get_hangout_attendee_ids(self.guild_id, self.hangout_id)
        embed = build_hangout_embed(row, attendee_count=len(attendees))
        view = HangoutAttendView(self.hangout_id)
        bot.add_view(view)

        if row and row["is_public"]:
            await _try_update_public_hangout_message(guild, row, embed, view)

        sent, failed = await _dm_hangout_attendees(
            guild,
            self.hangout_id,
            content=f"**Hangout updated** — **{row['title']}** (`{self.hangout_id}`)",
            embed=embed,
        )

        await interaction.response.edit_message(
            content=(
                f"✅ Hangout **{row['title']}** updated.\n"
                f"-# Notified attendees: **{sent}** · Couldn’t DM: **{failed}**"
            ),
            embed=embed,
            view=None,
        )

    @discord.ui.button(label="Delete hangout", style=discord.ButtonStyle.danger, emoji="🗑️")
    async def delete_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._done:
            await interaction.response.send_message("❌ This menu expired.", ephemeral=True)
            return
        self._done = True
        for c in self.children:
            c.disabled = True

        guild = interaction.guild
        row = await get_hangout(self.guild_id, self.hangout_id)
        title = row["title"] if row else self.original.get("title", "Hangout")

        body = (
            f"**Hangout cancelled**\n"
            f"**{title}** (`{self.hangout_id}`) was deleted by the host.\n"
            f"-# Check `/hangout` → **List** for other public hangouts."
        )
        sent, failed = await _dm_hangout_attendees(
            guild,
            self.hangout_id,
            exclude_user_id=self.creator_id,
            content=body,
        )

        if row:
            await _try_delete_public_hangout_message(guild, row)

        await ensure_db()
        async with pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM hangout_attendees WHERE guild_id = $1 AND hangout_id = $2",
                self.guild_id,
                self.hangout_id,
            )
            await conn.execute(
                "DELETE FROM hangouts WHERE guild_id = $1 AND hangout_id = $2",
                self.guild_id,
                self.hangout_id,
            )

        await interaction.response.edit_message(
            content=(
                f"🗑️ Hangout **{title}** (`{self.hangout_id}`) deleted.\n"
                f"-# Attendees notified: **{sent}** · Couldn’t DM: **{failed}**"
            ),
            embed=None,
            view=None,
        )


class HangoutEditModal(discord.ui.Modal, title="Edit Hangout"):
    title_input = discord.ui.TextInput(
        label="Title",
        max_length=HANGOUT_TITLE_MAX,
        required=True,
    )
    description_input = discord.ui.TextInput(
        label="Description",
        style=discord.TextStyle.paragraph,
        max_length=HANGOUT_DESC_MAX,
        required=True,
    )
    date_input = discord.ui.TextInput(
        label="Date",
        placeholder="2026-11-20",
        max_length=10,
        required=True,
    )
    time_input = discord.ui.TextInput(
        label="Time (24h)",
        placeholder="19:30",
        max_length=5,
        required=True,
    )
    timezone_input = discord.ui.TextInput(
        label="Timezone",
        placeholder="EST or America/New_York",
        max_length=40,
        required=True,
    )

    def __init__(self, guild_id: int, hangout_id: str, creator_id: int, row):
        super().__init__()
        self.guild_id = guild_id
        self.hangout_id = hangout_id.upper()
        self.creator_id = creator_id
        self.original_row = dict(row)

        date_s, time_s, tz_s = _hangout_local_parts(row)
        self.title_input.default = (row["title"] or "")[:HANGOUT_TITLE_MAX]
        self.description_input.default = (row["description"] or "")[:HANGOUT_DESC_MAX]
        self.date_input.default = date_s
        self.time_input.default = time_s
        self.timezone_input.default = tz_s

    async def on_submit(self, interaction: discord.Interaction):
        title = str(self.title_input).strip()
        description = str(self.description_input).strip()
        if not title or not description:
            await interaction.response.send_message(
                "❌ Title and description are required.", ephemeral=True
            )
            return

        starts_at, tz_raw, err = _parse_hangout_schedule(
            str(self.date_input), str(self.time_input), str(self.timezone_input)
        )
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return

        # Re-check not started / not closed
        live = await get_hangout(self.guild_id, self.hangout_id)
        if not live or live["closed"]:
            await interaction.response.send_message(
                "❌ This hangout can’t be edited anymore.", ephemeral=True
            )
            return
        starts = live["starts_at"]
        if starts.tzinfo is None:
            starts_cmp = starts.replace(tzinfo=timezone.utc)
        else:
            starts_cmp = starts.astimezone(timezone.utc)
        if starts_cmp <= utcnow():
            await interaction.response.send_message(
                "❌ You can’t edit a hangout that has already started.",
                ephemeral=True,
            )
            return

        pending = {
            "title": title[:HANGOUT_TITLE_MAX],
            "description": description[:HANGOUT_DESC_MAX],
            "starts_at": starts_at,
            "timezone_str": tz_raw,
        }
        original = {
            "title": live["title"],
            "description": live["description"],
            "starts_at": live["starts_at"],
            "timezone_str": live["timezone_str"],
        }

        # Preview embed with pending values
        preview = {
            **dict(live),
            **pending,
            "hangout_id": self.hangout_id,
        }
        count = len(await get_hangout_attendee_ids(self.guild_id, self.hangout_id))
        embed = build_hangout_embed(preview, attendee_count=count)
        view = HangoutEditConfirmView(
            self.guild_id, self.hangout_id, self.creator_id, pending, original
        )
        await interaction.response.send_message(
            "Review your changes. **Save** to apply, or **Delete** to cancel the hangout.\n"
            "-# If you do nothing, this expires and nothing changes.",
            embed=embed,
            view=view,
            ephemeral=True,
        )



@tree.command(name="hangout", description="Create and join simple hangouts")
@app_commands.describe(
    action="What do you want to do?",
    id="Hangout ID (needed for view / edit / announce)",
    message="Message to attendees (needed for announce)",
)
@app_commands.choices(
    action=[
        app_commands.Choice(name="Create", value="create"),
        app_commands.Choice(name="View", value="view"),
        app_commands.Choice(name="List", value="list"),
        app_commands.Choice(name="Edit", value="edit"),
        app_commands.Choice(name="Announce", value="announce"),
    ]
)
async def hangout(
    interaction: discord.Interaction,
    action: app_commands.Choice[str],
    id: str | None = None,
    message: str | None = None,
):
    if interaction.guild is None:
        await interaction.response.send_message(
            "❌ Hangouts only work in a server.", ephemeral=True
        )
        return

    act = action.value

    # ----- create -----
    if act == "create":
        color = None
        if isinstance(interaction.user, discord.Member):
            c = interaction.user.color
            if c and c.value != 0:
                color = c.value
        await interaction.response.send_modal(
            HangoutCreateModal(creator_id=interaction.user.id, color=color)
        )
        return

    # ----- view -----
    if act == "view":
        if not id or not id.strip():
            await interaction.response.send_message(
                "❌ Provide the hangout **id** to view.\n"
                "-# Example: `/hangout` → View → id: `A7K2`",
                ephemeral=True,
            )
            return
        code = id.strip().upper()
        row = await get_hangout(interaction.guild.id, code)
        if not row:
            await interaction.response.send_message(
                "❌ No hangout found with that ID.", ephemeral=True
            )
            return
        attendees = await get_hangout_attendee_ids(interaction.guild.id, code)
        embed = build_hangout_embed(row, attendee_count=len(attendees))
        view = HangoutAttendView(code) if not row["closed"] else None
        if view:
            bot.add_view(view)
        ephemeral = not row["is_public"]
        await interaction.response.send_message(
            embed=embed, view=view, ephemeral=ephemeral
        )
        return

    # ----- list -----
    if act == "list":
        await ensure_db()
        guild_id = interaction.guild.id
        user_id = interaction.user.id

        async with pool.acquire() as conn:
            attending_rows = await conn.fetch(
                """
                SELECT h.*
                FROM hangouts h
                JOIN hangout_attendees a
                  ON a.guild_id = h.guild_id AND a.hangout_id = h.hangout_id
                WHERE h.guild_id = $1
                  AND a.user_id = $2
                  AND h.closed = FALSE
                ORDER BY h.starts_at ASC
                LIMIT 50
                """,
                guild_id,
                user_id,
            )
            # Public only — never private, skip ones the user already attends
            # so the list has no duplicates. Upcoming first. Cap 50.
            public_rows = await conn.fetch(
                """
                SELECT h.*
                FROM hangouts h
                WHERE h.guild_id = $1
                  AND h.is_public = TRUE
                  AND h.closed = FALSE
                  AND NOT EXISTS (
                      SELECT 1 FROM hangout_attendees a
                      WHERE a.guild_id = h.guild_id
                        AND a.hangout_id = h.hangout_id
                        AND a.user_id = $2
                  )
                ORDER BY h.starts_at ASC
                LIMIT 50
                """,
                guild_id,
                user_id,
            )

        parts: list[str] = []

        parts.append("# ✅ Attending")
        if attending_rows:
            for row in attending_rows:
                unix = hangout_starts_unix(row)
                now_u = int(utcnow().timestamp())
                when_word = "Started" if unix <= now_u else "Starts"
                parts.append(
                    f"`{row['hangout_id']}` **{row['title']}** — {when_word} <t:{unix}:R>"
                )
        else:
            parts.append("-# You’re not attending any open hangouts.")

        parts.append("")
        parts.append("# 👤 Public")
        if public_rows:
            for row in public_rows:
                unix = hangout_starts_unix(row)
                # Medium date+time, no relative in brackets
                parts.append(
                    f"`{row['hangout_id']}` **{row['title']}** — <t:{unix}:f>"
                )
        else:
            parts.append("-# No upcoming public hangouts.")

        embed = discord.Embed(
            description="\n".join(parts),
            color=discord.Color.blurple(),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    # ----- edit -----
    if act == "edit":
        if not id or not id.strip():
            await interaction.response.send_message(
                "❌ Provide the hangout **id** to edit.",
                ephemeral=True,
            )
            return
        code = id.strip().upper()
        row = await get_hangout(interaction.guild.id, code)
        if not row:
            await interaction.response.send_message(
                "❌ No hangout found with that ID.", ephemeral=True
            )
            return
        if row["creator_id"] != interaction.user.id:
            await interaction.response.send_message(
                "❌ Only the host can edit this hangout.", ephemeral=True
            )
            return
        if row["closed"]:
            await interaction.response.send_message(
                "❌ This hangout has ended and can’t be edited.", ephemeral=True
            )
            return
        starts = row["starts_at"]
        if starts.tzinfo is None:
            starts_cmp = starts.replace(tzinfo=timezone.utc)
        else:
            starts_cmp = starts.astimezone(timezone.utc)
        if starts_cmp <= utcnow():
            await interaction.response.send_message(
                "❌ You can’t edit a hangout that has already started.",
                ephemeral=True,
            )
            return

        await interaction.response.send_modal(
            HangoutEditModal(
                guild_id=interaction.guild.id,
                hangout_id=code,
                creator_id=interaction.user.id,
                row=row,
            )
        )
        return

    # ----- announce -----
    if act == "announce":
        if not id or not id.strip():
            await interaction.response.send_message(
                "❌ Provide the hangout **id** to announce to.",
                ephemeral=True,
            )
            return
        text = (message or "").strip()
        if not text:
            await interaction.response.send_message(
                "❌ Provide a **message** for attendees.",
                ephemeral=True,
            )
            return
        if len(text) > 1000:
            await interaction.response.send_message(
                "❌ Keep the message under 1000 characters.",
                ephemeral=True,
            )
            return

        code = id.strip().upper()
        row = await get_hangout(interaction.guild.id, code)
        if not row:
            await interaction.response.send_message(
                "❌ No hangout found with that ID.", ephemeral=True
            )
            return
        if row["creator_id"] != interaction.user.id:
            await interaction.response.send_message(
                "❌ Only the creator can announce.", ephemeral=True
            )
            return
        if row["closed"]:
            await interaction.response.send_message(
                "❌ This hangout has ended.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        attendee_ids = await get_hangout_attendee_ids(interaction.guild.id, code)
        sent = 0
        failed = 0
        body = (
            f"**Hangout update** — **{row['title']}** (`{code}`)\n"
            f"{text}"
        )
        for uid in attendee_ids:
            member = interaction.guild.get_member(uid)
            if member is None:
                try:
                    member = await interaction.guild.fetch_member(uid)
                except Exception:
                    failed += 1
                    continue
            try:
                await member.send(body)
                sent += 1
            except Exception:
                failed += 1
        await interaction.followup.send(
            f"📢 Announcement sent to all attendees (including you).\n-# Delivered: **{sent}** · Couldn’t DM: **{failed}**",
            ephemeral=True,
        )
        return



@tasks.loop(minutes=1)
async def hangout_loop():
    """Remind 5 minutes before start; auto-close 30 minutes after start."""
    await ensure_db()
    now = utcnow().replace(tzinfo=None)
    remind_until = now + timedelta(minutes=HANGOUT_REMIND_MINUTES)
    close_before = now - timedelta(minutes=HANGOUT_CLOSE_MINUTES)

    async with pool.acquire() as conn:
        # Reminders
        to_remind = await conn.fetch(
            """
            SELECT * FROM hangouts
            WHERE closed = FALSE
              AND reminded = FALSE
              AND starts_at > $1
              AND starts_at <= $2
            """,
            now,
            remind_until,
        )
        # Closures
        to_close = await conn.fetch(
            """
            SELECT guild_id, hangout_id, title FROM hangouts
            WHERE closed = FALSE
              AND starts_at <= $1
            """,
            close_before,
        )

    for row in to_remind:
        guild = bot.get_guild(row["guild_id"])
        attendee_ids = await get_hangout_attendee_ids(
            row["guild_id"], row["hangout_id"]
        )
        unix = hangout_starts_unix(row)
        body = (
            f"⏰ **Hangout soon**\n"
            f"**{row['title']}** starts <t:{unix}:R>.\n"
            f"-# ID: `{row['hangout_id']}`"
        )
        for uid in attendee_ids:
            member = None
            if guild:
                member = guild.get_member(uid)
            if member is None and guild:
                try:
                    member = await guild.fetch_member(uid)
                except Exception:
                    continue
            if member is None:
                continue
            try:
                await member.send(body)
            except Exception:
                pass
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE hangouts SET reminded = TRUE
                WHERE guild_id = $1 AND hangout_id = $2
                """,
                row["guild_id"],
                row["hangout_id"],
            )

    for row in to_close:
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE hangouts SET closed = TRUE
                WHERE guild_id = $1 AND hangout_id = $2
                """,
                row["guild_id"],
                row["hangout_id"],
            )
        log.info(
            "Closed hangout %s in guild %s",
            row["hangout_id"],
            row["guild_id"],
        )


@hangout_loop.before_loop
async def before_hangout_loop():
    await bot.wait_until_ready()


# -----------------------------------------
# STICKY NOTES
# -----------------------------------------

STICKY_MAX_CHARS = 120
STICKY_MIN_CHARS = 4

# Very basic blocklist — expand as needed
STICKY_BLOCKED = {
    "discord.gg", "http://", "https://", "@everyone", "@here",
    "nigger", "faggot", "retard",  # hard blocked slurs
}


# Handwriting font filenames — searched in several possible folders
_STICKY_FONT_FILES = [
    ("PatrickHand-Regular.ttf", 28),
    ("Caveat-Variable.ttf", 32),
    ("Handlee-Regular.ttf", 28),
    ("Kalam-Regular.ttf", 26),
    ("GochiHand-Regular.ttf", 28),
    ("ShadowsIntoLight-Regular.ttf", 30),
    ("GloriaHallelujah-Regular.ttf", 26),
    ("HomemadeApple-Regular.ttf", 24),
    ("AmaticSC-Regular.ttf", 34),
    ("PermanentMarker-Regular.ttf", 24),
]


def _sticky_font_search_dirs() -> list[str]:
    """Possible locations for the fonts/ folder on different hosts."""
    here = os.path.dirname(os.path.abspath(__file__))
    cwd = os.getcwd()
    return [
        os.path.join(here, "fonts"),
        os.path.join(cwd, "fonts"),
        os.path.join(here, "..", "fonts"),
        "/app/fonts",
        "/app/src/fonts",
    ]


def _resolve_sticky_fonts() -> list[tuple[str, int]]:
    """Return (absolute_path, size) for fonts that actually exist on disk."""
    found: list[tuple[str, int]] = []
    seen: set[str] = set()
    for directory in _sticky_font_search_dirs():
        if not os.path.isdir(directory):
            continue
        for filename, size in _STICKY_FONT_FILES:
            path = os.path.abspath(os.path.join(directory, filename))
            if path in seen or not os.path.isfile(path):
                continue
            found.append((path, size))
            seen.add(path)
    return found


STICKY_FONTS: list[tuple[str, int]] = _resolve_sticky_fonts()
if STICKY_FONTS:
    log.info(
        "Sticky fonts loaded (%d): %s",
        len(STICKY_FONTS),
        [os.path.basename(p) for p, _ in STICKY_FONTS],
    )
else:
    log.warning(
        "No sticky fonts found. Searched: %s",
        _sticky_font_search_dirs(),
    )



# Discord custom emoji: <:name:id> or <a:name:id>
_CUSTOM_EMOJI_RE = re.compile(r"<a?:\w+:\d+>")


def _sticky_is_clean(text: str) -> tuple[bool, str]:
    """Basic moderation check. Returns (ok, reason)."""
    stripped = text.strip()
    if not stripped:
        return False, "Note cannot be empty."
    if len(stripped) < STICKY_MIN_CHARS:
        return False, f"Note is too short (min {STICKY_MIN_CHARS} characters)."
    if len(text) > STICKY_MAX_CHARS:
        return False, f"Note is too long (max {STICKY_MAX_CHARS} characters)."
    if _CUSTOM_EMOJI_RE.search(stripped):
        return False, "Custom emojis can’t go in the note text — use the emoji field for the corner sticker."
    # Handwriting fonts don't render emoji — block any unicode emoji in the body
    if emoji.emoji_list(stripped):
        return False, "Emoji can’t go in the note text (fonts don’t support them). Put one default emoji in the Corner Emoji field instead."
    lowered = stripped.lower()
    for bad in STICKY_BLOCKED:
        if bad in lowered:
            return False, "That note contains something that isn’t allowed."
    return True, ""


def _parse_corner_emoji(raw: str) -> tuple[str | None, str]:
    """
    Validate the corner emoji field.
    Must be a single default (unicode) emoji — not custom Discord emoji, not plain text.
    Returns (emoji_char, error_message).
    """
    stripped = (raw or "").strip()
    if not stripped:
        return None, "Add one default emoji for the corner (e.g. 🦆 or 🍓)."
    if _CUSTOM_EMOJI_RE.search(stripped):
        return None, "Custom server emojis can’t be used — paste a default emoji only (e.g. 🦆)."
    found = emoji.emoji_list(stripped)
    if not found:
        return None, "That doesn’t look like a default emoji. Paste one like 🦆 or 🍓."
    leftover = emoji.replace_emoji(stripped, replace="")
    leftover = "".join(ch for ch in leftover if ord(ch) not in (0xFE0F, 0x200D)).strip()
    if leftover:
        return None, "Only paste a single default emoji in the Corner Emoji field — no extra text."
    if len(found) > 1:
        return None, "Only one emoji for the corner, please."
    return found[0]["emoji"], ""


# Soft pastel fallbacks when user has no role color
STICKY_COLORS = [
    (255, 249, 196),
    (255, 224, 230),
    (220, 237, 255),
    (232, 245, 233),
    (255, 236, 210),
    (237, 231, 246),
    (255, 243, 224),
]

# Cute animal + fruit emojis for the corner
STICKY_EMOJIS = [
    "🦆", "🐸", "🦊", "🐰", "🐻", "🐼", "🐨", "🐯", "🦁", "🐮",
    "🐷", "🐵", "🐔", "🐧", "🐦", "🐤", "🦉", "🦇", "🐺", "🐗",
    "🐴", "🦄", "🐝", "🐛", "🦋", "🐌", "🐞", "🐜", "🐢", "🐍",
    "🦎", "🐙", "🦑", "🦐", "🦞", "🦀", "🐡", "🐠", "🐟", "🐬",
    "🐳", "🐋", "🦈", "🐊", "🐅", "🐆", "🦓", "🦍", "🐘", "🦛",
    "🦏", "🐪", "🦒", "🦘", "🦬", "🐄", "🐎", "🐖", "🐏", "🐑",
    "🦙", "🐐", "🦌", "🐕", "🐩", "🐈", "🦃", "🦚", "🦜", "🦢",
    "🦩", "🐇", "🦝", "🦨", "🦡", "🦫", "🦦", "🦥", "🐁", "🐀",
    "🐿", "🦔",
    "🍎", "🍐", "🍊", "🍋", "🍌", "🍉", "🍇", "🍓", "🫐", "🍈",
    "🍒", "🍑", "🥭", "🍍", "🥥", "🥝", "🍅", "🍆", "🥑", "🥦",
    "🥒", "🌶", "🌽", "🥕", "🫒", "🧄", "🧅", "🥔", "🥐", "🥯",
    "🍞", "🧀", "🥚", "🍳", "🥞", "🧇", "🥓", "🍗", "🌭", "🍔",
    "🍟", "🍕", "🥪", "🌮", "🌯", "🥗", "🍝", "🍜", "🍲", "🍛",
    "🍣", "🍱", "🥟", "🍤", "🍙", "🍚", "🍧", "🍨", "🍦", "🥧",
    "🧁", "🍰", "🎂", "🍮", "🍭", "🍬", "🍫", "🍿", "🍩", "🍪",
    "🌰", "🥜", "🍯", "☕", "🍵", "🧃", "🥤", "🧋", "🍺", "🍻",
    "🥂", "🍷", "🧊",
]


def _fade_color(rgb: tuple[int, int, int], amount: float = 0.68) -> tuple[int, int, int]:
    """Mix a color toward soft cream so handwriting stays readable."""
    target = (255, 252, 245)
    return tuple(
        int(c * (1 - amount) + t * amount)
        for c, t in zip(rgb, target)
    )


# In-memory cache so the same emoji isn't re-downloaded every sticky
_twemoji_cache: dict[str, bytes] = {}


def _emoji_to_twemoji_code(emoji_char: str) -> str:
    """Convert an emoji character to a Twemoji filename code (e.g. 1f986)."""
    # Drop variation selectors (U+FE0F) so Twemoji paths match
    cps = [f"{ord(c):x}" for c in emoji_char if ord(c) != 0xFE0F]
    return "-".join(cps)


def _render_emoji_sticker(emoji_char: str, size: int = 36) -> "Image.Image":
    """
    Render a corner emoji using Twemoji PNGs from a CDN.
    Works on Railway without bundling a color-emoji font.
    """
    code = _emoji_to_twemoji_code(emoji_char)
    try:
        if code not in _twemoji_cache:
            url = (
                "https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/"
                f"assets/72x72/{code}.png"
            )
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "crown-bot-sticky/1.0"},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                _twemoji_cache[code] = resp.read()

        sticker = Image.open(io.BytesIO(_twemoji_cache[code])).convert("RGBA")
        return sticker.resize((size, size), Image.Resampling.LANCZOS)
    except Exception as e:
        log.warning("Twemoji fetch failed for %s (%s): %s", emoji_char, code, e)

    # Soft fallback circle if CDN is unreachable
    fallback = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(fallback)
    d.ellipse([1, 1, size - 2, size - 2], fill=(255, 255, 255, 160))
    d.ellipse([4, 4, size - 5, size - 5], fill=(255, 200, 200, 200))
    return fallback


def create_sticky_note(
    text: str,
    author_name: str,
    user_color: tuple[int, int, int] | None = None,
    corner_emoji: str | None = None,
) -> io.BytesIO:
    """Generate a square pastel sticky-note (transparent PNG)."""
    width = height = 420

    if user_color and user_color != (0, 0, 0):
        bg_color = _fade_color(user_color, amount=0.68)
    else:
        bg_color = random.choice(STICKY_COLORS)

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    # Soft drop shadow
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.rounded_rectangle(
        [14, 16, width - 6, height - 6],
        radius=10,
        fill=(0, 0, 0, 50),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(5))
    img = Image.alpha_composite(img, shadow)

    # Main sticky body
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [8, 8, width - 14, height - 14],
        radius=8,
        fill=bg_color + (255,),
    )

    # Subtle top tape
    tape_color = tuple(max(0, c - 30) for c in bg_color) + (210,)
    draw.rectangle(
        [width // 2 - 42, 6, width // 2 + 42, 18],
        fill=tape_color,
    )

    # Corner emoji (user-picked, or random fallback)
    emoji_char = corner_emoji or random.choice(STICKY_EMOJIS)
    sticker = _render_emoji_sticker(emoji_char, size=38)
    pad = 26
    sx = width - 14 - pad - sticker.width
    sy = 10 + pad
    img.paste(sticker, (sx, sy), sticker)

    # Random handwriting font (bundled) — re-scan if none were found at import
    global STICKY_FONTS
    if not STICKY_FONTS:
        STICKY_FONTS = _resolve_sticky_fonts()
        if STICKY_FONTS:
            log.info("Sticky fonts found on retry: %s", [os.path.basename(p) for p, _ in STICKY_FONTS])
        else:
            log.error("Still no sticky fonts. Dirs: %s", _sticky_font_search_dirs())

    # Scale type size by message length — short notes read big, long notes stay readable
    char_count = len(text.strip())
    if char_count <= 20:
        size_scale = 1.55
        wrap_width = 14
    elif char_count <= 40:
        size_scale = 1.35
        wrap_width = 16
    elif char_count <= 70:
        size_scale = 1.15
        wrap_width = 18
    elif char_count <= 100:
        size_scale = 1.0
        wrap_width = 20
    else:
        size_scale = 0.88
        wrap_width = 22

    font = None
    name_font = None
    if STICKY_FONTS:
        font_path, base_size = random.choice(STICKY_FONTS)
        font_size = max(18, int(base_size * size_scale))
        try:
            font = ImageFont.truetype(font_path, font_size)
            name_font = ImageFont.truetype(font_path, max(16, int(font_size * 0.7)))
        except Exception as e:
            log.warning("Failed to load font %s: %s", font_path, e)

    if font is None:
        # Last resort — try any .ttf in search dirs
        for d in _sticky_font_search_dirs():
            if not os.path.isdir(d):
                continue
            for fname in os.listdir(d):
                if not fname.lower().endswith(".ttf"):
                    continue
                try:
                    p = os.path.join(d, fname)
                    font_size = max(18, int(28 * size_scale))
                    font = ImageFont.truetype(p, font_size)
                    name_font = ImageFont.truetype(p, max(16, int(font_size * 0.7)))
                    log.info("Using discovered font: %s", p)
                    break
                except Exception:
                    continue
            if font is not None:
                break

    if font is None:
        log.error("Using Pillow default font — handwriting fonts missing from deploy")
        font = ImageFont.load_default()
        name_font = font

    wrapped = textwrap.fill(text.strip(), width=wrap_width)
    # Sanitize display name: strip custom emoji codes and unpaired surrogates
    clean_name = _CUSTOM_EMOJI_RE.sub("", author_name)
    clean_name = "".join(ch for ch in clean_name if ch.isprintable() or ch.isspace()).strip()
    if not clean_name:
        clean_name = "anon"
    if len(clean_name) > 24:
        clean_name = clean_name[:22] + "…"
    signature = f"— {clean_name}"

    # Text layer (slight independent tilt)
    text_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    td = ImageDraw.Draw(text_layer)

    # Measure text block for vertical centering in the upper-middle area
    body_bbox = td.multiline_textbbox((0, 0), wrapped, font=font, spacing=10)
    body_w = body_bbox[2] - body_bbox[0]
    body_h = body_bbox[3] - body_bbox[1]

    # Leave room for emoji on the right; center text block left-of-center
    max_text_right = sx - 16
    text_x = max(28, (max_text_right - body_w) // 2)
    # Vertically: start in the upper half so it doesn't look stuck at the top
    text_y = max(50, min(90, (height - body_h) // 3))

    td.multiline_text(
        (text_x, text_y),
        wrapped,
        font=font,
        fill=(40, 40, 40, 255),
        spacing=10,
    )

    # Signature centered under the body — reads as part of the quote
    body_bbox2 = td.multiline_textbbox((text_x, text_y), wrapped, font=font, spacing=10)
    sig_bbox = td.textbbox((0, 0), signature, font=name_font)
    sig_w = sig_bbox[2] - sig_bbox[0]
    # A little more space below the note so it feels attached, not floating
    sig_y = body_bbox2[3] + 28
    if sig_y + 28 > height - 24:
        sig_y = height - 52
    # Center under the text block (not the whole card)
    body_center_x = (body_bbox2[0] + body_bbox2[2]) // 2
    sig_x = body_center_x - sig_w // 2
    # Keep a little margin from the edges
    sig_x = max(24, min(sig_x, width - 24 - sig_w))
    td.text(
        (sig_x, sig_y),
        signature,
        font=name_font,
        fill=(85, 85, 85, 255),
    )

    text_angle = random.uniform(-1.6, 1.6)
    text_layer = text_layer.rotate(
        text_angle, resample=Image.BICUBIC, expand=False, center=(width // 2, height // 2)
    )
    img = Image.alpha_composite(img, text_layer)

    # Whole-note tilt
    angle = random.uniform(-3.2, 3.2)
    img = img.rotate(angle, resample=Image.BICUBIC, expand=True)

    buffer = io.BytesIO()
    img.save(buffer, format="PNG", optimize=True)
    buffer.seek(0)
    return buffer


@tree.command(name="sticky", description="Leave a little sticky note for the pond. Costs 1 sticky.")
async def sticky(interaction: discord.Interaction):
    """Open a form to write a sticky note. Costs 1 sticky on confirm."""
    if interaction.guild is None:
        await interaction.response.send_message(
            "❌ Sticky notes can only be used in a server.", ephemeral=True
        )
        return

    guild_id = interaction.guild.id
    user_id = interaction.user.id

    settings = await get_guild_settings(guild_id)
    webhook_url = settings.get("sticky_webhook_url")
    if not webhook_url:
        await interaction.response.send_message(
            "❌ No sticky webhook is set yet.\n"
            "-# An admin needs to set one in `/settings` → **Sticky Webhook**.",
            ephemeral=True,
        )
        return

    balance = await get_sticky_balance(guild_id, user_id)
    if balance < 1:
        await interaction.response.send_message(
            "❌ You don’t have any stickies left.\n"
            "-# Win the daily crown to earn **+2** stickies.",
            ephemeral=True,
        )
        return

    await interaction.response.send_modal(StickyNoteModal(guild_id, user_id, webhook_url))


class StickyNoteModal(discord.ui.Modal, title="Write a Sticky Note"):
    note_input = discord.ui.TextInput(
        label="Your note",
        placeholder="No emoji in this box — text only (4–120 characters)",
        style=discord.TextStyle.paragraph,
        min_length=STICKY_MIN_CHARS,
        max_length=STICKY_MAX_CHARS,
        required=True,
    )
    emoji_input = discord.ui.TextInput(
        label="Corner emoji",
        placeholder="Paste one default emoji only (e.g. 🦆 or 🍓)",
        style=discord.TextStyle.short,
        max_length=32,
        required=True,
    )

    def __init__(self, guild_id: int, user_id: int, webhook_url: str):
        super().__init__()
        self.guild_id = guild_id
        self.user_id = user_id
        self.webhook_url = webhook_url

    async def on_submit(self, interaction: discord.Interaction):
        note = str(self.note_input)
        corner_raw = str(self.emoji_input)

        ok, reason = _sticky_is_clean(note)
        if not ok:
            await interaction.response.send_message(f"❌ {reason}", ephemeral=True)
            return

        corner, err = _parse_corner_emoji(corner_raw)
        if not corner:
            await interaction.response.send_message(f"❌ {err}", ephemeral=True)
            return

        # Confirm step — no sticky spent until they agree
        preview = note.strip()
        if len(preview) > 200:
            preview = preview[:197] + "…"

        view = StickyConfirmView(
            guild_id=self.guild_id,
            user_id=self.user_id,
            webhook_url=self.webhook_url,
            note=note.strip(),
            corner_emoji=corner,
        )
        await interaction.response.send_message(
            f"**Preview your sticky** (costs **1** sticky if you post)\n\n"
            f"{corner}  {preview}\n\n"
            f"-# Look good? Confirm to post, or cancel to keep your sticky.",
            view=view,
            ephemeral=True,
        )


class StickyConfirmView(discord.ui.View):
    def __init__(
        self,
        guild_id: int,
        user_id: int,
        webhook_url: str,
        note: str,
        corner_emoji: str,
    ):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        self.user_id = user_id
        self.webhook_url = webhook_url
        self.note = note
        self.corner_emoji = corner_emoji
        self._used = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "❌ This confirmation isn’t for you.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Post sticky", style=discord.ButtonStyle.success, emoji="✅")
    async def confirm_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._used:
            await interaction.response.send_message("❌ Already handled.", ephemeral=True)
            return
        self._used = True
        for child in self.children:
            child.disabled = True

        # Re-check balance at confirm time
        balance = await get_sticky_balance(self.guild_id, self.user_id)
        if balance < 1:
            await interaction.response.edit_message(
                content="❌ You don’t have any stickies left anymore.",
                view=self,
            )
            return

        spent = await spend_sticky(self.guild_id, self.user_id)
        if not spent:
            await interaction.response.edit_message(
                content="❌ You don’t have any stickies left.",
                view=self,
            )
            return

        try:
            display_name = interaction.user.display_name
            if len(display_name) > 24:
                display_name = display_name[:22] + "…"

            user_color = None
            if isinstance(interaction.user, discord.Member):
                c = interaction.user.color
                if c and c.value != 0:
                    user_color = c.to_rgb()

            image_buffer = create_sticky_note(
                self.note,
                display_name,
                user_color=user_color,
                corner_emoji=self.corner_emoji,
            )
        except Exception as e:
            log.error("Failed to generate sticky note: %s", e)
            await add_stickies(self.guild_id, self.user_id, 1)
            await interaction.response.edit_message(
                content="❌ Something went wrong making your sticky note. Your sticky was refunded.",
                view=self,
            )
            return

        file = discord.File(image_buffer, filename="sticky.png")
        try:
            import aiohttp
            async with aiohttp.ClientSession() as session:
                webhook = discord.Webhook.from_url(self.webhook_url, session=session)
                await webhook.send(file=file, wait=True)
        except Exception as e:
            log.error("Failed to post sticky via webhook: %s", e)
            await add_stickies(self.guild_id, self.user_id, 1)
            await interaction.response.edit_message(
                content=(
                    "❌ Couldn’t post via the sticky webhook. Your sticky was refunded.\n"
                    "-# Check that the webhook URL is still valid in `/settings`."
                ),
                view=self,
            )
            return

        remaining = await get_sticky_balance(self.guild_id, self.user_id)
        remaining_display = format_sticky_count(remaining)
        await interaction.response.edit_message(
            content=(
                f"✅ Sticky posted!\n"
                f"-# 📝 Stickies left: **{remaining_display}**"
            ),
            view=self,
        )

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary, emoji="✖️")
    async def cancel_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self._used:
            await interaction.response.send_message("❌ Already handled.", ephemeral=True)
            return
        self._used = True
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(
            content="❎ Cancelled — no sticky was spent.",
            view=self,
        )

    async def on_timeout(self):
        self._used = True
        for child in self.children:
            child.disabled = True


# -----------------------------------------
# GRACEFUL SHUTDOWN
# -----------------------------------------

async def close_db():
    global pool
    if pool:
        await pool.close()
        pool = None


@bot.event
async def on_disconnect():
    await close_db()


# -----------------------------------------
# RUN THE BOT
# -----------------------------------------

TOKEN = os.getenv("DISCORD_TOKEN")

if not TOKEN:
    log.error("ERROR: DISCORD_TOKEN environment variable not set.")
else:
    bot.run(TOKEN)
