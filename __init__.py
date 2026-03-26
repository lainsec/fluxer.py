import discord
import discord.http
import discord.gateway
import discord.ui
import discord.interactions
import discord.ext.commands
import yarl
import json
import base64
from discord.utils import MISSING
from typing import Any, Optional, Type, TypeVar, Union

# Expose submodules
http = discord.http
gateway = discord.gateway
ui = discord.ui
interactions = discord.interactions
ext = discord.ext

# Re-export everything from discord
from discord import *

# ==============================================================================
# FLUXER COMPATIBILITY LAYER FOR DISCORD.PY
# ==============================================================================

# Constants
FLUXER_API_BASE = "https://api.fluxer.app/v1"
FLUXER_GATEWAY_URL = "wss://gateway.fluxer.app"

# ------------------------------------------------------------------------------
# 1. UI SHIMS (COMPONENTS V2 -> EMBEDS)
# ------------------------------------------------------------------------------

class TextDisplay:
    def __init__(self, text: str):
        self.text = text

class Separator:
    pass

class MediaGalleryItem:
    def __init__(self, url: Union[str, discord.File]):
        self.url = url

class MediaGallery:
    def __init__(self, *items: Union[MediaGalleryItem, str, discord.File]):
        self.urls = []
        for item in items:
            if hasattr(item, 'url'):
                self.urls.append(item.url)
            else:
                self.urls.append(item)

class Container:
    def __init__(self, *args: Any):
        self.items = list(args)
    def add_item(self, item: Any):
        self.items.append(item)
        return self

class ActionRow(discord.ui.ActionRow):
    pass

class LayoutView(discord.ui.View):
    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.layout_items = []
    
    def add_item(self, item: Any):
        if isinstance(item, (discord.ui.Button, discord.ui.Select, discord.ui.ActionRow, ActionRow)):
            if isinstance(item, (discord.ui.ActionRow, ActionRow)):
                for child in item.children:
                    super().add_item(child)
            else:
                super().add_item(item)
        else:
            self.layout_items.append(item)
        return self

    def to_embed(self) -> discord.Embed:
        """Converts the LayoutView/Container structure into a discord.Embed."""
        embed = discord.Embed(color=discord.Color.blue())
        description_lines = []
        
        def process_items(items):
            for item in items:
                if isinstance(item, Container):
                    process_items(item.items)
                elif isinstance(item, TextDisplay):
                    description_lines.append(item.text)
                elif isinstance(item, Separator):
                    description_lines.append("---")
                elif isinstance(item, MediaGallery):
                    if item.urls:
                        url = item.urls[0]
                        if not isinstance(url, discord.File):
                            embed.set_image(url=str(url))
        
        process_items(self.layout_items)
        
        if description_lines:
            desc_str = "\n".join(description_lines)
            if desc_str.startswith("# "):
                parts = desc_str.split("\n", 1)
                embed.title = parts[0][2:].strip()
                if len(parts) > 1:
                    embed.description = parts[1].strip()
            else:
                embed.description = desc_str
                
        return embed

# ------------------------------------------------------------------------------
# 2. GATEWAY PATCHES
# ------------------------------------------------------------------------------

# Patch Member.guild_permissions to handle Fluxer's permission system
def fluxer_guild_permissions(self):
    """Fallback permissions for Fluxer members."""
    # If the user is the owner, give all permissions
    if self.guild.owner_id == self.id:
        return discord.Permissions.all()
    
    # Otherwise, try to return existing permissions or a default
    try:
        # Get the original permissions calculation
        return self._original_guild_permissions()
    except:
        # If calculation fails, return default permissions
        return discord.Permissions.all() # For now, allow all to avoid blocks on Fluxer

discord.Member._original_guild_permissions = property(lambda self: discord.Member.guild_permissions.fget(self))
discord.Member.guild_permissions = property(fluxer_guild_permissions)

