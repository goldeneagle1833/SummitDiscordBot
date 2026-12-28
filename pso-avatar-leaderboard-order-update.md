# Summit API update: per-avatar top players now follow the leaderboard

`GET /api/leaderboard/avatars` now ranks each avatar's players in the **same order as the Summit leaderboard** (season rating) by default, instead of Avatar Score. The #1 player you show for an avatar is now the same player who sits highest on our website and Discord leaderboard with that avatar, and `rank` lines up with the leaderboard.

You don't need to change anything. Your current calls keep working and get the new order. If you pass `rank_by=avatar_score` yourselves, drop it to get the leaderboard order.

## What changed

| Change | Details |
|--------|---------|
| Default order | Season rating, best first (the leaderboard order). Was Avatar Score. |
| `rank` | Position among that avatar's players on the leaderboard (1 = best). Provisional players (under 8 games this season) come last with `rank: null`, like the leaderboard. |
| `overall_rank` | Unchanged: the player's place on the full season leaderboard. |
| `rank_by` | Default is now `elo`. `rank_by=avatar_score` still gives the Avatar Score order. |
| `min_games` | Default is now 0 with `elo` (no extra minimum, so the order matches the leaderboard exactly). Still 10 with `avatar_score`. You can still pass your own. |
| Response `rank_by` / `min_games` | Now say `"elo"` and `0` unless you ask for something else. |

Every entry still carries `elo`, `avatar_score`, `overall_rank`, `games`, `wins`, `losses` and `voice_games`.

## Examples

```
GET https://sorcererssummit.com/api/leaderboard/avatars                          (leaderboard order)
GET https://sorcererssummit.com/api/leaderboard/avatars?avatar=Imposter&limit=1  (top Imposter on the leaderboard)
GET https://sorcererssummit.com/api/leaderboard/avatars?rank_by=avatar_score     (old Avatar Score order)
```

## Not changed

The past-season endpoints, `GET /api/partner/season-top-avatars` and `GET /api/partner/season-badges`, already rank by final season rating on each avatar.
