# Reporting a no-voice game as voice (Play Sorcery Online)

When a Summit queue game was matched as **no voice**, but one of the players queued
saying they were willing to play voice, PSO can ask the no-voice player if they'll
play with voice (and link them to the Summit Discord). If they say yes, report the
game as a voice game by adding one field to the normal result report.

## The field

Add `"voiceType": "voice"` to the result you already send, on either route:

- `POST /api/matches/<guild_id>/<pairing_id>/results` (matchmaking result callback)
- `POST /api/report-external-match` for a Summit-paired game

`voice_type: "voice"` and `voice: true` are accepted too. This is the same
`voiceType` value Summit sends PSO when it opens the table.

```json
{
  "queueType": "ranked",
  "outcome": "decided",
  "winnerId": "123456789012345678",
  "loserId": "987654321098765432",
  "voiceType": "voice"
}
```

## Rules Summit applies

- **Only no-voice -> voice.** `"voiceType": "no_voice"`, `voice: false`, or no field
  leaves the game as it was matched. A report never turns a voice game into no voice.
- **At least one player must have queued willing to voice** (their last queue join
  before the pairing ticked the voice box, alone or with no-voice). Otherwise the game
  stays no-voice. PSO is trusted to have asked the other player first.
- Only for decided results (not no-contest), and not for Limited.
- The voice field never makes a report fail. The result is recorded either way.

## Response

The normal response gets one extra key when you sent the field:

| `voice_update`             | Meaning                                                    |
|----------------------------|------------------------------------------------------------|
| `updated`                  | Game is now a voice game                                   |
| `already_voice`            | It was already matched as voice                            |
| `no_voice_willing_player`  | Neither player queued willing to voice; stays no-voice     |
| `not_found`                | Pairing not found                                          |
| `error`                    | Summit couldn't save the change; result still recorded     |

## What changes on Summit

The game counts as a voice game everywhere voice games are counted: the season
top-cut voice-games requirement and the admin voice-game stats. Players don't get a
new Summit voice channel for it, since PSO links them to the Summit Discord instead.