@classmethod
async def fluxer_from_client(cls, client, *, initial=False, gateway=None, shard_id=None, **kwargs):
    """Custom from_client implementation that forces v=1 for Fluxer."""
    if gateway is None:
        gateway = yarl.URL(FLUXER_GATEWAY_URL)
    elif isinstance(gateway, str):
        gateway = yarl.URL(gateway)
    
    url = gateway.with_query(v=1, encoding='json')
    
    socket = await client.http.ws_connect(str(url))
    
    ws = cls(socket, loop=client.loop)
    ws.token = client.http.token
    ws._connection = client._connection
    ws.shard_id = shard_id
    ws.shard_count = client._connection.shard_count
    ws.gateway = url
    ws._discord_parsers = client._connection.parsers
    ws._dispatch = client._connection.dispatch
    
    ws.properties = {
        '$os': 'Windows',
        '$browser': 'discord.py',
        '$device': 'discord.py',
    }
    
    ws._compress = False
    ws._initial_identify = initial
    ws._max_heartbeat_timeout = 60.0
    ws._heartbeat_interval = None
    ws._sequence = kwargs.get('sequence')
    ws._session_id = kwargs.get('session_id')
    
    try:
        await ws.poll_event()
    except Exception as e:
        if hasattr(ws.socket, 'close_code'):
            pass
        raise

    should_identify = initial or ws._session_id is None
    
    if should_identify:
        await ws.identify()
    else:
        await ws.resume()

    return ws

async def patched_identify(self):
    """Identify payload forced to v=1 for Fluxer."""
    payload = {
        'op': self.IDENTIFY,
        'd': {
            'token': self.token,
            'properties': {
                'os': 'linux',
                'browser': 'discord.js',
                'device': 'discord.js',
            },
            'intents': 0,
            'compress': False,
        }
    }

    await self.send_as_json(payload)

