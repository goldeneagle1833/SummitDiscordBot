# Reporting games to Sorcerers Summit (for Four Cores)

Four Cores can send Sorcerers Summit the result of each game played on Four Cores. Ranked
games count on the Summit ranked ladder (match history, season ratings, avatar ratings and the
leaderboard) the same way Play Sorcery Online's ranked games do.

Base URL: `https://sorcererssummit.com`

## Your key

Summit gives Four Cores its own API key (sent to you privately, never in this doc). Send it on
every call:

```
X-API-Key: <your-four-cores-key>
```

or `Authorization: Bearer <your-four-cores-key>`. Keep it on your server only; never put it in
a web page or app that players download. If it leaks, tell us and we will swap it.

The key works for these endpoints only (anything else answers `401`):

| Endpoint | What it's for |
|---|---|
| `POST /api/partner/summit-account` | Find a player's Summit ID by email |
| `GET /api/partner/player-rating` | A player's Summit rating |
| `GET /api/partner/season-badges` | A player's Summit badges |
| `POST /api/report-external-match` | Report a game |
| `GET /api/partner/match-report/<confirmation_id>` | Check what became of a report |
| `GET /api/partner/match-report?game_id=<your game id>` | The same, by your own game id |

## Find a player's Summit ID by email

```
POST /api/partner/summit-account
Content-Type: application/json
X-API-Key: <your-four-cores-key>

{ "email": "player@example.com" }
```

The email goes in the body, not the URL, so it stays out of server logs. Matching ignores
upper/lower case and spaces, and only counts an email that Discord or Google verified for that
Summit login.

Found:

```json
{
  "success": true,
  "found": true,
  "summit_user_id": "1000482916375204",
  "login": "google",
  "display_name": "Gee",
  "profile_url": "https://sorcererssummit.com/player/1000482916375204"
}
```

Not found: `{"success": true, "found": false}` (the player needs to sign in at
sorcererssummit.com once). `login` is `"discord"`, `"google"` or `"email"`; if one email has
more than one Summit login, the Discord one is returned. `summit_user_id` is permanent, so you
can store it against the player and send it as `winner_id` / `loser_id`.

## Show a player's rating

```
GET /api/partner/player-rating?user_id=123456789012345678
GET /api/partner/player-rating?user_id=123456789012345678,1000482916375204
X-API-Key: <your-four-cores-key>
```

`user_id` is one Summit ID, or up to 200 separated by commas. Players come back in the order
you asked.

```json
{
  "success": true,
  "players": [
    {
      "user_id": "123456789012345678",
      "found": true,
      "display_name": "Alice",
      "profile_url": "https://sorcererssummit.com/player/123456789012345678",
      "season": {
        "name": "Gothic Season 9",
        "elo_mode": "avatar",
        "rating": 1712,
        "rank": 1,
        "avatar": "Imposter",
        "provisional": false,
        "provisional_games": 31,
        "wins": 20,
        "losses": 11,
        "avatars": [
          { "avatar": "Imposter", "rating": 1712, "rank": 1, "provisional": false,
            "provisional_games": 31, "wins": 20, "losses": 11 },
          { "avatar": "Pathfinder", "rating": null, "rank": null, "provisional": true,
            "provisional_games": 3, "wins": 2, "losses": 1 }
        ]
      },
      "lifetime": { "rating": 1690, "rank": 4, "provisional": false,
                    "provisional_games": 80, "wins": 50, "losses": 30 }
    }
  ]
}
```

- `season` is the running season (`null` between seasons). In Avatar-mode seasons
  (`elo_mode: "avatar"`) a player has a separate rating on each avatar: `avatars` lists
  them all, and the top-level `rating`, `rank` and `avatar` are their best one. In player
  mode `avatars` is empty.
