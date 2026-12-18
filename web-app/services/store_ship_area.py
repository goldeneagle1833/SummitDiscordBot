"""Where the store ships: the continental US (lower 48 states + DC).

Stripe Checkout can only limit shipping by country, so the store checks
the state itself: the buyer picks their state before payment (refused
here if we don't ship there), Stripe shows the same rule beside its
address form, and a paid order whose Stripe address is outside the area
gets flagged for the store admins (services/store_checkout.py).

To change where we ship, edit NO_SHIP_STATES below. Everything else
(checkout check, buyer wording, Store Admin flag) follows it.
"""

# Two-letter codes Stripe uses for US addresses (states, DC, territories,
# military mail). Names are what buyers see in the state picker.
US_REGIONS = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii",
    "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "PR": "Puerto Rico", "GU": "Guam", "VI": "U.S. Virgin Islands",
    "AS": "American Samoa", "MP": "Northern Mariana Islands",
    "UM": "U.S. Minor Outlying Islands", "FM": "Micronesia",
    "MH": "Marshall Islands", "PW": "Palau",
    "AA": "Armed Forces Americas", "AE": "Armed Forces Europe",
    "AP": "Armed Forces Pacific",
}

# We don't ship to these. Remove a code to start shipping there again.
NO_SHIP_STATES = {
    "AK", "HI",                                    # Alaska, Hawaii
    "PR", "GU", "VI", "AS", "MP", "UM",            # US territories
    "FM", "MH", "PW",                              # Freely associated states
    "AA", "AE", "AP",                              # Military APO/FPO/DPO
}

SHIP_STATES = {code: name for code, name in US_REGIONS.items()
               if code not in NO_SHIP_STATES}

AREA_LABEL = "Continental US"
AREA_DETAIL = (
    "We ship to the lower 48 states and DC only. We can't ship to Alaska, "
    "Hawaii, US territories, military (APO/FPO) addresses, or outside the US."
)
REFUSED_MESSAGE = (
    "Sorry, we can't ship there. The store ships to the continental US only "
    "(the lower 48 states and DC)."
)


def ship_area() -> dict:
    """The shipping area, for the store pages to show and the state picker."""
    return {
        "label": AREA_LABEL,
        "detail": AREA_DETAIL,
        "states": [{"code": c, "name": n}
                   for c, n in sorted(SHIP_STATES.items(), key=lambda kv: kv[1])],
    }


def clean_state(value) -> str:
    return (value or "").strip().upper()


def state_ships(state) -> bool:
    """True when we ship to this US state code."""
    return clean_state(state) in SHIP_STATES


def address_ships(address: dict | None) -> bool:
    """True when a saved/collected address is inside the shipping area.

    An address with no state at all (old orders, or Stripe sent none) is
    not judged here: only a known outside address returns False.
    """
    if not address:
        return True
    country = clean_state(address.get("country") or "US")
    if country != "US":
        return False
    state = clean_state(address.get("state"))
    return not state or state in SHIP_STATES


def order_outside_area(order: dict) -> bool:
    """True for an order whose shipping address is outside the area."""
    return not address_ships({
        "country": order.get("ship_country"),
        "state": order.get("ship_state"),
    })
