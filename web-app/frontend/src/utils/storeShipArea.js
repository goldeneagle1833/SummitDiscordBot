// Where the store ships. The server (services/store_ship_area.py) owns the
// list and sends it as `ship_area`; these are only shown if that's missing.
export const SHIP_AREA_HEADLINE = 'Continental US shipping only.'

export const DEFAULT_SHIP_AREA = {
  label: 'Continental US',
  detail:
    "We ship to the lower 48 states and DC only. We can't ship to Alaska, Hawaii, "
    + 'US territories, military (APO/FPO) addresses, or outside the US.',
  states: [],
}
