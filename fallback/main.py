"""Minimal emergency Nexus bot + health/error web page.

This entrypoint is intentionally standalone and does not import the full app.
Configure it with environment variables; see fallback/README.md.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from collections import OrderedDict, deque
from threading import Thread

import discord
from discord.ext import commands
from flask import Flask, jsonify, render_template_string
from waitress import serve

INVITE_RE = re.compile(r"(?:discord\.gg/|discord(?:app)?\.com/invite/)", re.IGNORECASE)
SPAM_LIMIT = 6
SPAM_WINDOW = 8
MAX_TRACKED_MESSAGES_PER_USER = 100


def _is_repeated_message(history, content, now):
    """Track normalized content and flag only repeated messages in the window."""
    normalized = " ".join(content.casefold().split())
    while history and now - history[0][0] > SPAM_WINDOW:
        history.popleft()
    if not normalized:
        return False
    # Keep a bounded digest instead of attacker-controlled message text.
    fingerprint = hashlib.sha256(normalized.encode("utf-8")).digest()
    previous_matches = sum(1 for _, previous in history if previous == fingerprint)
    history.append((now, fingerprint))
    while len(history) > MAX_TRACKED_MESSAGES_PER_USER:
        history.popleft()
    return previous_matches + 1 >= SPAM_LIMIT

ERROR_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nexus — Service unavailable</title>
<style>
:root{color-scheme:dark;font-family:Inter,ui-sans-serif,system-ui,sans-serif;background:#05070b;color:#e8edf7}
*{box-sizing:border-box}body{min-height:100vh;margin:0;display:grid;place-items:center;padding:24px}
main{width:min(560px,100%);padding:36px;border:1px solid #1e293b;border-radius:20px;background:#0b1019}
.mark{color:#60a5fa;font-size:13px;font-weight:700;letter-spacing:.18em;text-transform:uppercase}
h1{margin:18px 0 10px;font-size:clamp(28px,6vw,42px)}p{color:#9aa8bd;line-height:1.7}
a{display:inline-block;margin-top:16px;color:#93c5fd;text-decoration:none}a:hover{text-decoration:underline}
</style></head><body><main><div class="mark">Nexus fallback</div>
<h1>Service temporarily unavailable</h1>
<p>The main Nexus service is currently unavailable. The essential bot functions may still be running.</p>
<a href="/">Check service health →</a></main></body></html>"""


def create_web_app():
    app = Flask(__name__)

    @app.get("/")
    @app.get("/healthz")
    def health():
        return jsonify({"service": "nexus-fallback", "status": "ok"})

    @app.get("/error")
    def error_page():
        return render_template_string(ERROR_PAGE), 503

    @app.errorhandler(404)
    def not_found(_error):
        return render_template_string(ERROR_PAGE), 404

    @app.errorhandler(500)
    def server_error(_error):
        return render_template_string(ERROR_PAGE), 500

    return app


_ROLE_CHANGE_BLOCKED_PERMISSIONS = (
    "administrator", "manage_guild", "manage_roles", "manage_channels",
    "manage_webhooks", "manage_messages", "manage_threads", "manage_nicknames",
    "manage_emojis_and_stickers", "manage_events", "view_audit_log",
    "manage_guild_expressions", "manage_soundboard", "ban_members", "kick_members",
    "moderate_members", "mention_everyone",
)


def _can_manage_role(actor, guild, member, role, *, allow_privileged=False):
    """Apply invoker/bot hierarchy and restrict privileged role grants."""
    owner_id = getattr(guild, "owner_id", None)
    is_owner = actor.id == owner_id
    bot_member = getattr(guild, "me", None)
    if bot_member is None or getattr(role, "managed", False):
        return False
    is_default = getattr(role, "is_default", None)
    if callable(is_default) and is_default():
        return False
    if role >= bot_member.top_role:
        return False
    if not is_owner and role >= actor.top_role:
        return False
    if member.id == owner_id:
        return False
    if not is_owner and member.id != actor.id and member.top_role >= actor.top_role:
        return False
    if not is_owner and not allow_privileged:
        permissions = getattr(role, "permissions", None)
        if any(getattr(permissions, permission, False) for permission in _ROLE_CHANGE_BLOCKED_PERMISSIONS):
            return False
    return True


def _can_moderate_member(actor, guild, member):
    """Prevent bot-mediated moderation of owners or higher/equal-ranked members."""
    if member.id == getattr(guild, "owner_id", None):
        return False
    bot_member = getattr(guild, "me", None)
    if bot_member is None or member.top_role >= bot_member.top_role:
        return False
    if actor.id != getattr(guild, "owner_id", None) and member.top_role >= actor.top_role:
        return False
    return True



_AUTOROLE_BLOCKED_PERMISSIONS = _ROLE_CHANGE_BLOCKED_PERMISSIONS


def _is_safe_autorole(role, bot_member):
    """Never auto-assign managed, default, privileged, or bot-inaccessible roles."""
    if role is None or bot_member is None or getattr(role, "managed", False):
        return False
    is_default = getattr(role, "is_default", None)
    if callable(is_default) and is_default():
        return False
    bot_top_role = getattr(bot_member, "top_role", None)
    if bot_top_role is None or role >= bot_top_role:
        return False
    permissions = getattr(role, "permissions", None)
    return not any(
        getattr(permissions, permission, False)
        for permission in _AUTOROLE_BLOCKED_PERMISSIONS
    )


