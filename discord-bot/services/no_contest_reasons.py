"""Reasons a player gives when reporting a Play Sorcery Online table as "game not played".

PSO shows these as options on its no contest button and sends the key back as
``no_contest_reason`` (plus ``no_contest_note`` for "other"). The reason is saved
with the no contest game so moderators can see why games were cancelled, for
example someone who keeps cancelling against one Avatar.

PSO's screen enforces what's required; Summit doesn't refuse a report for a
missing reason or note. "The game was a draw" is a decoy: a draw is not a no contest, so that choice
is refused and the players are told to finish the game instead.
"""

# key -> label shown to players and moderators, in the order PSO should show them
REASONS = {
    "opponent_no_show": "My opponent didn't show up",
    "opponent_left": "My opponent left or stopped responding",
    "game_broken": "The game broke (bad ruling or bug) and can't be fixed",
    "technical": "Technical problem (couldn't connect, crash)",
    "not_playing": "I didn't want to play this opponent",
    "other": "Other (please explain)",
}

# Shown as options but never accepted: key -> message sent back to the player
DECOY_REASONS = {
    "draw": (
        "The game was a draw",
        "A draw isn't a no contest. Please finish the game and report the result.",
    ),
}

# Shorter wording for moderators (mod channel report, Mod Tools)
MOD_LABELS = {
    "opponent_no_show": "Opponent didn't show up",
    "opponent_left": "Opponent left or stopped responding",
    "game_broken": "Game broke (ruling or bug)",
    "technical": "Technical problem",
    "not_playing": "Didn't want to play this opponent",
    "other": "Other",
}

NOTE_MAX_LENGTH = 200


class NoContestReasonError(ValueError):
    """The no contest report can't be accepted as sent."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def reason_options():
    """Every option PSO should show, decoys included, in order."""
    options = [{"key": k, "label": v} for k, v in REASONS.items()]
    # The decoy sits before "Other" so it looks like any other choice
    decoys = [{"key": k, "label": label} for k, (label, _msg) in DECOY_REASONS.items()]
    return options[:-1] + decoys + options[-1:]


def reason_label(key):
    """Moderator wording for a saved reason (None when no reason was given)."""
    if not key:
        return None
    return MOD_LABELS.get(key) or str(key).replace("_", " ").capitalize()


def normalize_reason(raw_reason, raw_note=None):
    """Tidy a reported reason. Returns (key or None, note or None).

    PSO's screen decides what is required (a reason, a note for "other");
    Summit only refuses the "draw" decoy. Any other key, even one not in
    the list, is saved as sent so a new PSO option is never lost.
    """
    key = str(raw_reason or "").strip().lower().replace("-", "_").replace(" ", "_")[:40] or None
    note = " ".join(str(raw_note or "").split())[:NOTE_MAX_LENGTH] or None
    if key in DECOY_REASONS:
        raise NoContestReasonError("NO_CONTEST_REASON_NOT_VALID", DECOY_REASONS[key][1])
    return key, note
