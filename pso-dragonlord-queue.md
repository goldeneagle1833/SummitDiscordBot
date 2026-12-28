# New Summit queue: Dragonlord Only

Summit is adding a Dragonlord Only queue. It is off for now and will be switched on from our side.

- Queue type value: `dragonlord` (label "Dragonlord Only", emoji 🐉).
- It shows up in the queue list our status endpoint already returns (`queues[]`), with `deck_mode: "required"` and voice options like the other queues. Every queue in that list now also has a `required_avatar` field: `"Dragonlord"` for this queue, `null` for the rest. If your queue UI builds its buttons from that list, nothing else changes on your side.
- Joining: send `queue_type: "dragonlord"` with a deck link, the same way you join Ranked. We read the deck at join time: its Avatar must be Dragonlord and its collection (sideboard) must hold exactly one Unique Dragon, the champion. If it is not Dragonlord, the join is refused with HTTP 400 and a message like "This queue is Dragonlord only: your deck's Avatar must be Dragonlord. That deck's Avatar is Sparkmage. ..." A deck with no Unique Dragon, or more than one, in its collection gets a 400 that says so. Please show that text to the player. Nice to have: only offer Dragonlord decks in the deck picker for this queue.
- Opening tables: our match-provisioning call sends `queueType: "dragonlord"`. Everything else in the payload (players, deck links, voiceType, turnOrderChooserDiscordUserId) is the same as Ranked. Please accept that value.
- Results: send the result back with `queue_type` / `queueType: "dragonlord"`. Our side checks the reported type against the pairing, so it has to match.
- Ratings: no season or lifetime rating changes. Summit rates these games on its own Dragonlord ladder (one rating per player per champion dragon), shown on sorcererssummit.com and at `GET /api/leaderboard/dragonlord` if you want to show it.

Questions? Ask Bruce.
