"""Owner-only GitHub release announcements, delivered as plain Discord messages."""
import asyncio
import os
import re
import time
import uuid
from urllib.parse import urlsplit

import discord
import requests
from discord import app_commands
from discord.ext import commands

RELEASE_API = "https://api.github.com/repos/digravinaloris/Nexus/releases/latest"
POLL_SECONDS = 600
STATE_ID = "github_release_announcements"
MAX_DISCORD_MESSAGE_LENGTH = 2000


class GitHubRateLimitError(RuntimeError):
    """Raised when GitHub refuses release lookups because the API quota is exhausted."""


def fetch_latest_release():
    """Fetch the latest published, non-draft, non-prerelease GitHub release."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Nexus-Discord-Bot",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    # Authenticated requests have a much higher GitHub API quota than requests
    # made from a shared hosting IP. The token is optional for local installs.
    token = os.environ.get("GITHUB_TOKEN", "").strip() or os.environ.get("GH_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    response = requests.get(RELEASE_API, headers=headers, timeout=10)
    if response.status_code == 404:
        return None
    if response.status_code in {403, 429}:
        response_headers = getattr(response, "headers", {}) or {}
        remaining = str(response_headers.get("X-RateLimit-Remaining", ""))
        message = "GitHub API rate limit exceeded" if response.status_code == 429 or remaining == "0" else "GitHub refused the release lookup (HTTP 403)"
        reset = response_headers.get("X-RateLimit-Reset")
        try:
            reset_at = int(reset)
        except (TypeError, ValueError):
            reset_at = 0
        if reset_at > int(time.time()):
            wait_minutes = max(1, (reset_at - int(time.time()) + 59) // 60)
            message += f". Try again in about {wait_minutes} minute(s)"
        if not token:
            message += ". Configure GITHUB_TOKEN on the bot host to use the authenticated API quota"
        raise GitHubRateLimitError(message)
    response.raise_for_status()
    release = response.json()
    if not isinstance(release, dict):
        raise ValueError("GitHub returned an invalid release response.")
    if release.get("draft") or release.get("prerelease"):
        return None
    if any(key not in release for key in ("id", "tag_name", "html_url")):
        raise ValueError("GitHub release is missing required fields.")

    release_id = release.get("id")
    tag = release.get("tag_name")
    if (
        isinstance(release_id, bool)
        or not isinstance(release_id, int)
        or release_id <= 0
        or not isinstance(tag, str)
        or not tag.strip()
        or len(tag) > 255
    ):
        raise ValueError("GitHub release metadata is invalid.")

    url = release.get("html_url")
    if not isinstance(url, str) or len(url) > 500:
        raise ValueError("GitHub release URL is invalid.")
    try:
        parsed_url = urlsplit(url)
        parsed_port = parsed_url.port
    except ValueError as exc:
        raise ValueError("GitHub release URL is invalid.") from exc
    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname != "github.com"
        or parsed_url.username is not None
        or parsed_url.password is not None
        or parsed_port not in (None, 443)
        or parsed_url.query
        or parsed_url.fragment
        or not re.fullmatch(r"/digravinaloris/Nexus/releases/(?:tag/)?[^/]+", parsed_url.path)
    ):
        raise ValueError("GitHub release URL is invalid.")
    return release


def build_release_message(release):
    """Format release details as a bounded plain-text message (no Discord embed)."""
    tag = str(release["tag_name"]).strip()[:100]
    name = str(release.get("name") or tag).strip()[:160] or tag
    body = str(release.get("body") or "").strip() or "No release notes provided."
    url = str(release["html_url"]).strip()

    prefix = f"📢 New Nexus release!\n{name}\nVersion: {tag}\n\n"
    suffix = f"\n\n{url}"
    body_limit = max(0, MAX_DISCORD_MESSAGE_LENGTH - len(prefix) - len(suffix))
    if len(body) > body_limit and body_limit >= 3:
        body = body[:body_limit - 3].rstrip() + "..."
    else:
        body = body[:body_limit]
    return prefix + body + suffix


class GitHubUpdates(commands.Cog):
    updates = app_commands.Group(
        name="updates",
        description="Manage automatic GitHub release announcements (Nexus owner only)",
    )

    def __init__(self, bot):
        self.bot = bot
        self.task = None

    def state(self):
        return self.bot.db["bot_state"]

    async def owner_and_home_server(self, interaction):
        if interaction.guild is None or interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                "❌ This command is restricted to the bot owner, who must also own this server.",
                ephemeral=True,
            )
            return False
        if not await self.bot.is_owner(interaction.user):
            await interaction.response.send_message(
                "❌ This command is restricted to the bot owner.",
                ephemeral=True,
            )
            return False
        return True

    async def post_release(self, guild_id, channel_id, release, *, force=False):
        guild = self.bot.get_guild(int(guild_id))
        channel = guild.get_channel(int(channel_id)) if guild else None
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(int(channel_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return "channel_unavailable"
        if (
            not isinstance(channel, discord.TextChannel)
            or channel.guild.id != int(guild_id)
        ):
            return "channel_unavailable"

        # Normal sends and explicit recovery use separate atomic claims. A recovery
        # token can be acquired only once for a stuck pending release, preventing
        # two concurrent /resend calls from publishing duplicates.
        release_id = str(release["id"])
        claim_token = uuid.uuid4().hex
        recovery_token = None

        if force:
            recovery_token = uuid.uuid4().hex
            recovery = self.state().update_one(
                {
                    "_id": STATE_ID,
                    "guild_id": str(guild_id),
                    "pending_release_id": release_id,
                    "pending_recovery_token": {"$exists": False},
                },
                {"$set": {"pending_recovery_token": recovery_token}},
            )
            if getattr(recovery, "matched_count", 0) != 1:
                # No matching stuck claim: a force resend may still create a fresh
                # announcement, but it must never replace a different pending one.
                claim_query = {
                    "_id": STATE_ID,
                    "guild_id": str(guild_id),
                    "pending_release_id": {"$in": [None, ""]},
                }
                claim = self.state().update_one(
                    claim_query,
                    {
                        "$set": {
                            "pending_release_id": release_id,
                            "pending_claim_token": claim_token,
                        },
                        "$unset": {"pending_recovery_token": ""},
                    },
                )
                if getattr(claim, "matched_count", 0) != 1:
                    return "already_pending"
            else:
                claim_token = None
        else:
            claim_query = {
                "_id": STATE_ID,
                "guild_id": str(guild_id),
                "pending_release_id": {"$in": [None, ""]},
                "last_release_id": {"$ne": release_id},
            }
            claim = self.state().update_one(
                claim_query,
                {
                    "$set": {
                        "pending_release_id": release_id,
                        "pending_claim_token": claim_token,
                    },
                    "$unset": {"pending_recovery_token": ""},
                },
            )
            if getattr(claim, "matched_count", 0) != 1:
                current = self.state().find_one({"_id": STATE_ID, "guild_id": str(guild_id)}) or {}
                if str(current.get("last_release_id", "")) == release_id:
                    return "already_announced"
                return "already_pending"

        try:
            await channel.send(
                content=build_release_message(release),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception:
            # Discord may have accepted the message even if its response was lost.
            # Keep the claim. An owner-confirmed recovery is a one-shot operation
            # because it carries an independent atomic recovery token.
            raise

        completion_query = {
            "_id": STATE_ID,
            "guild_id": str(guild_id),
            "pending_release_id": release_id,
        }
        if recovery_token is not None:
            completion_query["pending_recovery_token"] = recovery_token
        else:
            completion_query["pending_claim_token"] = claim_token
        result = self.state().update_one(
            completion_query,
            {
                "$set": {
                    "last_release_id": release_id,
                    "last_release_tag": release["tag_name"],
                    "last_release_published_at": release.get("published_at"),
                    "last_announcement_confirmed": True,
                },
                "$unset": {
                    "pending_release_id": "",
                    "pending_claim_token": "",
                    "pending_recovery_token": "",
                },
            },
        )
        if getattr(result, "matched_count", 0) != 1:
            # Discord accepted the message, but durable confirmation failed.
            # Keep the claim so retries cannot announce the release as new.
            raise RuntimeError("release announcement state could not be confirmed")
        return "sent"

    async def poll_once(self):
        state = self.state().find_one({"_id": STATE_ID})
        if not state:
            return
        release = await asyncio.to_thread(fetch_latest_release)
        if not release:
            return
        release_id = str(release["id"])
        if release_id == str(state.get("last_release_id", "")):
            return
        # The release current at setup is a baseline, not an announcement.
        # Polling waits for a newer release; /updates check can still send it on demand.
        if release_id == str(state.get("configured_release_id", "")):
            return
        await self.post_release(state["guild_id"], state["channel_id"], release)

    async def handle_webhook_release(self, release):
        state = self.state().find_one({"_id": STATE_ID})
        if not state:
            return False
        if str(release.get("id", "")) == str(state.get("last_release_id", "")):
            return False
        return await self.post_release(state["guild_id"], state["channel_id"], release) == "sent"

    async def scheduler(self):
        await self.bot.wait_until_ready()
        # discord.py can release wait_until_ready before the on_ready callback
        # finishes. MongoDB is initialized inside on_ready, so wait for the
        # database handle before the first poll instead of logging a startup
        # AttributeError and delaying the first check by a full poll interval.
        while not self.bot.is_closed() and getattr(self.bot, "db", None) is None:
            await asyncio.sleep(0.1)
        while not self.bot.is_closed():
            try:
                await self.poll_once()
            except Exception as exc:
                # HTTP/client exceptions can include request URLs and response details.
                print(f"[GITHUB UPDATES] Poll failed ({type(exc).__name__})", flush=True)
            await asyncio.sleep(POLL_SECONDS)

    @updates.command(name="channel", description="Set the channel for automatic Nexus release announcements")
    async def set_channel(self, interaction: discord.Interaction, channel: discord.TextChannel):
        if not await self.owner_and_home_server(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            release = await asyncio.to_thread(fetch_latest_release)
        except GitHubRateLimitError as exc:
            await interaction.followup.send(f"⚠️ {exc}", ephemeral=True)
            return
        except Exception:
            await interaction.followup.send("❌ GitHub is temporarily unavailable. Please try again later.", ephemeral=True)
            return
        if not release:
            await interaction.followup.send("❌ No published GitHub release was found.", ephemeral=True)
            return
        existing = self.state().find_one({"_id": STATE_ID, "guild_id": str(interaction.guild_id)})
        self.state().update_one(
            {"_id": STATE_ID},
            {"$set": {
                "guild_id": str(interaction.guild_id),
                "channel_id": str(channel.id),
                "configured_release_id": str(release["id"]),
                # Older versions stored the setup baseline as if it had been sent.
                # Clear that false positive unless a successful send was confirmed.
                "last_release_id": (
                    str(existing.get("last_release_id", ""))
                    if existing and existing.get("last_announcement_confirmed")
                    else ""
                ),
                "last_release_tag": (
                    existing.get("last_release_tag", "Not yet announced")
                    if existing and existing.get("last_announcement_confirmed")
                    else "Not yet announced"
                ),
                "last_announcement_confirmed": bool(
                    existing and existing.get("last_announcement_confirmed")
                ),
            }},
            upsert=True,
        )
        await interaction.followup.send(
            f"✅ GitHub updates are now configured in {channel.mention}. I'll announce future releases automatically.",
            ephemeral=True,
        )

    @updates.command(name="check", description="Fetch and publish the latest GitHub release now")
    async def check_now(self, interaction: discord.Interaction):
        if not await self.owner_and_home_server(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        state = self.state().find_one({"_id": STATE_ID, "guild_id": str(interaction.guild_id)})
        if not state:
            await interaction.followup.send("❌ Configure a channel first with /updates channel.", ephemeral=True)
            return
        try:
            release = await asyncio.to_thread(fetch_latest_release)
            if not release:
                await interaction.followup.send("❌ No published GitHub release was found.", ephemeral=True)
                return
            result = await self.post_release(state["guild_id"], state["channel_id"], release)
        except GitHubRateLimitError as exc:
            await interaction.followup.send(f"⚠️ {exc}", ephemeral=True)
            return
        except discord.Forbidden:
            await interaction.followup.send(
                "❌ I can access the channel, but Discord denied permission to send messages. Check View Channel and Send Messages.",
                ephemeral=True,
            )
            return
        except discord.NotFound:
            await interaction.followup.send("❌ The configured channel no longer exists.", ephemeral=True)
            return
        except discord.HTTPException:
            await interaction.followup.send("❌ Discord rejected the announcement. Check the channel permissions and try again.", ephemeral=True)
            return
        except Exception:
            await interaction.followup.send("❌ GitHub is temporarily unavailable. Please try again later.", ephemeral=True)
            return
        messages = {
            "sent": "✅ Latest release published.",
            "already_announced": "ℹ️ This release is already marked as announced, so I did not send a duplicate.",
            "already_pending": "ℹ️ An announcement for this release is already in progress. Try again shortly.",
            "channel_unavailable": "❌ The configured channel is unavailable. Check that it still exists and that I can view it.",
        }
        await interaction.followup.send(messages.get(result, "❌ The announcement could not be completed."), ephemeral=True)

    @app_commands.command(name="resend", description="Force-resend the latest GitHub release announcement")
    async def resend_latest(self, interaction: discord.Interaction, confirm: bool = False):
        if not await self.owner_and_home_server(interaction):
            return
        if not confirm:
            await interaction.response.send_message(
                "⚠️ This will post the latest release again, even if it was already announced. "
                "Run /resend with confirm: True to continue.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        state = self.state().find_one({"_id": STATE_ID, "guild_id": str(interaction.guild_id)})
        if not state:
            await interaction.followup.send("❌ Configure a channel first with /updates channel.", ephemeral=True)
            return
        try:
            release = await asyncio.to_thread(fetch_latest_release)
            if not release:
                await interaction.followup.send("❌ No published GitHub release was found.", ephemeral=True)
                return
            result = await self.post_release(
                state["guild_id"], state["channel_id"], release, force=True
            )
        except GitHubRateLimitError as exc:
            await interaction.followup.send(f"⚠️ {exc}", ephemeral=True)
            return
        except discord.Forbidden:
            await interaction.followup.send(
                "❌ Discord denied permission to send messages. Check View Channel and Send Messages.",
                ephemeral=True,
            )
            return
        except discord.NotFound:
            await interaction.followup.send("❌ The configured channel no longer exists.", ephemeral=True)
            return
        except discord.HTTPException:
            await interaction.followup.send("❌ Discord rejected the announcement. Check channel permissions and try again.", ephemeral=True)
            return
        except Exception:
            await interaction.followup.send("❌ GitHub is temporarily unavailable. Please try again later.", ephemeral=True)
            return
        messages = {
            "sent": "✅ Latest release resent successfully.",
            "already_pending": "ℹ️ An announcement for this release is already in progress. Try again shortly.",
            "channel_unavailable": "❌ The configured channel is unavailable. Check that it still exists and that I can view it.",
            "already_announced": "ℹ️ This release is already announced.",
        }
        await interaction.followup.send(messages.get(result, "❌ The announcement could not be completed."), ephemeral=True)

    @updates.command(name="status", description="Show the automatic GitHub announcement configuration")
    async def status(self, interaction: discord.Interaction):
        if not await self.owner_and_home_server(interaction):
            return
        state = self.state().find_one({"_id": STATE_ID, "guild_id": str(interaction.guild_id)})
        if not state:
            await interaction.response.send_message("GitHub release announcements are not configured.", ephemeral=True)
            return
        channel = interaction.guild.get_channel(int(state["channel_id"]))
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(int(state["channel_id"]))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                channel = None
        if (
            not isinstance(channel, discord.TextChannel)
            or channel.guild.id != int(state["guild_id"])
        ):
            channel_label = "configured channel is missing or inaccessible"
        else:
            channel_label = channel.mention
        await interaction.response.send_message(
            f"📡 GitHub announcements: {channel_label}\n"
            f"Last announced release: **{state.get('last_release_tag', 'Not yet recorded')}**",
            ephemeral=True,
        )

    @updates.command(name="disable", description="Disable automatic GitHub release announcements")
    async def disable(self, interaction: discord.Interaction):
        if not await self.owner_and_home_server(interaction):
            return
        self.state().delete_one({"_id": STATE_ID, "guild_id": str(interaction.guild_id)})
        await interaction.response.send_message("✅ Automatic GitHub announcements disabled.", ephemeral=True)

    async def cog_load(self):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.scheduler(), name="github-release-announcements")

    async def cog_unload(self):
        if self.task:
            self.task.cancel()


async def setup(bot):
    await bot.add_cog(GitHubUpdates(bot))
