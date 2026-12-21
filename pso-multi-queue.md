# Joining several Summit queues at once: what Play Sorcery Online needs

Summit players can wait in more than one queue at the same time (for example Ranked and Casual),
each with its own deck. The first game found takes them out of every queue. The Summit API
already works this way; nothing changes in it. Only the PSO queue screen may need updating.

## What PSO needs to do

1. **Let a queued player join another queue.** While a player waits in one queue, keep the other
   queues' Join buttons (and deck picker) available. Each join is its own call:

   ```
   POST /api/matchmaking/users/{userId}/queues
   {"queue_type": "ranked",  "deck_url": "https://curiosa.io/decks/AAA", "voice": "voice", "duration_minutes": 30}
   POST /api/matchmaking/users/{userId}/queues
   {"queue_type": "testing", "deck_url": "https://curiosa.io/decks/BBB", "voice": "voice", "duration_minutes": 30}
   ```

   Joining a queue the player is already in is refused as before. A different queue is accepted.
2. **Show every joined queue.** `GET /api/matchmaking/users/{userId}/status` returns one entry per
   queue with `"joined": true` on each queue the player is in. Show "Queued" on all of them.
3. **One match ends every queue.** When a match pops (match pop-up / table request), the player is
   already out of all their queues on the Summit side. Clear the queued state on every queue and
   don't send leave calls for the others.
4. **Leave is unchanged.** `DELETE /api/matchmaking/users/{userId}/queues` still takes the player
   out of every queue they are in.

The match uses the deck from the queue it was made in.
