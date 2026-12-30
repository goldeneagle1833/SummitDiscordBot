# Guilds API for partners (Play Sorcery Online, Four Cores)

Everything a player can do with guilds on sorcererssummit.com, a partner can do for them:
create a guild, join with an invite link, leave, pick their identity Avatar, manage members,
invite links, emblem/banner/video (still checked by a Summit moderator), rivals and guild wars.
Partners can also keep their own copy of every guild in step with two sync endpoints.

## Keys and the player

Use the API key Summit gave you (`X-API-Key: <key>` or `Authorization: Bearer <key>`).
PSO's keys and Four Cores' key both work on every endpoint below.

To act for a player, send their **Summit id** in a header:

```
X-Summit-User-Id: 123456789012345678
X-Summit-User-Name: Their display name   (optional, used only if Summit has no name for them)
```

(`summit_user_id` in the JSON body, form or query string also works.)

Get a player's Summit id once with `POST /api/partner/summit-account {"email": ...}`
(the email they signed in to you with) and save it. A player with no Summit login can't be in
a guild yet; send them to sorcererssummit.com to sign in with Discord or Google.

The player gets exactly their own rights: a member can't do leader things, and a partner key
never gives moderator rights. Rules are the same as on the website (3 guilds per player,
50 members, one member per identity Avatar, one war at a time).

Errors are `{"error": "..."}` with 400 (a rule), 401 (bad key), 403 (not allowed for this
player) or 404. Show the error text to the player; it's written for them.

## Reading

| Call | What you get |
|---|---|
| `GET /api/guilds` | Every guild card (season record, earned achievements), plus the player's guilds when `X-Summit-User-Id` is sent |
| `GET /api/guilds/{id}` | Guild page: members (role, identity Avatar, season record), achievements with progress, rivals with head-to-head, wars, recent activity, top player. With the player's id you also get `my_role`, and leaders/officers get invites |
| `GET /api/guilds/invite/{code}` | Invite preview, which Avatars are free, whether the player can join |
| `GET /api/player/{summit_id}/guilds` | A player's guilds |
| `GET /api/guilds/wars` | Running wars (live score) and recent finished ones |
| `GET /api/guilds/bounty` | This week's bounty boss and damage boards |
| `GET /api/guilds/tags` | The guild tag shown beside every player's name |

## Doing (send `X-Summit-User-Id`)

| Call | Body |
|---|---|
| `POST /api/guilds` | `name`, `tag`, `description`, `identity_avatar` |
| `POST /api/guilds/join/{code}` | `identity_avatar` (optional) |
| `POST /api/guilds/{id}/leave` | |
| `POST /api/guilds/{id}/me/avatar` | `avatar` (empty clears) |
| `POST /api/guilds/{id}/me/main` | show this guild's tag beside the player's name |
| `PATCH /api/guilds/{id}` | `name`, `tag`, `description` (leader) |
| `DELETE /api/guilds/{id}` | disband (leader) |
| `POST /api/guilds/{id}/members/{summit_id}/role` | `role`: `officer` or `member` (leader) |
| `POST /api/guilds/{id}/members/{summit_id}/kick` | |
| `POST /api/guilds/{id}/transfer` | `user_id` (leader) |
| `POST /api/guilds/{id}/invites` | `days` 1/7/30/0, `max_uses`; returns the invite `url` |
| `DELETE /api/guilds/{id}/invites/{code}` | |
| `POST /api/guilds/{id}/media/emblem` or `/banner` | multipart `image` (+ optional `crop_x`, `crop_y`, `crop_w`); waits for a moderator |
| `POST /api/guilds/{id}/media/video` | `url` (YouTube link); waits for a moderator |
| `POST /api/guilds/{id}/rivals` / `DELETE /api/guilds/{id}/rivals/{rival_id}` | `rival_id` |
| `POST /api/guilds/{id}/wars` | `opponent_id`, `days` 3/7/14 |
| `POST /api/guilds/{id}/wars/{war_id}/accept`, `/decline`, `/cancel` | |

## Keeping your copy in step

1. Once: `GET /api/partner/guilds/export`. Every active guild with members (`summit_user_id`,
   role, identity Avatar), rivals and `last_id`.
2. Then every minute or so: `GET /api/partner/guilds/changes?after=<last_id>`. Changes since,
   oldest first: `{id, guild_id, action, at, user_id, target}`. Save the returned `last_id`;
   when `more` is true, ask again straight away.

Actions: `create`, `join`, `leave`, `kick`, `promote`, `demote`, `transfer_leader`, `edit`,
`disband`, `avatar`, `rival_add`, `rival_remove`, `war_declare`, `war_accept`, `war_decline`,
`war_cancel`, `war_end`, `achievement`, `emblem_approve`, `banner_approve`, `video_approve`,
`emblem_remove`, `banner_remove`, `video_remove`. `user_id` is who did it (never a moderator);
`target` is the player it happened to (kick/promote/demote/transfer), the other guild's id
(rival/war), the Avatar (`avatar`) or the achievement key. When in doubt, re-read the guild
with `GET /api/guilds/{id}`.

## Weekly bounty boss (please send Avatar damage)

Each week (Monday to Monday, Eastern) one boss Avatar has 2,000 hit points, and every game
against a player on that Avatar chips away at it. `GET /api/guilds/bounty` gives the boss,
hit points left and the damage boards.

To count the **exact** damage, add two fields to each player's entry in `players` when you
report a game to `POST /api/report-external-match` (any game type):

```json
"players": [
  {"player_id": "...", "deck_url": "...", "played_cards": [...],
   "avatar": "Druid", "avatar_damage_taken": 14},
  {"player_id": "...", "deck_url": "...", "played_cards": [...],
   "avatar": "Sparkmage", "avatar_damage_taken": 20}
]
```

`avatar_damage_taken` is the life that player's Avatar lost during the game (20 when it was
killed from full; up to 40 counted). You can send `life_remaining` instead and we work it out.
Include `replay_url` (or your game id) so a repeat report replaces the first one. Without
these fields a game still counts from the result: 20 damage when the boss Avatar lost, 0 when
it won. Tag games with both fields for every game, not only boss games; we pick out the boss.

## Guild wars and Avatars

A war counts every **Ranked** game between the two guilds' members (rosters locked when it
starts) from the moment it is accepted until it ends, whichever platform reported the game.
Per-Avatar achievements read the winner's Avatar from the reported deck, so send the deck with
each game report as you do today.
