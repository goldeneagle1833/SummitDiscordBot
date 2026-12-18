# No contest reports: please send who reported it

Hi Aadu,

Summit now saves every no contest game you report (outcome `no_contest` on `POST /api/matches/<guild>/<pairing>/results`) and shows it on both players' Match History as "No Contest". Nothing about ratings changes.

We're doing this because some players report a no contest and queue again right away to dodge an opponent. To see who is doing it, we need to know which player chose no contest.

**Ask:** on a `no_contest` report, please include the player who reported it:

```json
{
  "queue_type": "ranked",
  "outcome": "no_contest",
  "reporter_id": "<Discord id or Summit player number of the player who chose no contest>"
}
```

- `reporterId` / `reporterDiscordUserId` work too.
- It must be one of the two players at the table; anything else is ignored.
- If both players agreed, send whoever clicked first.
- Leaving it out still works exactly as today; we just can't show who reported it.

No other change is needed on your side. Thanks!
