import asyncio
import json
import logging
import os
import re
import sys
from getpass import getpass
from pathlib import Path

import discord
from dotenv import dotenv_values, load_dotenv

log = logging.getLogger("cleaner")

ENV_FILE = Path(__file__).with_name(".env")
CHECKPOINT_FILE = Path(__file__).with_name("scan-checkpoints.json")
SAVE_EVERY = 100
HELP = (
    "`test` counts the matching messages, `clean` deletes them and keeps watching, "
    "`stop` stops. Mention me with one of those."
)


PERMISSIONS = discord.Permissions(
    view_channel=True, send_messages=True, read_message_history=True, manage_messages=True
)


def words_to_regex(text):
    words = [re.escape(word.strip()) for word in text.split(",") if word.strip()]
    # like \b, but it also works for words that start or end with a symbol
    return rf"(?<!\w)(?:{'|'.join(words)})(?!\w)" if words else ""


def setup():
    """First run: ask for the token and the words, then write .env."""
    print("No .env yet, two questions first.\n")
    token = getpass("Bot token (hidden while you paste): ").strip()
    text = input("Words to delete, separated by commas (leave empty to write a regex): ")
    pattern = words_to_regex(text) or input("Regex: ").strip()
    if not token or not pattern:
        raise SystemExit("I need both a token and something to delete. Run me again.")

    ENV_FILE.touch(mode=0o600)
    ENV_FILE.write_text(
        f"DISCORD_TOKEN={token}\nDELETE_PATTERN={pattern}\nDELETE_CHANNEL_IDS=\n",
        encoding="utf-8",
    )
    if dotenv_values(ENV_FILE).get("DELETE_PATTERN") != pattern:
        ENV_FILE.unlink()
        raise SystemExit("That regex can't be saved in .env. Try \\s in place of spaces.")
    print("Saved in .env. Edit that file if you change your mind.\n")


def load_pattern():
    text = os.getenv("DELETE_PATTERN", "").strip()
    if not text:
        raise SystemExit("DELETE_PATTERN is empty, set it in .env")
    try:
        pattern = re.compile(text, re.IGNORECASE)
    except re.error as e:
        raise SystemExit(f"DELETE_PATTERN is not a valid regex: {e}")
    # something like "name|" or "a*" matches the empty string, so it would delete everything
    if pattern.search(""):
        raise SystemExit("DELETE_PATTERN matches every message, check it for a stray | or *")
    return pattern


def load_channel_ids():
    text = os.getenv("DELETE_CHANNEL_IDS", "")
    try:
        return {int(part) for part in text.split(",") if part.strip()}
    except ValueError:
        raise SystemExit("DELETE_CHANNEL_IDS must be channel IDs separated by commas")


