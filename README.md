# fluxer.py

A bot creation library for **Fluxer.app**, built as a compatibility layer on top of **discord.py**.

`fluxer.py` allows you to leverage almost the entire **discord.py** ecosystem to create bots for Fluxer, automatically applying necessary patches for Gateway v1, payload fixes, and UI shims.

## ✨ Features

- **Auto-Patch**: Automatically redirects API and Gateway requests to Fluxer's endpoints.
- **Gateway v1**: Forces connection using version 1 of the protocol (required by Fluxer).
- **Event Correction**: Automatically fixes payloads for events like `READY`, `MESSAGE_CREATE`, and `TYPING_START` which have differences in Fluxer.
- **UI Shims**: Includes shims for components (`LayoutView`, `Container`, `TextDisplay`) that convert modern elements into compatible Embeds.
- **FluxerBot**: Pre-configured class that ignores common Fluxer API errors (like 403 on `/applications/@me`).
- **Logger Renaming**: Automatically changes internal logger names from `discord.*` to `fluxer.*`.

## 🚀 Installation

You can install directly from GitHub using pip:

```bash
pip install git+https://github.com/lainsec/fluxer.py.git
```

## 🛠️ Usage

`fluxer.py` is designed to be a drop-in replacement for `discord.py`. You can import it as `discord` to maintain compatibility with existing scripts:

```python
import fluxer as discord
from discord.ext import commands

# Use FluxerBot to avoid permission and login issues on Fluxer
intents = discord.Intents.default()
intents.message_content = True

bot = discord.FluxerBot(command_prefix='!', intents=intents)

@bot.event
async def on_ready():
    print(f'Logged in as {bot.user} on Fluxer!')

@bot.command()
async def ping(ctx):
    await ctx.send('pong!')

bot.run('YOUR_FLUXER_TOKEN')
```

### 🖼️ Using UI Shims (LayoutView)

Since Fluxer does not yet support all v2 components, `fluxer.py` provides a way to convert them into Embeds:

```python
from discord import ui

class MyView(ui.LayoutView):
    def __init__(self):
        super().__init__()
        self.add_item(ui.TextDisplay("# Rules Title"))
        self.add_item(ui.Separator())
        self.add_item(ui.TextDisplay("1. Be respectful."))
        self.add_item(ui.MediaGallery("https://image-link.com/photo.png"))

# When sending the view, it will be automatically converted into a formatted Embed
await ctx.send(view=MyView())
```

## ⚖️ License

This project is based on [discord.py](https://github.com/Rapptz/discord.py) and follows the licensing terms of the original library.
