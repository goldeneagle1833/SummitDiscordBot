# Limited queue: voice / no voice (2026-12-17)

The Limited queue now takes the same voice choice as every other queue.
Nothing new to call: the fields PSO already uses for Ranked now come back
filled in for Limited too.

## Queue status (`GET /api/matchmaking/users/{discordUserId}`)

For the `limited` queue entry:

| Field                      | Before                | Now                                            |
|----------------------------|-----------------------|------------------------------------------------|
| `voice_options`            | `false`               | `true`                                         |
| `voice_choices`            | `[]`                  | `["voice", "no_voice"]` (`["no_voice"]` for website-only players) |
| `voice_flexible_supported` | `false`               | `true` (false for website-only players)        |
| `voice`, `voice_flexible`  | always `null`/`false` | the player's own choice once joined            |

If PSO shows the voice picker whenever `voice_options` is true, Limited gets
it with no change on your side. If the picker was hidden for Limited by
queue type, please show it for Limited the same way as Ranked.

## Joining (`POST /api/matchmaking/users/{discordUserId}/queues`)

`"queue_type": "limited"` now reads `voice` and `voice_flexible` exactly as
Ranked does (they used to be ignored). Left out = voice, as before.

## Pairing

- Voice and no-voice players only pair when they share a choice, same as Ranked.
- The table request (`voice`) and match messages now say voice / no voice for Limited.
- New: two players are never paired again while both are still on the same
  Limited runs (same decks). Once either one finishes that run and starts a
  new one, they can be paired again. No API change; it's on our side.

Result reports for Limited are unchanged (the report-as-voice upgrade still
skips Limited).
