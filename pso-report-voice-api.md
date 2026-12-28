# Reporting a no-voice game as voice (Play Sorcery Online)

When a Summit queue game was matched as **no voice** but was played with voice
(the players agreed to it, or both talked in PSO's built-in voice chat), report it
as a voice game by adding one field to the normal result report.

## The field

Add `"voiceType": "voice"` (and optionally `"voiceSource"`) to the result you already send, on either route:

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
  "voiceType": "voice",
  "voiceSource": "pso_voice"
}
```

## Rules Summit applies

- **Only no-voice -> voice.** `"voiceType": "no_voice"`, `voice: false`, or no field
  leaves the game as it was matched. A report never turns a voice game into no voice.
- **No queue check.** Summit takes PSO's word: send it when the players agreed to
  voice, or when both talked in PSO's built-in voice chat, whatever they ticked
  when queueing. Optional `"voiceSource"` (for example `"pso_voice"` or
  `"player_agreed"`) is logged so the cases can be told apart later.
- **Fixing a game already recorded as no-voice:** send the same result report again
  with `"voiceType": "voice"`. Summit answers `duplicate: true` (nothing is recorded
  twice) and still applies the voice change.
- Only for decided results (not no-contest), and not for Limited.
- The voice field never makes a report fail. The result is recorded either way.

## Response

The normal response gets one extra key when you sent the field:

| `voice_update`             | Meaning                                                    |
|----------------------------|------------------------------------------------------------|
| `updated`                  | Game is now a voice game                                   |
| `already_voice`            | It was already matched as voice                            |
| `not_found`                | Pairing not found                                          |
| `limited`                  | Limited game; voice doesn't apply                          |
| `error`                    | Summit couldn't save the change; result still recorded     |

## What changes on Summit

The game counts as a voice game everywhere voice games are counted: the season
top-cut voice-games requirement and the admin voice-game stats. Players don't get a
new Summit voice channel for it, since PSO links them to the Summit Discord instead.
