"""US state names and postal codes, and a tidy-up for typed state answers.

Explorer Series applicants type their state by hand, so the same state turns
up as "Michigan", "MI", "mi", "Mich." and so on. `normalize_us_state` turns
any of those into the two-letter code so filters and counts group them.
"""

import difflib

STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii",
    "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine",
    "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska",
    "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
    "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
    "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "PR": "Puerto Rico", "GU": "Guam", "VI": "U.S. Virgin Islands",
    "AS": "American Samoa", "MP": "Northern Mariana Islands",
}

# Country answers that mean the United States. Blank counts too: most
# applicants are American and leave it empty.
US_COUNTRY_NAMES = {
    "", "us", "usa", "u.s.", "u.s.a.", "united states", "united states of america",
    "america", "the united states", "the us", "the usa",
}

# Older abbreviations people still write (AP style and friends).
_EXTRA_FORMS = {
    "ala": "AL", "ariz": "AZ", "ark": "AR", "calif": "CA", "cal": "CA",
    "colo": "CO", "conn": "CT", "del": "DE", "fla": "FL", "ill": "IL",
    "ind": "IN", "kan": "KS", "kans": "KS", "mass": "MA", "mich": "MI",
    "minn": "MN", "miss": "MS", "mont": "MT", "neb": "NE", "nebr": "NE",
    "nev": "NV", "okla": "OK", "ore": "OR", "oreg": "OR", "pa": "PA",
    "penn": "PA", "penna": "PA", "tenn": "TN", "tex": "TX", "wash": "WA",
    "wis": "WI", "wisc": "WI", "wyo": "WY", "washington dc": "DC",
    "washington d c": "DC", "d c": "DC", "dc": "DC",
}


def _key(text: str) -> str:
    """Lowercase, drop dots and commas, squeeze spaces: 'N.Y.' -> 'ny'."""
    cleaned = text.replace(".", " ").replace(",", " ").lower()
    return " ".join(cleaned.split())


_LOOKUP: dict[str, str] = {}
for _code, _name in STATE_NAMES.items():
    _LOOKUP[_code.lower()] = _code
    _LOOKUP[_key(_name)] = _code
_LOOKUP[_key("Virgin Islands")] = "VI"
_LOOKUP.update(_EXTRA_FORMS)


def _country_key(country: str | None) -> str:
    """Letters only, lowercase: 'U.S' -> 'us', 'United States ' -> 'unitedstates'."""
    return "".join(ch for ch in (country or "").lower() if ch.isalpha())


_US_COUNTRY_KEYS = {_country_key(name) for name in US_COUNTRY_NAMES} | {
    "usofa", "unitedstate", "unitedstatesamerica", "americausa", "usamerica",
}


def is_us_country(country: str | None) -> bool:
    """True for any way of writing the United States (or a blank answer).

    Applicants type the country freely, so "U.S", "Usa.", "United States of
    America" and small typos like "Untied States" all count.
    """
    key = _country_key(country)
    if key in _US_COUNTRY_KEYS:
        return True
    return key.startswith(("unitedstat", "unitesstat", "untiedstat", "unitedsat"))


def us_state_code(state: str | None) -> str | None:
    """The two-letter code for a typed US state, or None if it isn't one."""
    if not state or not state.strip():
        return None
    key = _key(state)
    if key in _LOOKUP:
        return _LOOKUP[key]
    # "N Y" / "n.y." -> "ny"
    squeezed = key.replace(" ", "")
    if len(squeezed) == 2 and squeezed in _LOOKUP:
        return _LOOKUP[squeezed]
    return _close_state_name(key)


# Full state names only, for typo matching ("Pennslyvania", "Tennesee").
_NAME_KEYS = {_key(name): code for code, name in STATE_NAMES.items()}
_TYPO_CUTOFF = 0.85   # how close the typed name must be to a real one
_TYPO_MARGIN = 0.1    # and how clearly it beats the next nearest name


def _close_state_name(key: str) -> str | None:
    """A misspelt full state name, when one state is clearly meant.

    Short answers are left alone (too easy to confuse), and so is a typo that
    sits close to two states ("Dakoda" could be North or South).
    """
    if len(key) < 5:
        return None
    scores = sorted(
        ((difflib.SequenceMatcher(None, key, name).ratio(), name) for name in _NAME_KEYS),
        reverse=True,
    )
    (best, name), (runner_up, _) = scores[0], scores[1]
    if best >= _TYPO_CUTOFF and best - runner_up >= _TYPO_MARGIN:
        return _NAME_KEYS[name]
    return None


def normalize_us_state(state: str | None, country: str | None) -> str | None:
    """Two-letter code for a US applicant's state; anything else unchanged.

    Only touches rows whose country is the US (or blank), so a Canadian
    "Ontario" or an Australian "WA" is left exactly as typed.
    """
    if state is None or not is_us_country(country):
        return state
    return us_state_code(state) or state
