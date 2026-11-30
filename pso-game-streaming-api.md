# Streaming Play Sorcery Online games in Summit voice

A player can "go live" with their Play Sorcery Online (PSO) game in a Summit voice
channel, the way they would by screen sharing. The stream is the Summit bot's
**Discord Activity**: everyone in the voice channel sees the game live as spectators,
with nothing to install and no screen share.

There are two ways to start one:

1. **From the voice channel.** Press the Activities (rocket) button and pick the Summit
   bot's Activity. A player who is in a PSO game goes live with that game straight away.
2. **From the game.** Press **Stream to Summit** in the PSO game's More menu. The bot
   picks the voice channel (the one the player is in, else an empty room, else a new
   room), and posts a "Join and watch" button in the channel of the Avatar being played.

The streamer picks what the channel watches:

- **My games**: follows the streamer from game to game.
- **The featured game**: follows PSO's featured table.
- **Any table**: one live game picked from the list.

While a stream is running the voice channel's name starts with `🔴 LIVE · `. The bot
takes it off again about two minutes after the stream ends.

## One-time setup (Discord Developer Portal, Summit bot application)

1. **Activities > Settings**: turn on **Enable Activities**, and tick the platforms
   (Web, iOS, Android).
2. **Activities > URL Mappings**:
   - Root mapping `/` to `playsorceryonline.com`
   - Proxy path mapping `/pso-cdn` to `cards.playsorceryonline.com`
3. The bot needs **Manage Channels** (rename and open voice rooms) and **Create Invite**
   in the voice category, which the dynamic voice rooms already use.

The Activity page is served by PSO, so there is nothing to host on the Summit side.

## Configuration

| Setting | Where | Meaning |
| --- | --- | --- |
| `DISCORD_ACTIVITY_CLIENT_ID`, `DISCORD_ACTIVITY_CLIENT_SECRET` | web app env | The Summit **bot** application's OAuth2 client id and secret. Only needed when the bot is a different Discord application from the website login (`DISCORD_CLIENT_ID`), which is what they default to. |
| `PSO_LIVE_STREAMS_URL` | bot env | Optional. Defaults to `https://playsorceryonline.com/api/internal/discord-activity/live`. |
| `DRAFT_SORCERY_API_KEY` | both (existing) | The shared key, used in both directions. |
| `AVATAR_CHANNEL_MAP`, `DYNAMIC_VOICE_HUB_ID` | bot `config.py` (existing) | Where "Stream to Summit" posts, and where a room is opened. |

## How the LIVE name works

Discord does not tell a bot that an Activity is running in a voice channel. The Activity
page knows (Discord hands it the channel), and that page is PSO's, so PSO keeps a small
in-memory list of the Summit channels with a stream. The bot's `PsoStreamCog` reads it
every 30 seconds:

```
GET https://playsorceryonline.com/api/internal/discord-activity/live?guild=<summit guild id>
X-API-Key: <shared key>

{ "channels": [ { "channel_id": "…", "guild_id": "…", "table_code": "K7QF",
                  "mode": "player", "streamer_discord_id": "…" } ] }
```

The bot only renames when a channel's state changes, stays inside Discord's limit of two
renames per channel every ten minutes, and never removes a marker because a request
failed. `cogs/dynamic_voice.py` ignores the marker, so a LIVE room is still cleaned up
when it empties.

## Endpoints PSO calls

Both use the partner key (`X-API-Key`), like `/api/blocks` and `/api/player-kudos`.

### `POST /api/partner/discord-activity/token`

Signs a viewer in to the Activity. Discord gives the Activity a one-time code for the
Summit application; the secret stays at Summit, so the exchange happens here.

```json
{ "code": "<code from the Activity>" }
```

```json
{ "success": true, "access_token": "…",
  "user": { "id": "123456789012345678", "username": "ada", "global_name": "Ada", "avatar": "…" } }
```

`400` when Discord refuses the code, `503` when the Activity is not configured.

### `POST /api/partner/discord-activity/stream`

The **Stream to Summit** button.

```json
{ "discord_id": "123456789012345678", "display_name": "Ada", "table_code": "K7QF",
  "avatar_name": "Sorcerer", "opponent_name": "Bo" }
```

```json
{ "success": true, "invite_url": "https://discord.gg/…", "channel_id": "…",
  "channel_name": "The Summit", "announced": true }
```

`invite_url` opens the Activity in that voice channel. `announced` is false when the
Avatar has no channel in `AVATAR_CHANNEL_MAP`. `403` when the player is not in the Summit
Discord, `409` when no voice channel is available, `503` when the bot is down.
