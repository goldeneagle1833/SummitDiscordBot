# Community Groups API for partners (Play Sorcery Online, Four Cores)

Community Groups are local playgroups and teams on sorcererssummit.com (for example
"Central Ohio Sorcerers"). Each group has a leader, a [TAG], an emblem, a banner,
members with an identity Avatar, achievements, rivals and an activity feed.

Everything a player can do with groups on the website, a partner can do for them:
start a group, join with an invite link, leave, pick their identity Avatar, manage members,
invite links, emblem/banner/video (still checked by a Summit moderator), rivals, Props and
replies. Partners can also keep their own copy of every group in step with two sync endpoints.

## Testing period (pilot)

Groups are in a test run. Until Summit opens them to everyone, a partner can only act for
players Summit added to the test. For anyone else:

- actions return **404** `{"error": "Group not found"}`
- `GET /api/community-groups/tags` returns `{"tags": {}}` and `GET /api/player/{id}/community-groups` returns no groups

Calls with a key and **no** player (the sync endpoints and reading lists) work the whole time,
so you can build and test your side now. Nothing changes in the API when the test ends.

## Keys and the player

Use the API key Summit gave you (`X-API-Key: <key>` or `Authorization: Bearer <key>`).
PSO's keys and Four Cores' key both work on every endpoint below. Call from your server,
never from a player's browser.

To act for a player, send their **Summit id** in a header:

```
X-Summit-User-Id: 123456789012345678
X-Summit-User-Name: Their display name   (optional, used only if Summit has no name for them)
```

(`summit_user_id` in the JSON body, form or query string also works.)

Get a player's Summit id once with `POST /api/partner/summit-account {"email": ...}`
(the email they signed in to you with) and save it. A player with no Summit login can't be in
a group yet; send them to sorcererssummit.com to sign in with Discord or Google.

The player gets exactly their own rights: a member can't do leader things, and a partner key
never gives moderator rights. Rules are the same as on the website: up to 3 groups per player,
50 members per group, name 3+ characters, tag 2-5 characters, one member per identity Avatar.

Errors are `{"error": "..."}` with 400 (a rule), 401 (bad key), 403 (not allowed for this
player) or 404. Show the error text to the player; it's written for them.

## Links to send players

| Page | Address |
|---|---|
| All groups | `https://sorcererssummit.com/groups` |
| A group | `https://sorcererssummit.com/groups/{id}` |
| An invite | `https://sorcererssummit.com/groups/join/{code}` (the `url` you get when making an invite) |

These links show a picture preview (name, emblem, members, season record) when pasted in
Discord and other apps. Older links from the test period still work and lead to the same page.

## Reading

| Call | What you get |
|---|---|
| `GET /api/community-groups` | Every group tile: emblem, banner, members, season record and win rate, most played Avatar, wins this week, latest news, earned achievements. With `X-Summit-User-Id`, also the player's groups |
| `GET /api/community-groups/{id}` | Group page: members (role, identity Avatar, season record), achievements with progress, rivals with head-to-head, activity feed (games, win streaks, win milestones, group events) with Props and replies, top player. With the player's id you also get `my_role`, and leaders/officers get invites |
| `GET /api/community-groups/invite/{code}` | Invite preview, which Avatars are free, whether the player can join |
| `GET /api/player/{summit_id}/community-groups` | A player's groups (main one first), Props they've received, and whether they show their group banner |
| `GET /api/community-groups/tags` | For every player in a group: their main group's `id`, `name`, `tag`, `banner_url`, `emblem_url` (the [TAG] shown beside names, and the banner behind their leaderboard row). Cache it for 2 minutes |

Picture fields (`emblem_url`, `banner_url`) are paths on sorcererssummit.com, for example
`/static/uploads/community-groups/g1-banner-abc.webp`. Put `https://sorcererssummit.com` in front.
They are only ever approved pictures.

## Doing (send `X-Summit-User-Id`)

| Call | Body |
|---|---|
| `POST /api/community-groups` | `name`, `tag`, `description`, `identity_avatar` |
| `POST /api/community-groups/join/{code}` | `identity_avatar` (optional) |
| `POST /api/community-groups/{id}/leave` | |
| `POST /api/community-groups/{id}/me/avatar` | `avatar` (empty clears) |
| `POST /api/community-groups/{id}/me/main` | pick which group's [TAG] shows beside the player's name |
| `POST /api/community-groups/me/banner` | `show`: true/false, show their main group's banner behind their profile and leaderboard row |
| `PATCH /api/community-groups/{id}` | `name`, `tag`, `description` (leader) |
| `DELETE /api/community-groups/{id}` | disband (leader) |
| `POST /api/community-groups/{id}/members/{summit_id}/role` | `role`: `officer` or `member` (leader) |
| `POST /api/community-groups/{id}/members/{summit_id}/kick` | (leader or officer) |
| `POST /api/community-groups/{id}/transfer` | `user_id` (leader) |
| `POST /api/community-groups/{id}/invites` | `days` 1/7/30/0 (0 = never expires), `max_uses`; returns the invite `url` |
| `DELETE /api/community-groups/{id}/invites/{code}` | |
| `POST /api/community-groups/{id}/media/emblem` or `/banner` | multipart `image` (+ optional `crop_x`, `crop_y`, `crop_w`); waits for a moderator. Emblem square, banner 3:1 |
| `POST /api/community-groups/{id}/media/video` | `url` (YouTube link); waits for a moderator |
| `POST /api/community-groups/{id}/rivals` / `DELETE /api/community-groups/{id}/rivals/{rival_id}` | `rival_id` (up to 3 rivals) |
| `POST /api/community-groups/{id}/activity/props` | `key`, `user_id` (from an activity item): give Props or take them back. Members only, not on your own items |
| `POST /api/community-groups/{id}/activity/replies` / `DELETE /api/community-groups/{id}/activity/replies/{reply_id}` | `key`, `user_id`, `body` (up to 140 letters, 30 an hour). Members only; the author, leader/officers or moderators can remove |

## Keeping your copy in step

1. Once: `GET /api/partner/community-groups/export`. Every active group with members (`summit_user_id`,
   role, identity Avatar), rivals, `page_url` and `last_id`.
2. Then every minute or so: `GET /api/partner/community-groups/changes?after=<last_id>`. Changes since,
   oldest first: `{id, group_id, action, at, user_id, target}`. Save the returned `last_id`;
   when `more` is true, ask again straight away.

Actions: `create`, `join`, `leave`, `kick`, `promote`, `demote`, `transfer_leader`, `edit`,
`disband`, `avatar`, `rival_add`, `rival_remove`, `achievement`, `emblem_approve`, `banner_approve`, `video_approve`,
`emblem_remove`, `banner_remove`, `video_remove`. `user_id` is who did it (never a moderator);
`target` is the player it happened to (kick/promote/demote/transfer), the other group's id
(rival), the Avatar (`avatar`) or the achievement key. When in doubt, re-read the group
with `GET /api/community-groups/{id}`.

Please don't call Summit once per visitor to your page. Keep your own copy with the two sync
calls above and show that.

## Games and achievements

Group records, streaks, win milestones and the per-Avatar achievements (10/50/100 wins on
every Avatar) come from the ranked games you already report. Keep sending the deck with each
game report as you do today: the winner's Avatar is read from it.
