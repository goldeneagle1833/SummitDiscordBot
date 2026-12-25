# No contest reasons ("Game not played") – note for Play Sorcery Online

Summit now wants a reason with every "game not played" (`outcome: "no_contest"`) report, so moderators can see why games are being cancelled.

## What to change on PSO

When a player presses **Game not played**, show a pick list (in this order) plus a free-form text box, and send both back:

| Key (`no_contest_reason`) | Show this label |
|---|---|
| `opponent_no_show` | My opponent didn't show up |
| `opponent_left` | My opponent left or stopped responding |
| `game_broken` | The game broke (bad ruling or bug) and can't be fixed |
| `technical` | Technical problem (couldn't connect, crash) |
| `not_playing` | I didn't want to play this opponent |
| `draw` | The game was a draw |
| `other` | Other (please explain) |

**Free-form reason (`no_contest_note`)**: show a text box under the list for every option, labelled "Tell us more (optional)". PSO decides what's required on its screen (we suggest: a reason must be picked, and the box is required for **Other**). Summit never refuses a report for a missing reason or note. Max 200 characters (longer text is cut). Moderators see it next to the reason on Summit's Mod Tools and in the nightly mod report.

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
- Refused: only the decoy. If `no_contest_reason` is `draw`, Summit returns HTTP 400 with `code: "NO_CONTEST_REASON_NOT_VALID"` and `error: "A draw isn't a no contest. Please finish the game and report the result."`. Nothing is recorded and the table stays open: show `error` to the player and keep the room open. The 400 also includes `reasons`, the option list as `[{"key", "label"}]`.
- A missing reason, a missing note, or a key that isn't in the list is still accepted and saved as sent.

"The game was a draw" is on purpose: it is never accepted and sends the players back to finish the game.

## Timing

Summit accepts these fields now. Reports without them keep working, so PSO can ship this whenever it's ready.

This works alongside the grace period after pairing: a report during the grace period is still refused with `NO_CONTEST_TOO_EARLY`.
