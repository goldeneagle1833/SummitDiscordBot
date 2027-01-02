# Summit Skill Matching Settings API (for Play Sorcery Online)

Players on sorcererssummit.com can turn on **Skill matching** from their profile
(Queue Settings > Skill matching). When it is on, the Summit bot only pairs them with
players near their lifetime rating. The range starts narrow and widens while they wait.

These endpoints let Play Sorcery Online show and change the same setting inside PSO.
It is one shared setting: a change made in PSO shows on the player's Summit profile,
and a change on the profile shows in PSO. It takes effect on the player's next queue
join (Ranked, Unranked and Casual).

Base URL: `https://sorcererssummit.com`

## How Skill matching works

- Ratings compared: each player's **lifetime rating**, whichever Avatar they queue with.
  Players with no rated games count as 1500.
- The allowed rating gap starts at the player's **starting range** and grows by 10 every
  10 seconds until it reaches their **max range**.
- Defaults: starting range 120, max range 400.
- Limits: starting range 50 to 400, max range from the starting range up to 800, both in
  steps of 10.
- It applies when either player has it on. If both have it on, the pair has to fit both
  players' ranges.
- Summit admins can turn it on for **everyone** in a queue. Then every player in that
  queue uses it except players who turned it off themselves. Turning it off (section 2,
  `skill_match: false`) is how a player opts out.

## Authentication

Send the partner API key in the `X-API-Key` header (the same key PSO already uses for
`/api/report-external-match` and `/api/blocks`). `Authorization: Bearer <key>` also works.

```
X-API-Key: <your-api-key>
```

A missing or wrong key returns `401`:

```json
{ "success": false, "error": "Invalid API key" }
```

## Player IDs

`user_id` is the player's **Discord user ID as a string**, e.g. `"123456789012345678"`,
the same `discordUserId` Summit sends PSO when it opens a table. Send it as a string, not
a JSON number (numbers lose digits). Skill matching is a Discord queue setting, so
players without a Discord login can't use it.

Always use the player's own ID from their PSO login, never an ID someone typed in.

---

## 1. Read the setting: `GET /api/partner/skill-match/<user_id>`

```
GET https://sorcererssummit.com/api/partner/skill-match/123456789012345678
X-API-Key: <your-api-key>
```

### Response `200`

```json
{
  "success": true,
  "user_id": "123456789012345678",
  "skill_match": true,
  "skill_match_everyone": ["ranked"],
  "skill_match_opted_out": false,
  "skill_start_gap": 120,
  "skill_max_gap": 400,
  "limits": {
    "min_start": 50,
    "max_start": 400,
    "largest_max": 800,
    "step": 10,
    "default_start": 120,
    "default_max": 400
  }
}
```

| Field             | Description                                                      |
|-------------------|------------------------------------------------------------------|
| `skill_match`     | `true` if Skill matching is on for this player (they turned it on, or it is on for everyone and they haven't turned it off). Show this on the switch |
| `skill_match_everyone` | Queues where an admin turned it on for everyone: `ranked`, `unranked`, `testing` (Casual) |
| `skill_match_opted_out` | `true` if the player turned it off themselves                |
| `skill_start_gap` | Starting range (rating points either side)                       |
| `skill_max_gap`   | Max range the search widens to                                   |
| `limits`          | Allowed values, to build sliders or pickers                      |

A player who never set it gets `skill_match: false` with the default range (or `true`
while it is on for everyone).
The range is kept when Skill matching is turned off, so it is still there when they turn
it back on.

---

## 2. Change the setting: `POST /api/partner/skill-match`

```
POST https://sorcererssummit.com/api/partner/skill-match
X-API-Key: <your-api-key>
Content-Type: application/json
```

Turn it on with a custom range:

```json
{
  "user_id": "123456789012345678",
  "skill_match": true,
  "skill_start_gap": 100,
  "skill_max_gap": 300
}
```

Turn it off (the range stays saved):

```json
{ "user_id": "123456789012345678", "skill_match": false }
```

| Field             | Required | Description                                                |
|-------------------|----------|------------------------------------------------------------|
| `user_id`         | Yes      | Discord user ID, string                                    |
| `skill_match`     | No*      | `true` or `false`                                          |
| `skill_start_gap` | No*      | Whole number. Send together with `skill_max_gap`           |
| `skill_max_gap`   | No*      | Whole number. Send together with `skill_start_gap`         |

\* Send `skill_match`, the range, or both. Anything left out stays as it is.

Range values are rounded to the nearest 10 and kept inside the limits (for example a
max of 9999 is saved as 800, and a max below the start is raised to the start). The
response shows what was saved, in the same shape as section 1, so PSO can show the
saved values.

### Errors `400`

```json
{ "success": false, "error": "skill_match must be true or false" }
```

- `user_id` missing, not a string, or not a 15-20 digit Discord ID
- neither `skill_match` nor a range sent
- `skill_match` not `true`/`false`
- only one of `skill_start_gap` / `skill_max_gap` sent, or not whole numbers

---

## 3. Estimated wait (optional): `GET /api/partner/skill-match/<user_id>/wait-estimate`

A rough wait time for a range at the player's lifetime rating, next to the wait with
Skill matching off. Same numbers as the estimate on the Summit profile. It reads a
table Summit rebuilds every few days, so it is a quick lookup and fine to call while the
player moves a slider (please debounce, about once per second).

```
GET https://sorcererssummit.com/api/partner/skill-match/123456789012345678/wait-estimate?start=100&max=300&queue=ranked
X-API-Key: <your-api-key>
```

| Query   | Default             | Description                          |
|---------|---------------------|--------------------------------------|
| `start` | player's saved start| Starting range to estimate           |
| `max`   | player's saved max  | Max range to estimate                |
| `queue` | `ranked`            | `ranked`, `unranked` or `testing` (Casual) |

### Response `200`

```json
{
  "success": true,
  "queue": "ranked",
  "rating": 1612,
  "start_gap": 100,
  "max_gap": 300,
  "ready": true,
  "built_at": "2026-12-28T06:00:00+00:00",
  "samples": 5210,
  "days": 14,
  "horizon_seconds": 1800,
  "estimate": { "median_seconds": 22, "p90_seconds": 140, "found_share": 0.97 },
  "without_skill_matching": { "median_seconds": 6, "p90_seconds": 95, "found_share": 0.99 }
}
```

- `estimate` / `without_skill_matching`: median wait, 90th-percentile wait, and the share
  of past queue joins that found a game within `horizon_seconds`. `null` when there is
  not enough data yet; show "No estimate yet".
- `rating`: the lifetime rating the estimate used.

---

## Suggested PSO screen

A "Skill matching" switch in PSO's queue settings, with two sliders (Starting range,
Max range) shown when it is on, using `limits` for the slider ends and step. Load the
setting with section 1, save with section 2 when the player changes it, and show the
section 3 estimate under the sliders.
