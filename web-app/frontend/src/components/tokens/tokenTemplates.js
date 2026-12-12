/*
 * Summit Token Creator: everything that decides how a token looks.
 *
 * PROOF OF CONCEPT. The frame, colours and text layout
 * here are PLACEHOLDERS until Summit's own are designed. To swap one in:
 *   - a new format  -> add an entry to FORMATS (its `layout` names a draw
 *                      function in drawToken.js, or add one there)
 *   - frame artwork -> put a PNG in /static/images/token-creator/ and set
 *                      `overlay` on the format; it is drawn over the art
 *   - colours       -> FRAME_COLORS / ELEMENTS below
 *   - text layout   -> TEXT_LAYOUT (positions/sizes per format)
 *
 * Threshold symbols and the power bursts are Summit's own artwork
 * (Bruce 2026-12-10), in /static/images/token-creator/.
 * Nothing here is Sorcery: Contested Realm artwork.
 */

// Poker size with bleed at 300 dpi (same template as the printed tokens).
// Portrait size; landscape cards swap the two (drawToken cardDims).
export const CARD_W = 816
export const CARD_H = 1110
// Keep text inside this line (print safe area)
export const SAFE = { left: 66, top: 66, right: CARD_W - 66, bottom: CARD_H - 66 }

export const FONTS = {
  title: '"Fantaisie Artistique", "Almendra", Georgia, serif',
  body: '"EB Garamond", Georgia, serif',
  bodyBold: '"EB Garamond SemiBold", "EB Garamond", Georgia, serif',
  number: '"Cinzel", Georgia, serif',
}

// Font files the canvas needs before it can draw text (self-hosted; Cinzel and
// EB Garamond are OFL; Fantaisie Artistique is the printed tokens' title font)
export const FONT_FACES = [
  { family: 'Fantaisie Artistique', src: '/static/fonts/FantaisieArtistique.woff2', weight: '400' },
  { family: 'EB Garamond', src: '/static/fonts/EBGaramond-Medium.woff2', weight: '500' },
  { family: 'EB Garamond SemiBold', src: '/static/fonts/EBGaramond-SemiBold.woff2', weight: '600' },
  { family: 'Cinzel', src: '/static/fonts/Cinzel.woff2', weight: '400 900' },
]

export const FORMATS = [
  {
    id: 'full-art',
    label: 'Full art',
    hint: 'Art fills the card, name on a dark fade',
    layout: 'fullArt',
    overlay: null,
  },
  {
    id: 'banner',
    label: 'Banner',
    hint: 'Power and threshold on a banner from the top, text in a glass box',
    layout: 'banner',
    overlay: null,
  },
]

// Frame colour: the fade / panel / band colour. `ink` is the text colour on it.
export const FRAME_COLORS = [
  { id: 'night', label: 'Night', fill: '#0e1428', ink: '#f4eede' },
  { id: 'parchment', label: 'Parchment', fill: '#e8dcc0', ink: '#2a2116' },
  { id: 'ember', label: 'Ember', fill: '#3a1410', ink: '#f6e6d2' },
  { id: 'forest', label: 'Forest', fill: '#13261a', ink: '#eef0dc' },
  { id: 'stone', label: 'Stone', fill: '#2c2f36', ink: '#eceae4' },
]

// Element colours match the site; used to tint the player's logo when asked
export const ELEMENTS = [
  { id: 'none', label: 'None', color: '#ece8dc' },
  { id: 'air', label: 'Air', color: '#dfe4ec' },
  { id: 'earth', label: 'Earth', color: '#a8682c' },
  { id: 'fire', label: 'Fire', color: '#d63428' },
  { id: 'water', label: 'Water', color: '#2f7fd8' },
]

// Summit's own threshold symbols, in the order they're drawn
export const THRESHOLD_SYMBOLS = [
  { id: 'air', label: 'Air', src: '/static/images/token-creator/threshold/air.png' },
  { id: 'earth', label: 'Earth', src: '/static/images/token-creator/threshold/earth.png' },
  { id: 'fire', label: 'Fire', src: '/static/images/token-creator/threshold/fire.png' },
  { id: 'water', label: 'Water', src: '/static/images/token-creator/threshold/water.png' },
]
export const MAX_THRESHOLD_EACH = 3
export const MAX_THRESHOLD_TOTAL = 5

// What sits behind the power number. Bursts are one-colour shapes (white
// PNG + alpha) tinted with the element colour.
export const POWER_BACKS = [
  { id: 'logo', label: 'My logo' },
  { id: 'burst-1', label: 'Burst', src: '/static/images/token-creator/burst-1.png' },
  { id: 'burst-2', label: 'Star burst', src: '/static/images/token-creator/burst-2.png' },
  { id: 'none', label: 'Nothing' },
]

