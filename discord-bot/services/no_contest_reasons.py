"""Reasons a player gives when reporting a Play Sorcery Online table as "game not played".

PSO shows these as options on its no contest button and sends the key back as
``no_contest_reason`` (plus ``no_contest_note`` for "other"). The reason is saved
with the no contest game so moderators can see why games were cancelled, for
example someone who keeps cancelling against one Avatar.

"The game was a draw" is a decoy: a draw is not a no contest, so that choice
is refused and the players are told to finish the game instead.
"""

import config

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


def reason_required():
    """Refuse no contest reports with no reason. Off until PSO sends one."""
    return bool(getattr(config, "NO_CONTEST_REASON_REQUIRED", False))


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


def normalize_reason(raw_reason, raw_note=None, *, required=None):
    """Check a reported reason. Returns (key or None, note or None).

    Raises NoContestReasonError for a decoy, an unknown key, "other" with no
    note, or (when reasons are required) no reason at all.
    """
    required = reason_required() if required is None else required
    key = str(raw_reason or "").strip().lower().replace("-", "_").replace(" ", "_")
    note = " ".join(str(raw_note or "").split())[:NOTE_MAX_LENGTH] or None
    if not key:
        if required:
            raise NoContestReasonError(
                "NO_CONTEST_REASON_REQUIRED",
                "Pick a reason for reporting this game as not played.",
            )
        return None, note
    if key in DECOY_REASONS:
        raise NoContestReasonError("NO_CONTEST_REASON_NOT_VALID", DECOY_REASONS[key][1])
    if key not in REASONS:
        raise NoContestReasonError(
            "NO_CONTEST_REASON_UNKNOWN",
            "That reason isn't one of the options. Pick one from the list.",
        )
    if key == "other" and not note:
        raise NoContestReasonError(
            "NO_CONTEST_NOTE_REQUIRED",
            "Please say briefly why the game wasn't played.",
        )
    return key, note
