# No contest reasons ("Game not played") – note for Play Sorcery Online

Summit now wants a reason with every "game not played" (`outcome: "no_contest"`) report, so moderators can see why games are being cancelled.

## What to change on PSO

When a player presses **Game not played**, show a required pick list (in this order) plus a free-form text box, and send both back:

| Key (`no_contest_reason`) | Show this label |
|---|---|
| `opponent_no_show` | My opponent didn't show up |
| `opponent_left` | My opponent left or stopped responding |
| `game_broken` | The game broke (bad ruling or bug) and can't be fixed |
| `technical` | Technical problem (couldn't connect, crash) |
| `not_playing` | I didn't want to play this opponent |
| `draw` | The game was a draw |
| `other` | Other (please explain) |

**Free-form reason (`no_contest_note`)**: show a text box under the list for every option, labelled "Tell us more (optional)". It is optional for every reason except **Other**, where it is required. Max 200 characters (longer text is cut). Moderators see it next to the reason on Summit's Mod Tools and in the nightly mod report.

Send it on the existing result call, next to `outcome` and `reporter_id`:

```json
POST /matches/{guild_id}/{pairing_id}/results
{
  "queue_type": "ranked",
  "outcome": "no_contest",
  "reporter_id": "123456789012345678",
  "no_contest_reason": "opponent_no_show",
  "no_contest_note": "waited 5 minutes, they never joined"
}
```

camelCase also works: `noContestReason`, `noContestNote`.

## What Summit sends back

- Accepted: the same 200 response as today.
- Refused: HTTP 400, nothing is recorded and the table stays open. Show `error` to the player and keep the room open:

| `code` | When | `error` (show to player) |
|---|---|---|
| `NO_CONTEST_REASON_NOT_VALID` | `draw` was picked | A draw isn't a no contest. Please finish the game and report the result. |
| `NO_CONTEST_NOTE_REQUIRED` | `other` with no note | Please say briefly why the game wasn't played. |
| `NO_CONTEST_REASON_UNKNOWN` | key not in the list | That reason isn't one of the options. Pick one from the list. |
| `NO_CONTEST_REASON_REQUIRED` | no reason sent (only once Summit switches "required" on) | Pick a reason for reporting this game as not played. |

Every 400 also includes `reasons`: the list above as `[{"key", "label"}]`, so you can build the menu from it.

"The game was a draw" is on purpose: it is never accepted and sends the players back to finish the game.

## Timing

Reports without a reason are still accepted until PSO ships this. Once it's live on PSO, Summit will switch reasons to required, and after that a report with no reason gets `NO_CONTEST_REASON_REQUIRED`.

This works alongside the grace period after pairing: a report during the grace period is still refused with `NO_CONTEST_TOO_EARLY`.
