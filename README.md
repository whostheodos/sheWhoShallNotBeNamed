# discord-message-cleaner

A Discord bot that deletes every message containing a word, a term or a name. You give it the words (or a regex), it goes through the whole server from the first message, then keeps watching for new ones.

It's for server owners and admins. Maybe it's a slur, an old project, a spoiler. Maybe it's a name you'd like to stop reading. I don't ask.

(The folder on my laptop is called `sheWhoShallNotBeNamed`. No further questions.)

**Deleted messages are gone.** Discord has no undo, and this deletes what other people wrote too. Run `test` first.

## Set it up

You need Python 3.10 or newer.

First, make the bot in the [Discord Developer Portal](https://discord.com/developers/applications): New Application, open the Bot page, turn on Message Content Intent, then press Reset Token and copy it.

Then:

```bash
git clone https://github.com/whostheodos/sheWhoShallNotBeNamed
cd sheWhoShallNotBeNamed
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python bot.py
```

The first time, it asks for the token and the words to delete, and saves them in `.env`. You don't need to know regex, `anna, maria` is enough. Then it prints an invite link. Open it, pick your server, done.

It works while `python bot.py` is running, so keep the terminal open or put it on a server.

## Use it

Mention the bot in your server. It only listens to administrators.

| Message | |
| --- | --- |
| `@bot test` | counts the matching messages, deletes nothing |
| `@bot clean` | deletes them, then deletes new ones as they come |
| `@bot stop` | stops everything |

After a restart it does nothing until you say `clean` again. It remembers where it was in each channel, so it continues from there and catches what was posted while it was off.

## Your own regex

Plain words only match whole words. If people get around that with "n4me" or "n a m e", write a regex. Leave the words question empty and it asks for one, or edit `DELETE_PATTERN` in `.env` later, without quotes. Upper and lower case are the same. Restart the bot after.

| Pattern | Deletes messages with |
| --- | --- |
| `\bname\b` | "name" as a whole word |
| `name` | "name" anywhere, so "username" too |
| `\b(anna\|maria)\b` | either one |
| `\bn+a+m+e+\b` | "name", "naaame", "nammme" |
| `n[\s._-]*[a4@][\s._-]*m[\s._-]*[e3]` | "n a m e", "n.4.m.3" and friends |

Try yours on [regex101](https://regex101.com) with the Python flavour. Short names are risky: `ana` also deletes "banana".

To clean only some channels, put their IDs in `DELETE_CHANNEL_IDS`, separated by commas.

## What it won't catch

- Messages from other bots
- A message that gets edited later to add the word
- Archived threads, and channels the bot can't see
- Text inside images, embeds and file names

If you change the regex, the next `clean` starts again from the first message. To force that with the same regex, stop the bot and delete `scan-checkpoints.json`.

On a big server the first run is slow, because Discord limits how fast a bot can delete. Leave it running.

## License

MIT. See `LICENSE`.
