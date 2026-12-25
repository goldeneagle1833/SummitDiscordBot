# "Game not played": 2-minute wait after pairing

Hi Aadu,

Players are reporting "game not played" about 30 seconds after a pairing when their opponent hasn't joined the room yet, then queuing again. Someone who stepped away for a glass of water loses their game (one player says up to 30% of his games some days).

**What Summit does now:** a `no_contest` report on `POST /api/matches/<guild>/<pairing>/results` sent less than **2 minutes** after the pairing is refused with:

```
HTTP 409
Retry-After: 87
{
  "error": "Give your opponent a chance to join: \"game not played\" can't be reported until 2 minutes after pairing. Try messaging them on Discord: https://discord.com/users/123456789012345678",
  "code": "NO_CONTEST_TOO_EARLY",
  "retry_after_seconds": 87,
  "grace_seconds": 120,
  "opponent_id": "123456789012345678",
  "opponent_discord_url": "https://discord.com/users/123456789012345678"
}
```

- `opponent_discord_url` (and the link in `error`) is only there when the opponent uses a Discord login and you sent `reporter_id`. It's `null` for email/Google-only players. Please show it as a tappable "Message them on Discord" link.
- The pairing stays open on our side, so the game can still be played and reported normally.
- The player who reported it (both players, if `reporter_id` isn't sent) can't join a queue until the 2 minutes are up. Joins in that time are refused with a message saying how long is left.
- Real results (`decided`) are not affected, even inside the 2 minutes.
- After 2 minutes, `no_contest` works exactly as today.

**Asks:**

1. Hide or grey out the "game not played" button for the first 2 minutes of a Summit table, ideally with a countdown ("Opponent has 1:27 to join"). That's the best experience; the 409 is the safety net.
2. If you get `NO_CONTEST_TOO_EARLY`, keep the table open and show the player the `error` text (and the Discord link) instead of closing the room. You can resend the report after `retry_after_seconds`.
3. Please keep sending `reporter_id` on `no_contest` so only the player who reported it has to wait, not their opponent.

Thanks!
