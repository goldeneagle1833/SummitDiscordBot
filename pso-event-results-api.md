# Reporting PSO event games to Summit

Event tables are created by Play Sorcery Online, so Summit has no pairing for
them. Send their results to the same endpoint and key you already use; Summit
records each one as a **Limited** game (Limited Elo, season and lifetime). It
does not count toward anyone's league run.

## Request

`POST /api/report-external-match` with your usual `X-API-Key`.

```json
{
  "pairing_id": "pso-event-<anything unique per game>",
  "winner_id": "123456789012345678",
  "loser_id": "234567890123456789",
  "source": "Sorcery Online",
  "winner_name": "optional",
  "loser_name": "optional",
  "winner_deck_url": "optional",
  "loser_deck_url": "optional",
  "winner_went_first": true,
  "match_time": 1500,
  "replay_url": "optional"
}
```

- `pairing_id` (or `pairingId`) must start with `pso-event-` and be unique per
  game (for example `pso-event-<eventId>-r<round>-t<table>`), max 200 characters.
- `winner_id` / `loser_id`: same player ids as normal reports (Discord id,
  Summit player number, `google_<id>` or verified email).
- `source` is required but any non-empty text works.
- Deck links are optional for event games.
- `winner_went_first` must be true/false if sent. `match_time` is seconds.

## Replies

Recorded (200):
```json
{"success": true, "pipeline": "event", "queue_type": "limited",
 "pairing_id": "pso-event-...", "match_id": 812, "recorded": true,
 "duplicate": false, "message": "Event match recorded as a Limited game"}
```

Same `pairing_id` sent again (200, nothing changes):
```json
{"success": true, "pipeline": "event", "duplicate": true, "recorded": false,
 "match_id": 812, "message": "Match already recorded for this pairing"}
```

Errors:
- 400: missing fields, same player twice, bad `winner_went_first`.
- 404 `UNKNOWN_PLAYER`: a player Summit doesn't know.
- 409: that `pairing_id` was already recorded with a different winner or
  players (ask a Summit admin to correct it).
- 503: Summit's bot is busy or restarting; retry later with the same
  `pairing_id` (retries are safe).
