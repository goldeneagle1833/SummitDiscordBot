# Players without Discord in the Summit queue: matchmaking API changes for Play Sorcery Online

Players who sign in to sorcererssummit.com with **email or Google only** (no Discord) can now
join the Summit queue through Play Sorcery Online. Discord players see no change at all.

## Who they are

Every email or Google player has a **Summit player number**: 16 digits, starting with `1000`
(for example `1000482913570264`). It can never be a Discord id. Look it up with
`POST /api/partner/summit-account {"email": "..."}`, which returns it as `summit_user_id`.
If the same email also has a Discord login, you get the Discord id instead, so keep using that.

## What PSO needs to do

1. **Queue them by their Summit player number.** Use it wherever you use a Discord id today:
   - `GET  /api/matchmaking/users/{summitUserId}/status`
   - `POST /api/matchmaking/users/{summitUserId}/queues`
   - `DELETE /api/matchmaking/users/{summitUserId}/queues`
   - `POST /api/matchmaking/users/{summitUserId}/results/{resultId}/ack`
2. **Accept the number back when Summit opens the table.** In
   `POST /api/internal/summit-matchmaking/matches`, a player without Discord has their number in
   `discordUserId` (so seat links come back keyed the same way), plus two new fields:

   ```json
   {
     "discordUserId": "1000482913570264",
     "summitUserId": "1000482913570264",
     "hasDiscord": false,
     "displayName": "Pat",
     "deckUrl": "https://curiosa.io/decks/..."
   }
   ```

   Discord players get exactly the same entry as before, with no new fields. In your reply,
   return the seat under `discordUserId` as you do now. `summitUserId` is accepted too.
3. **Report results as you do now.** `POST /api/matchmaking/matches/{guildId}/{pairingId}/results` takes the
   Summit player number in `reporterId` / `winnerId` / `loserId` / `turnOrderChooserId`, and the
   table request's `firstPlayerDiscordUserId` can be a Summit player number too.
   For these players the result you send is the only report. They have no Discord match card.

Optional: send `"display_name"` in the join body. It's used only when the player hasn't set a
name on the website yet.

## Status and join behaviour

- `status` now includes `"account": "website"` for these players (`"discord"` for everyone else).
  `membership` is `"member"` for them. A number the website never handed out still gets
  `"not_member"`, and a join with it is refused with 403.
- **Voice is Discord only**, so their voice options are `voice_choices: ["no_voice"]`,
  `default_voice: "no_voice"` and `voice_flexible_supported: false`. Any `voice` they send is
  joined as `no_voice`. They pair with no-voice players and with voice-first, no-voice-OK players.
  Please show them the queue without the voice question.
- Pairing blocks, admin pairing bans and the Ranked games minimum all apply to them, the same as
  for Discord players.

## What happens on the Summit side

- Pairing announcements in Discord show their name in bold with no ping.
- They get no Discord DMs. PSO's match pop-up and seat link are how they find their game.
- When paired with a Discord player, the Discord player always gets the report buttons. If that
  player presses Report, the bot tells them PSO reports the result automatically.