def create_bot():
    intents = discord.Intents.default()
    intents.guilds = True
    intents.members = True
    intents.messages = True
    intents.message_content = True
    bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
    recent_messages = OrderedDict()
    max_tracked_users = 5_000

    async def send_log(guild, text):
        raw_channel_id = os.getenv("JOIN_LEAVE_CHANNEL_ID", "")
        if not raw_channel_id.isdigit():
            return
        channel = guild.get_channel(int(raw_channel_id))
        if channel is not None:
            try:
                await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass

    @bot.event
    async def on_ready():
        print(f"Nexus fallback connected as {bot.user}")

    @bot.event
    async def on_member_join(member):
        raw_role_id = os.getenv("AUTOROLE_ID", "")
        if raw_role_id.isdigit():
            role = member.guild.get_role(int(raw_role_id))
            if _is_safe_autorole(role, member.guild.me):
                try:
                    await member.add_roles(role, reason="Nexus fallback autorole")
                except discord.HTTPException:
                    pass
        await send_log(member.guild, f"↗ {member} joined ({member.id})")

    @bot.event
    async def on_member_remove(member):
        await send_log(member.guild, f"↙ {member} left ({member.id})")

    @bot.event
    async def on_message(message):
        if message.author.bot or message.guild is None:
            return
        if message.author.guild_permissions.manage_messages:
            await bot.process_commands(message)
            return
        content = message.content or ""
        now = time.monotonic()
        key = (message.guild.id, message.author.id)
        history = recent_messages.setdefault(key, deque())
        recent_messages.move_to_end(key)
        while len(recent_messages) > max_tracked_users:
            recent_messages.popitem(last=False)
        reason = None
        if INVITE_RE.search(content):
            reason = "Discord invite links are disabled by basic AutoMod."
        elif _is_repeated_message(history, content, now):
            reason = "Repeated-message spam detected by basic AutoMod."
            history.clear()
        if reason:
            try:
                await message.delete()
                await message.channel.send(reason, delete_after=5, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass
            return
        await bot.process_commands(message)

    @bot.command(name="addrole")
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def add_role(ctx, member: discord.Member, *, role: discord.Role):
        if not _can_manage_role(ctx.author, ctx.guild, member, role):
            await ctx.reply("You or I cannot manage that role or member because of its permissions or hierarchy.", mention_author=False)
            return
        await member.add_roles(role, reason=f"Requested by {ctx.author}")
        await ctx.reply(f"Added **{role.name}** to **{member}**.", mention_author=False)

    @bot.command(name="removerole")
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def remove_role(ctx, member: discord.Member, *, role: discord.Role):
        if not _can_manage_role(ctx.author, ctx.guild, member, role, allow_privileged=True):
            await ctx.reply("You or I cannot manage that role or member because of its permissions or hierarchy.", mention_author=False)
            return
        await member.remove_roles(role, reason=f"Requested by {ctx.author}")
        await ctx.reply(f"Removed **{role.name}** from **{member}**.", mention_author=False)

    @bot.command(name="kick")
    @commands.guild_only()
    @commands.has_permissions(kick_members=True)
    async def kick_member(ctx, member: discord.Member, *, reason="No reason provided"):
        if not _can_moderate_member(ctx.author, ctx.guild, member):
            await ctx.reply("You or I cannot kick a member at or above the applicable role hierarchy.", mention_author=False)
            return
        await member.kick(reason=f"{ctx.author}: {reason[:400]}")
        await ctx.reply(f"Kicked **{member}**.", mention_author=False)

    @bot.command(name="ban")
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    async def ban_member(ctx, member: discord.Member, *, reason="No reason provided"):
        if not _can_moderate_member(ctx.author, ctx.guild, member):
            await ctx.reply("You or I cannot ban a member at or above the applicable role hierarchy.", mention_author=False)
            return
        await member.ban(reason=f"{ctx.author}: {reason[:400]}", delete_message_seconds=0)
        await ctx.reply(f"Banned **{member}**.", mention_author=False)

    @bot.event
    async def on_command_error(ctx, error):
        if isinstance(error, commands.CommandNotFound):
            return
        if isinstance(error, commands.MissingPermissions):
            message = "You do not have permission to use this command."
        elif isinstance(error, commands.BotMissingPermissions):
            message = "I am missing the required Discord permissions."
        elif isinstance(error, commands.MissingRequiredArgument):
            message = "Missing argument. Check the command syntax."
        elif isinstance(error, commands.MemberNotFound):
            message = "Member not found."
        elif isinstance(error, commands.RoleNotFound):
            message = "Role not found."
        else:
            message = "The command failed. Check bot permissions and role hierarchy."
        try:
            await ctx.reply(message, mention_author=False)
        except discord.HTTPException:
            pass

    return bot


def main():
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        raise RuntimeError("DISCORD_TOKEN is required")
    app = create_web_app()
    port = int(os.getenv("PORT", "10000"))
    Thread(
        target=lambda: serve(
            app,
            host="0.0.0.0",
            port=port,
            threads=4,
            connection_limit=32,
            channel_timeout=10,
            cleanup_interval=10,
        ),
        daemon=True,
    ).start()
    create_bot().run(token)


if __name__ == "__main__":
    main()