// PLACEHOLDER text layout (canvas pixels). The name and text sit in the
// bottom quarter of the card (Bruce 2026-12-09).
export const TEXT_LAYOUT = {
  // portrait 816 x 1110: bottom quarter starts at y 832. Top corner: power,
  // threshold in a column under it. Bottom, centred, top to bottom: name,
  // type line, divider, rules, then the artist credit on its own line.
  fullArt: {
    fadeTop: 680,
    name: { y: 866, size: 100 },
    typeLine: { y: 928, size: 26 },
    divider: { y: 956, half: 150 },
    rules: { y: 990, size: 34, lineGap: 1.15, width: 560, maxLines: 1 },
    power: { y: 160, inset: 160, size: 112, markWidth: 180, threshold: { size: 52, gap: 10 } },
    credit: { y: 1034, size: 20 },
  },
  // landscape 1110 x 816 (site tokens): bottom quarter starts at y 612
  fullArtLandscape: {
    fadeTop: 450,
    name: { y: 626, size: 72 },
    typeLine: { y: 670, size: 22 },
    divider: { y: 690, half: 150 },
    rules: { y: 714, size: 26, lineGap: 1.15, width: 700, maxLines: 1 },
    power: { y: 150, inset: 150, size: 100, markWidth: 160, threshold: { size: 42, gap: 8 } },
    credit: { y: 742, size: 17 },
  },
  // Banner frame: panel y/h; name/type/rules/credit y are from the panel top
  banner: {
    panel: { y: 836, w: 684, h: 208 },
    name: { y: -50, size: 96 },
    typeLine: { y: 40, size: 28 },
    divider: { y: 64, half: 140 },
    rules: { y: 96, size: 30, lineGap: 1.15, width: 600, maxLines: 2 },
    credit: { y: 182, size: 17 },
    banner: { inset: 92, width: 112, rodY: 60, top: 84, powerBlock: 136, numberY: 146, size: 76, sym: 42, symGap: 10, tail: 40 },
  },
  bannerLandscape: {
    panel: { y: 600, w: 900, h: 150 },
    name: { y: -40, size: 72 },
    typeLine: { y: 30, size: 22 },
    divider: { y: 48, half: 140 },
    rules: { y: 74, size: 24, lineGap: 1.15, width: 800, maxLines: 2 },
    credit: { y: 134, size: 15 },
    banner: { inset: 120, width: 96, rodY: 52, top: 72, powerBlock: 112, numberY: 124, size: 64, sym: 36, symGap: 8, tail: 32 },
  },
}

// Parts of the card the player can move and resize (Layout section, or
// drag on the card). x / y are card pixels from the normal spot, size is %.
// Power moves its logo/burst and threshold with it; those two also move on
// their own, relative to the power.
export const LAYOUT_PARTS = [
  { id: 'name', label: 'Name' },
  { id: 'typeLine', label: 'Type line' },
  { id: 'rules', label: 'Rules text' },
  { id: 'power', label: 'Power' },
  { id: 'back', label: 'Logo / burst' },
  { id: 'threshold', label: 'Threshold' },
  { id: 'credit', label: 'Artist credit' },
  { id: 'fade', label: 'Bottom fade / box', noX: true, noSize: true },
]
export const ADJUST_SIZE_MIN = 30
export const ADJUST_SIZE_MAX = 250
export const NO_ADJUST = { x: 0, y: 0, size: 100 }

/** A part's move/size, with defaults filled in. */
export function getAdjust(token, id) {
  return { ...NO_ADJUST, ...(token?.adjust?.[id] || {}) }
}

export const DEFAULT_TOKEN = {
  format: 'full-art',
  orientation: 'portrait', // or 'landscape' (site tokens)
  frameColor: 'night',
  element: 'none',
  name: 'Token',
  typeLine: 'A Summit community token',
  rules: '',
  power: '1',
  showPower: true,
  powerSide: 'right',
  // behind the power: the player's logo, a Summit burst, or nothing
  powerBack: 'logo',
  logoSize: 100,
  logoOpacity: 70,
  logoTint: false,
  threshold: { air: 0, earth: 0, fire: 0, water: 0 },
  artist: '',
  // per-part move/size: { name: { x, y, size }, ... } (LAYOUT_PARTS)
  adjust: {},
  // art edit
  zoom: 1,
  offsetX: 0,
  offsetY: 0,
  brightness: 100,
  flip: false,
}

export const byId = (list, id) => list.find((x) => x.id === id) || list[0]