- `rank` is their place on the season ladder (in Avatar mode, that entry's place).
- `provisional: true` means fewer than 8 games on it yet, so there is no rating or rank to
  show; show "Provisional (n/8)" using `provisional_games`.
- `lifetime` is their lifetime rating, or `null` if they've never played a rated game.
- `found: false` means the player has no rated games on Summit (or the ID is wrong).
- `summit_account` is `true` when Summit knows the player (the same rule a report uses), and
  `summit_user_id` is their Summit ID. A `fourcores:` ID comes back as you sent it in `user_id`.
- Ratings update a few seconds after each game; Summit caches this answer for a minute.
  Cache it on your side too rather than calling Summit on every page view.

## Show a player's Summit badges

```
GET /api/partner/season-badges?user_id=181472996882513920
GET /api/partner/season-badges?user_id=181472996882513920,1000482916375204
X-API-Key: <your-four-cores-key>
```

`user_id` is one Summit ID, or up to 200 separated by commas. A player with no badges still
comes back, with two empty lists.

```json
{
  "success": true,
  "players": [
    {
      "user_id": "181472996882513920",
      "brackets": [
        {
          "season": "Gothic Season 7",
          "bracket": "Gothic Season 7 Postseason Bracket",
          "format": "constructed",
          "placement": 1,
          "label": "Champion",
          "finish": "Champion",
          "title": "Gothic Season 7 Champion",
          "completed_at": "2026-10-01T18:03:32"
        }
      ],
      "avatar_honours": [
        {
          "season": "Gothic Season 9",
          "avatar": "Imposter",
          "place": 1,
          "label": "Top Imposter",
          "title": "Gothic Season 9 Top Imposter",
          "elo": 1712,
          "wins": 14,
          "losses": 2,
          "games": 16
        }
      ]
    }
  ]
}
```

- `brackets[]`: finishes in Summit postseason brackets. `label` is what to show (`Champion`,
  `Finalist`, `Top 4`, `Top 8`, `Top cut`, or the `Limited ...` versions); `title` adds the
  season; `finish` drops the Limited prefix, handy for picking an icon.
- `avatar_honours[]`: top three players on each avatar in each ended season (`Top`, `2nd`,
  `3rd <avatar>`), with their final rating and record on that avatar. A player holds at most
  one per season.
- Both lists are newest season first. Badges only change when a season or bracket ends, so
  cache them (a day is fine) instead of calling on every page view.
- Link a player to `https://sorcererssummit.com/player/<summit_user_id>` for the rest.

## Report a game

```
POST /api/report-external-match
Content-Type: application/json
X-API-Key: <your-four-cores-key>

{
  "source": "Four Cores Ranked",
  "winner_id": "123456789012345678",
  "loser_id": "1000482916375204",
  "winner_deck_url": "https://...",
  "loser_deck_url": "https://...",
  "winner_name": "Alice",
  "loser_name": "Bob",
  "winner_went_first": true,
  "match_time": 1520,
  "game_id": "fc-game-88412",
  "winner_avatar": "Imposter",
  "loser_avatar": "Pathfinder",
  "replay_url": "https://...",
  "players": [
    { "player_id": "123456789012345678", "played_cards": ["Card One", "Card Two"] },
    { "player_id": "1000482916375204",  "played_cards": ["Card Three"] }
  ]
}
```

### Fields

| Field | Required | What it is |
|---|---|---|
| `source` | yes | `"Four Cores Ranked"` for a ranked game. Any other text (for example `"Four Cores Casual"`) is saved as an unrated game for stats only. |
| `winner_id`, `loser_id` | yes | Each player's Summit ID, as a **string** (see below). |
| `winner_deck_url`, `loser_deck_url` | yes | Link to each player's deck. Send `""` if you don't have one. Summit never shows ranked deck lists publicly. |
| `winner_name`, `loser_name` | no | Display names. Summit uses its own names when left out. |
| `winner_went_first` | no | `true` / `false`. Leave it out if you don't know; don't guess. |
| `match_time` | no | Game length in **seconds** (not a timestamp). |
| `game_id` | no, but please send it | Your own id for this game (text, up to 200 characters). Summit keeps one report per game id, so a resend is safe and two players can have several games waiting at once. If you leave it out, `replay_url` is used as the game id. |
| `winner_avatar`, `loser_avatar` | no | Each player's Avatar, by name (for example `"Imposter"`, `"Avatar of Fire"`). Case, spaces and dashes don't matter. A name that isn't an Avatar is refused (`400`, `"code": "UNKNOWN_AVATAR"`). See "Avatars" below. |
| `replay_url` | no | Link to the game or its replay. Stands in for `game_id` when you don't send one. |
| `test` | no | `true` checks the whole report and answers what would happen, without saving anything or messaging anyone. See "Testing" below. |
| `match_comment` | no | Short note shown on the match. |
| `players` | no | Cards each player played, for Summit's card stats: `player_id` (same ID as above) and `played_cards` (card names, or objects with `name`). |

### Player IDs

The easiest way: a player who linked Four Cores from their Summit profile can be named by
**their Four Cores user ID**, written `fourcores:<your user id>` (for example
`"fourcores:u9"`). Summit looks up which Summit account linked that Four Cores account. This
works in `winner_id`, `loser_id`, `players[].player_id`, and the rating and badge lookups.

You can also send a Summit ID:

| Player signs in to Summit with | Send |
|---|---|
| Discord | Their Discord user ID (17 to 20 digits) |
| Google, or an emailed login code | Their 16-digit Summit player number, or the email they use on Summit |

Always send IDs as strings. Summit refuses (`404`, `"code": "UNKNOWN_PLAYER"`) a Four Cores
account nobody linked, a player number or email that matches nobody, and a Discord ID that has
never signed in to Summit or played on its ladder. To check a player first, use the rating
lookup (`summit_account`) or a test report.

When a player links Four Cores from their Summit profile, Summit now also sends their Summit ID
to you in the token request (`summit_user_id`, next to `code` and `client_id`), so you can save
it with their Four Cores account if you like.

## What happens next

1. Summit answers straight away and holds the game for **24 hours**. Both players get a notice
   on the website, and the loser gets a Discord DM ("Four Cores Ranked Match Reported") with
   Confirm / Dispute buttons. If you sent Avatars, the DM shows them so the loser can dispute a
   wrong one.
2. If the loser confirms, or 24 hours pass with no dispute, the game goes on the ranked ladder
   (Summit checks once an hour, so allow up to about 25 hours). If they dispute it, nothing is
   recorded and a Summit admin looks at it.
3. You can check where it stands at any time (see "Check a report" below).

## Avatars

In Avatar-mode seasons each player has a separate rating on each Avatar, so Summit needs to
know which Avatar each player used.

- If you send `winner_avatar` / `loser_avatar`, Summit uses those.
- If you don't, Summit tries to read the Avatar from the deck link. It can read sorcerytcg.com
  (Curiosa), Play Sorcery Online and Summit deck builder links, but not Four Cores deck links.
- If an Avatar is still unknown, the game counts for both players' season and lifetime ratings
  but neither Avatar rating moves. So please send both Avatars.

In player-mode seasons Avatars are ignored for ratings.

## Responses

Ranked game accepted (held for 24 hours):

```json
{
  "success": true,
  "pipeline": "four_cores_ranked",
  "confirmation_id": 4812,
  "expires_at": 1765000000,
  "game_id": "fc-game-88412",
  "winner_avatar": "Imposter",
  "loser_avatar": "Pathfinder",
  "winner": { "user_id": "123456789012345678", "display_name": "Alice" },
  "loser":  { "user_id": "1000482916375204",  "display_name": "Bob" },
  "message": "Four Cores Ranked match pending confirmation. Alice beat Bob. Auto-confirms in 24 hours if not disputed."
}
```

Unrated game saved: `{"success": true, "pipeline": "external", ...}`.

Keep `confirmation_id`; it's how you check the report later.

Same game sent again (same `game_id`, or same `replay_url` when there's no `game_id`, with the
same winner and loser): `200` with `"duplicate": true` and the first report's
`confirmation_id` and `status`. Nothing new is saved and nobody is messaged again, so retrying
is safe.

```json
{
  "success": true,
  "duplicate": true,
  "confirmation_id": 4812,
  "status": "pending",
  "match_id": null,
  "game_id": "fc-game-88412",
  "message": "This game was already reported"
}
```

| Status | Meaning |
|---|---|
| `400` | Missing or bad field (the `error` says which), the same player twice, or an Avatar name Summit doesn't know (`"code": "UNKNOWN_AVATAR"`). |
| `401` | Wrong or missing key. |
| `403` | Not allowed with this key: `source` of `"PSO Ranked"`, or a correction request. |
| `404` | `UNKNOWN_PLAYER`: one of the players has no Summit account. |
| `409` | This `game_id` was already reported with a different winner or players (fix it through a Summit admin); or, for a report with no `game_id` or `replay_url`, the two players already have a report waiting that was sent less than an hour ago; or they have an open Summit queue or bracket game. |
| `500` | Our side failed. Retry later. |

## Check a report

```
GET /api/partner/match-report/4812
GET /api/partner/match-report?game_id=fc-game-88412
X-API-Key: <your-four-cores-key>
```

```json
{
  "success": true,
  "confirmation_id": 4812,
  "game_id": "fc-game-88412",
  "status": "auto_confirmed",
  "recorded": true,
  "match_id": 6120,
  "winner_id": "123456789012345678",
  "loser_id": "1000482916375204",
  "winner_avatar": "Imposter",
  "loser_avatar": "Pathfinder",
  "reported_at": 1765000000,
  "expires_at": 1765086400,
  "decided_at": 1765089000
}
```

| `status` | Meaning |
|---|---|
| `pending` | Waiting for the loser to confirm, or for the 24 hours to pass. |
| `confirmed` | The loser confirmed it. |
| `auto_confirmed` | 24 hours passed with no dispute. |
| `disputed` | The loser disputed it. Nothing is recorded unless a Summit admin decides otherwise. |

- `recorded: true` means the game is on the Summit ranked ladder, and `match_id` is its Summit
  match number. In the rare case a report shows `confirmed` or `auto_confirmed` with
  `recorded: false`, Summit couldn't put it on the ladder; tell us the `confirmation_id`.
- Times are Unix seconds. `decided_at` is when it was confirmed or disputed (`null` while
  pending).
- You only see reports sent with your key. Anything else answers `404`.
- Please check now and then (for example once after 25 hours), not in a tight loop.

## Testing

Add `"test": true` to a report to try it without touching the real ladder:

```json
{
  "success": true,
  "test": true,
  "saved": false,
  "pipeline": "four_cores_ranked",
  "game_id": "fc-game-88412",
  "winner": { "user_id": "123456789012345678", "display_name": "Alice", "avatar": "Imposter" },
  "loser":  { "user_id": "1000482916375204",  "display_name": "Bob",   "avatar": "Pathfinder" },
  "message": "Test only: this ranked report is valid. Nothing was saved and nobody was messaged."
}
```

A test report runs every check a real one does (your key, fields, player IDs, Avatar names,
the same-game check) and gives the same errors, but saves nothing and sends no messages. If the
`game_id` was already reported, the answer is the `duplicate` one, marked `"test": true`. Use
real Summit player IDs (yours, for example) so the player checks pass.

## Getting a result fixed

This key can't change a recorded result. If a game was reported wrong, the players can use
"Change Result" on their Summit profile, or ask a Summit admin.

## Common questions

**How is a player's Avatar found in Avatar-mode seasons?** From `winner_avatar` /
`loser_avatar` if you send them, otherwise from the deck link. See "Avatars" above.

**Can two friends play several ranked games?** Yes. Send a different `game_id` for each game
and each one is held and recorded on its own, even back to back.

**Can we name players by their Four Cores account?** Yes, `fourcores:<your user id>` for any
player who linked Four Cores on Summit. See "Player IDs".

**Can we find out whether a report was confirmed or disputed?** Yes, with "Check a report"
above, by `confirmation_id` or by your `game_id`.

**Is there a test mode?** Yes, `"test": true`. See "Testing" above. Don't use an unrated
`source` for testing: it skips the hold and the Discord message, but it saves a real game on
both players' Summit match history.

**How late can a game be reported?** There's no limit, but Summit has no "played at" field:
the game is dated when Summit records it (after the 24-hour hold), and counts toward whatever
season is running then. Please report games as soon as they finish.

**Can we send a fourcores.gg match address as `replay_url`?** Yes. Summit uses it as the game
id when you don't send `game_id`, so retries are caught. It isn't shown to players. Sending a
proper `game_id` is still best.

**Are fourcores.gg deck links OK?** Yes, they're saved with the game and never shown publicly.
Summit can't read them, so send `winner_avatar` / `loser_avatar`, and send `players[]` with
the cards played for Summit's card stats.

**Draws?** Summit ranked has no draws. Don't report them.
