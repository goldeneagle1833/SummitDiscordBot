/*
 * Save / load a token's settings as a small JSON file (Bruce 2026-12-10).
 * Only the settings go in the file: colours, text, power, threshold, layout
 * moves/sizes and the art zoom. The pictures stay on the player's device and
 * are never put in the file.
 */
import {
  DEFAULT_TOKEN, ELEMENTS, FORMATS, FRAME_COLORS, LAYOUT_PARTS, POWER_BACKS, THRESHOLD_SYMBOLS,
  MAX_THRESHOLD_EACH, MAX_THRESHOLD_TOTAL, ADJUST_SIZE_MIN, ADJUST_SIZE_MAX,
} from './tokenTemplates'

export const SETTINGS_KIND = 'summit-token-settings'
export const SETTINGS_VERSION = 1

export function settingsFileName(name) {
  const base = String(name || 'token').trim().replace(/[^A-Za-z0-9 _-]+/g, '').replace(/\s+/g, '-').slice(0, 60)
  return `${base || 'token'}-token-settings.json`
}

export function exportSettings(token) {
  return JSON.stringify({ kind: SETTINGS_KIND, version: SETTINGS_VERSION, token }, null, 2)
}

const num = (v, lo, hi, dflt) => {
  const n = Number(v)
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : dflt
}
const str = (v, max, dflt) => (typeof v === 'string' ? v.slice(0, max) : dflt)
const oneOf = (list, v, dflt) => (list.some((x) => x.id === v) ? v : dflt)

/**
 * Read a settings file's text. Returns a full token (unknown or bad values
 * fall back to the defaults) or throws an Error with a message to show.
 */
export function importSettings(textIn) {
  let data
  try {
    data = JSON.parse(textIn)
  } catch {
    throw new Error('That file is not a token settings file.')
  }
  if (!data || data.kind !== SETTINGS_KIND || typeof data.token !== 'object' || !data.token) {
    throw new Error('That file is not a token settings file.')
  }
  const t = data.token
  const d = DEFAULT_TOKEN
  const threshold = {}
  let total = 0
  for (const sym of THRESHOLD_SYMBOLS) {
    const n = Math.min(Math.round(num(t.threshold?.[sym.id], 0, MAX_THRESHOLD_EACH, 0)), MAX_THRESHOLD_TOTAL - total)
    threshold[sym.id] = n
    total += n
  }
  const adjust = {}
  for (const part of LAYOUT_PARTS) {
    const a = t.adjust?.[part.id]
    if (!a || typeof a !== 'object') continue
    adjust[part.id] = {
      x: part.noX ? 0 : num(a.x, -1200, 1200, 0),
      y: num(a.y, -1200, 1200, 0),
      size: part.noSize ? 100 : num(a.size, ADJUST_SIZE_MIN, ADJUST_SIZE_MAX, 100),
    }
  }
  return {
    ...d,
    format: oneOf(FORMATS, t.format, d.format),
    orientation: t.orientation === 'landscape' ? 'landscape' : 'portrait',
    frameColor: oneOf(FRAME_COLORS, t.frameColor, d.frameColor),
    element: oneOf(ELEMENTS, t.element, d.element),
    name: str(t.name, 40, d.name),
    typeLine: str(t.typeLine, 60, d.typeLine),
    rules: str(t.rules, 160, d.rules),
    artist: str(t.artist, 40, d.artist),
    power: str(t.power, 3, d.power),
    showPower: typeof t.showPower === 'boolean' ? t.showPower : d.showPower,
    powerSide: t.powerSide === 'left' ? 'left' : 'right',
    powerBack: oneOf(POWER_BACKS, t.powerBack, d.powerBack),
    logoSize: num(t.logoSize, 40, 160, d.logoSize),
    logoOpacity: num(t.logoOpacity, 10, 100, d.logoOpacity),
    logoTint: typeof t.logoTint === 'boolean' ? t.logoTint : d.logoTint,
    threshold,
    adjust,
    zoom: num(t.zoom, 0.05, 4, d.zoom),
    offsetX: num(t.offsetX, -5000, 5000, 0),
    offsetY: num(t.offsetY, -5000, 5000, 0),
    brightness: num(t.brightness, 50, 150, d.brightness),
    flip: t.flip === true,
  }
}