class Cleaner(discord.Client):
    def __init__(self, pattern, channel_ids):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.pattern = pattern
        self.channel_ids = channel_ids
        self.active = set()  # servers where new messages are deleted too
        self.scans = {}  # server id -> running task
        self.checkpoints = self.load_checkpoints()

    def load_checkpoints(self):
        """Last scanned message per channel. A new pattern starts from zero."""
        if not CHECKPOINT_FILE.exists():
            return {}
        data = json.loads(CHECKPOINT_FILE.read_text())
        if data.get("pattern") != self.pattern.pattern:
            return {}
        return data["channels"]

    def save_checkpoints(self):
        data = {"pattern": self.pattern.pattern, "channels": self.checkpoints}
        tmp = CHECKPOINT_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(CHECKPOINT_FILE)

    def in_scope(self, channel):
        if not self.channel_ids:
            return True
        # threads follow their parent channel
        return bool(self.channel_ids & {channel.id, getattr(channel, "parent_id", None)})

    def matches(self, message):
        return not message.author.bot and self.pattern.search(message.content)

    async def delete(self, message):
        try:
            await message.delete()
        except discord.NotFound:
            return False  # already gone
        except discord.HTTPException as e:
            log.warning("could not delete %s: %s", message.jump_url, e)
            return False
        return True

    async def scan_channel(self, channel, dry_run):
        key = str(channel.id)
        after = None
        if not dry_run and key in self.checkpoints:
            after = discord.Object(self.checkpoints[key])

        count = seen = 0
        try:
            # oldest first, so the next scan can pick up from the last message we saw
            async for message in channel.history(limit=None, after=after, oldest_first=True):
                if self.matches(message) and (dry_run or await self.delete(message)):
                    count += 1
                if dry_run:
                    continue
                self.checkpoints[key] = message.id
                seen += 1
                if seen % SAVE_EVERY == 0:
                    self.save_checkpoints()
        finally:
            if not dry_run:
                self.save_checkpoints()
        return count

    async def scan(self, guild, reply_to, dry_run):
        total = 0
        skipped = []
        channels = [
            *guild.text_channels,
            *guild.voice_channels,
            *guild.stage_channels,
            *guild.threads,
        ]
        for channel in filter(self.in_scope, channels):
            perms = channel.permissions_for(guild.me)
            if not (perms.read_message_history and (dry_run or perms.manage_messages)):
                skipped.append(channel.mention)
                continue
            try:
                total += await self.scan_channel(channel, dry_run)
            except discord.HTTPException as e:
                log.warning("could not finish #%s: %s", channel, e)
                skipped.append(channel.mention)

        text = f"{total} messages match." if dry_run else f"Done, {total} messages deleted."
        if skipped:
            text += f" Couldn't fully scan: {', '.join(skipped)}"
        log.info("%s: %s", guild, text)
        await self.say(reply_to, text)

    async def say(self, channel, text):
        try:
            await channel.send(text[:2000])
        except discord.HTTPException as e:
            log.warning("could not answer in #%s: %s", channel, e)

    async def handle_command(self, message):
        guild = message.guild
        words = message.content.lower().split()
        task = self.scans.get(guild.id)
        running = task is not None and not task.done()

        if "stop" in words:
            self.active.discard(guild.id)
            if running:
                task.cancel()
            await self.say(message.channel, "Stopped.")
        elif "clean" in words or "test" in words:
            if running:
                await self.say(message.channel, "Already scanning. Use `stop` first.")
                return
            dry_run = "test" in words
            if not dry_run:
                self.active.add(guild.id)
            self.scans[guild.id] = asyncio.create_task(
                self.scan(guild, message.channel, dry_run)
            )
            await self.say(message.channel, "Counting..." if dry_run else "Cleaning...")
        else:
            await self.say(message.channel, HELP)

    async def on_ready(self):
        log.info("logged in as %s, in %d servers", self.user, len(self.guilds))
        invite = discord.utils.oauth_url(
            self.application_id, permissions=PERMISSIONS, scopes=["bot"]
        )
        log.info("add me to a server: %s", invite)
        log.info("then type @%s test in it", self.user.name)

    async def on_message(self, message):
        if message.author.bot or message.guild is None:
            return
        # raw_mentions skips replies, only a typed @ counts
        if self.user.id in message.raw_mentions and message.author.guild_permissions.administrator:
            await self.handle_command(message)
        elif (
            message.guild.id in self.active
            and self.in_scope(message.channel)
            and self.matches(message)
        ):
            await self.delete(message)


def main():
    if not ENV_FILE.exists() and not os.getenv("DISCORD_TOKEN") and sys.stdin.isatty():
        setup()
    load_dotenv(ENV_FILE)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        raise SystemExit("DISCORD_TOKEN is empty, set it in .env")
    client = Cleaner(load_pattern(), load_channel_ids())
    try:
        client.run(token, log_handler=None)
    except discord.LoginFailure:
        raise SystemExit("Discord refused the token. Copy it again into DISCORD_TOKEN in .env")
    except discord.PrivilegedIntentsRequired:
        raise SystemExit(
            "Turn on Message Content Intent: "
            "https://discord.com/developers/applications > your app > Bot"
        )


if __name__ == "__main__":
    main()
