"""Favorite / Least Favorite card pick counts from profile showcases.

Counts only, never who picked what. Shared by the admin Favorite Card Picks
section and the public Fun Stats page.
"""

from collections import Counter

FIELDS = ("favorite_card", "least_favorite_card")


def pick_counts() -> dict:
    """{field: Counter(card name -> players who picked it)} for both fields."""
    from repositories.user_profiles import UserProfileRepository

    counts = {field: Counter() for field in FIELDS}
    for showcase in UserProfileRepository().all_showcases():
        for field, counter in counts.items():
            card = showcase.get(field)
            if isinstance(card, dict) and card.get("name"):
                counter[card["name"]] += 1
    return counts


def ranked_rows(counter: Counter, min_count: int = 1) -> list[dict]:
    """Cards picked at least min_count times, most picked first, with art."""
    from utils.card_images import resolve_card_image

    return [
        {"name": name, "count": n, "image": resolve_card_image(name)}
        for name, n in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0].lower()))
        if n >= min_count
    ]
