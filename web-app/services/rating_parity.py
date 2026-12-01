"""Evenly matched ("rating parity") win rates for Avatars.

A game counts as evenly matched when the two players' ratings at game time
were within EVEN_GAP points of each other. Games against an opponent rated
more than EVEN_GAP below are "vs lower rated", more than EVEN_GAP above are
"vs higher rated". Comparing an Avatar's evenly matched win rate with its
overall one shows how much of its record comes from rating gaps (an Avatar
that mostly beats lower rated players looks stronger than it is).
"""

EVEN_GAP = 100

# Evenly matched games needed before a number is trustworthy
SOLID_GAMES = 200
ROUGH_GAMES = 80


def _empty():
    return {"wins": 0, "losses": 0}


def new_tally():
    return {"overall": _empty(), "even": _empty(), "lower": _empty(), "higher": _empty()}


def add_game(tally, own_rating, opp_rating, won):
    """Count one game from one player's side."""
    key = "wins" if won else "losses"
    tally["overall"][key] += 1
    gap = opp_rating - own_rating
    if abs(gap) <= EVEN_GAP:
        tally["even"][key] += 1
    elif gap < 0:
        tally["lower"][key] += 1
    else:
        tally["higher"][key] += 1


def sample_label(even_games):
    """'solid' / 'rough' / 'thin' for how far to trust the evenly matched rate."""
    if even_games >= SOLID_GAMES:
        return "solid"
    if even_games >= ROUGH_GAMES:
        return "rough"
    return "thin"


def margin_of_error(games):
    """95% margin of error in percentage points for a rate near 50%."""
    if games <= 0:
        return None
    return round(98.0 / games ** 0.5)  # 1.96 * sqrt(0.25 / n) * 100


def _rate(d, overall_total):
    total = d["wins"] + d["losses"]
    return {
        "wins": d["wins"],
        "losses": d["losses"],
        "total": total,
        "win_rate": round(d["wins"] / total * 100, 1) if total else None,
        "share": round(total / overall_total * 100, 1) if overall_total else None,
    }


def summarize(tally):
    """JSON-ready summary of a tally from new_tally()/add_game()."""
    overall_total = tally["overall"]["wins"] + tally["overall"]["losses"]
    out = {k: _rate(tally[k], overall_total) for k in ("overall", "even", "lower", "higher")}
    even_games = out["even"]["total"]
    out["sample"] = sample_label(even_games)
    out["margin"] = margin_of_error(even_games)
    o, e = out["overall"]["win_rate"], out["even"]["win_rate"]
    out["gap_boost"] = round(o - e, 1) if o is not None and e is not None else None
    out["even_gap"] = EVEN_GAP
    return out