original_received_message = discord.gateway.DiscordWebSocket.received_message
async def fluxer_received_message(self, msg):
    """Intercepts gateway messages to sanitize data for discord.py."""
    if isinstance(msg, str):
        try:
            data = json.loads(msg)
            if data.get('op') == 0:  # DISPATCH
                event_type = data.get('t')
                event_data = data.get('d')
                
                # READY: Inject resume_gateway_url
                if event_type == 'READY':
                    if 'resume_gateway_url' not in event_data:
                        event_data['resume_gateway_url'] = str(self.gateway)
                
                # TYPING_START: Fix millisecond timestamp
                elif event_type == 'TYPING_START':
                    ts = event_data.get('timestamp')
                    if ts:
                        try:
                            ts_float = float(ts)
                            if ts_float > 1e11:  # Milliseconds
                                event_data['timestamp'] = int(ts_float // 1000)
                            else:
                                event_data['timestamp'] = int(ts_float)
                        except:
                            pass
                
                # MESSAGE_CREATE: Ensure member exists if author exists
                elif event_type == 'MESSAGE_CREATE':
                    if event_data.get('guild_id') and 'member' not in event_data:
                        author_data = event_data.get('author', {})
                        event_data['member'] = {
                            'roles': [],
                            'joined_at': '2021-01-01T00:00:00.000000+00:00',
                            'deaf': False,
                            'mute': False,
                            'flags': 0,
                            'user': author_data
                        }
                
                # AUDIT LOGS: Fix 'options' vs 'extra' and missing 'count'
                elif event_type == 'GUILD_AUDIT_LOG_ENTRY_CREATE':
                    if 'options' not in event_data:
                        event_data['options'] = {}
                    
                    options = event_data['options']
                    if 'count' not in options:
                        options['count'] = 1
                    
                    # 72 = message_delete, 80 = bulk_delete
                    action_type = event_data.get('action_type')
                    if action_type in (72, 80) and 'channel_id' not in options:
                        options['channel_id'] = event_data.get('target_id') or 0
                
                # REACTIONS: Fix missing 'type' and 'burst'
                elif event_type in ('MESSAGE_REACTION_ADD', 'MESSAGE_REACTION_REMOVE'):
                    if 'type' not in event_data:
                        event_data['type'] = 0
                    if 'burst' not in event_data:
                        event_data['burst'] = False
                
                # Sanitize member data (flags, etc)
                _fix_member_data(event_data)
                data['d'] = event_data
                msg = json.dumps(data)
        except Exception as e:
            pass
    return await original_received_message(self, msg)

def _fix_member_data(data, is_member_field=False):
    """Recursively injects missing 'flags' into member objects."""
    if isinstance(data, dict):
        if (is_member_field or 'user' in data) and 'flags' not in data:
            data['flags'] = 0
        if is_member_field:
            if 'roles' not in data: data['roles'] = []
            if 'joined_at' not in data: data['joined_at'] = '2021-01-01T00:00:00.000000+00:00'
            
        for key, value in data.items():
            _fix_member_data(value, is_member_field=(key == 'member'))
    elif isinstance(data, list):
        for item in data:
            _fix_member_data(item)

# ------------------------------------------------------------------------------
# 3. HTTP PATCHES (EMPTY MESSAGES & EMBED CONVERSION)
# ------------------------------------------------------------------------------

original_handle_message_parameters = discord.http.handle_message_parameters
def fluxer_handle_message_parameters(content=MISSING, **kwargs):
    view = kwargs.get('view')
    if isinstance(view, LayoutView) and not kwargs.get('embed') and not kwargs.get('embeds'):
        kwargs['embed'] = view.to_embed()

    if content in (MISSING, None) and not kwargs.get('embed') and not kwargs.get('embeds') and not kwargs.get('file') and not kwargs.get('files') and kwargs.get('view'):
        content = "\u200b"
    return original_handle_message_parameters(content=content, **kwargs)

original_interaction_message_response_params = discord.interactions.interaction_message_response_params
def fluxer_interaction_message_response_params(content=MISSING, **kwargs):
    view = kwargs.get('view')
    if isinstance(view, LayoutView) and not kwargs.get('embed') and not kwargs.get('embeds'):
        kwargs['embed'] = view.to_embed()

    if content in (MISSING, None) and not kwargs.get('embed') and not kwargs.get('embeds') and not kwargs.get('file') and not kwargs.get('files') and kwargs.get('view'):
        content = "\u200b"
    return original_interaction_message_response_params(content=content, **kwargs)

# ------------------------------------------------------------------------------
# 4. BOT CLASS
# ------------------------------------------------------------------------------

class FluxerBot(discord.ext.commands.Bot):
    """A Bot subclass pre-configured for Fluxer.app."""
    async def login(self, token: str) -> None:
        await self.http.static_login(token)
        try:
            self._application = await self.application_info()
            if self._application:
                self._application_id = self._application.id
        except (discord.Forbidden, AttributeError, Exception) as e:
            
            # Fallback to extract ID from token
            if not hasattr(self, '_application_id') or self._application_id is None:
                try:
                    user_id_b64 = token.split('.')[0]
                    user_id_b64 += '=' * (-len(user_id_b64) % 4)
                    self._application_id = int(base64.b64decode(user_id_b64).decode('utf-8'))
                except:
                    self._application_id = 0
            self._application = None

# ------------------------------------------------------------------------------
# APPLY PATCHES
# ------------------------------------------------------------------------------

def apply_patches():
    """Applies all necessary monkeypatches to discord.py for Fluxer compatibility."""
    import logging
    
    # Patch logging.getLogger to rename discord loggers on creation
    original_get_logger = logging.getLogger
    def patched_get_logger(name=None):
        if name and name.startswith('discord'):
            name = name.replace('discord', 'fluxer', 1)
        return original_get_logger(name)
    logging.getLogger = patched_get_logger

    # Rename existing loggers from discord.* to fluxer.*
    for name in list(logging.root.manager.loggerDict.keys()):
        if name.startswith('discord'):
            new_name = name.replace('discord', 'fluxer', 1)
            logger = original_get_logger(name)
            logger.name = new_name
            # Also register under new name to be safe
            logging.root.manager.loggerDict[new_name] = logger

    # Specifically patch discord modules loggers that were already initialized
    if hasattr(discord.gateway, 'log'):
        discord.gateway.log.name = 'fluxer.gateway'
    if hasattr(discord.http, 'log'):
        discord.http.log.name = 'fluxer.http'
    if hasattr(discord.client, 'log'):
        discord.client.log.name = 'fluxer.client'

    discord.http.Route.BASE = FLUXER_API_BASE
    discord.gateway.DiscordWebSocket.DEFAULT_GATEWAY = yarl.URL(FLUXER_GATEWAY_URL)
    
    discord.gateway.DiscordWebSocket.from_client = fluxer_from_client
    discord.gateway.DiscordWebSocket.identify = patched_identify
    discord.gateway.DiscordWebSocket.received_message = fluxer_received_message
    
    discord.http.handle_message_parameters = fluxer_handle_message_parameters
    discord.interactions.interaction_message_response_params = fluxer_interaction_message_response_params
    
    # Inject UI shims into discord.ui
    discord.ui.LayoutView = LayoutView
    discord.ui.Container = Container
    discord.ui.TextDisplay = TextDisplay
    discord.ui.Separator = Separator
    discord.ui.MediaGallery = MediaGallery
    discord.ui.MediaGalleryItem = MediaGalleryItem
    discord.ui.ActionRow = ActionRow

# Automatically apply patches when imported
apply_patches()
