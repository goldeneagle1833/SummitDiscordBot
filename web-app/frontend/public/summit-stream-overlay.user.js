// ==UserScript==
// @name         Summit Stream Overlay (PSO card hover)
// @namespace    https://sorcererssummit.com/
// @version      1.1.0
// @description  Sends the Play Sorcery Online card under your mouse to the Sorcerers Summit OBS overlay.
// @match        https://playsorceryonline.com/*
// @match        https://playsorcery.online/*
// @match        https://www.playsorceryonline.com/*
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @connect      sorcererssummit.com
// @run-at       document-idle
// @downloadURL  https://sorcererssummit.com/summit-stream-overlay.user.js
// @updateURL    https://sorcererssummit.com/summit-stream-overlay.user.js
// ==/UserScript==

/*
 * How it works: PSO draws every card as a normal page element with the card's
 * name on it (image alt text / label). When the mouse rests on a card for a
 * moment, this script posts that name to sorcererssummit.com with your overlay
 * key, and the OBS overlay shows the card with Summit stats. It only reads
 * the page; it never clicks or changes anything in PSO.
 *
 * It sends both hovers and clicks; the control page's "Show a card when"
 * setting decides which ones pop up (hover = mouse rests on it, click =
 * only when you click it).
 *
 * Alt+O pauses / resumes. Tampermonkey menu: set the key, pause.
 */
(function () {
  'use strict'

  const API = 'https://sorcererssummit.com/api/stream-overlay/hover'
  const DWELL_MS = 220 // mouse must rest this long on a card
  const REFRESH_MS = 3000 // re-send while still hovering, so the card stays up
  const SKIP = /^(card back|face ?down|hidden card|deck|cemetery|atlas|spellbook|graveyard)$/i

  let paused = GM_getValue('paused', false)
  let current = null // name under the mouse
  let lastSent = { name: null, at: 0 }
  let dwellTimer = null
  let failures = 0

  function key() {
    return GM_getValue('overlayKey', '')
  }

  function askKey() {
    const k = window.prompt('Summit Stream Overlay: paste your overlay key (from sorcererssummit.com/stream-overlay/control)', key())
    if (k !== null) {
      GM_setValue('overlayKey', k.trim())
      toast(k.trim() ? 'Overlay key saved' : 'Overlay key cleared')
    }
  }

  function setPaused(p) {
    paused = p
    GM_setValue('paused', p)
    toast(p ? 'Summit overlay paused (Alt+O to resume)' : 'Summit overlay on')
  }

  GM_registerMenuCommand('Set overlay key', askKey)
  GM_registerMenuCommand('Pause / resume card pop-ups', () => setPaused(!paused))

  document.addEventListener('keydown', (e) => {
    if (e.altKey && (e.key === 'o' || e.key === 'O')) {
      e.preventDefault()
      setPaused(!paused)
    }
  }, true)

  // --- reading the card name ------------------------------------------------

  function clean(text) {
    if (!text) return null
    const t = String(text).replace(/\s+/g, ' ').trim()
    if (t.length < 2 || t.length > 80 || SKIP.test(t)) return null
    return t
  }

  function nameFromElement(el) {
    if (!el || el.nodeType !== 1) return null
    if (el.tagName === 'IMG') return clean(el.getAttribute('alt'))
    if (el.getAttribute('role') === 'img') return clean(el.getAttribute('aria-label'))
    return null
  }

  function cardNameAt(target) {
    let el = target
    for (let depth = 0; el && depth < 8; depth++, el = el.parentElement) {
      const direct = nameFromElement(el)
      if (direct) return direct
      // A card on the table or in a hand: the name is on its image or label
      if (el.hasAttribute && (el.hasAttribute('data-tabletop-object-id') || el.hasAttribute('data-card-id'))) {
        const img = el.querySelector('img[alt]:not([alt=""]), [role="img"][aria-label]')
        return nameFromElement(img) || clean(el.getAttribute('aria-label'))
      }
    }
    return null
  }

  // --- sending --------------------------------------------------------------

  function send(name, via = 'hover') {
    const k = key()
    if (!k) return
    if (via === 'hover') lastSent = { name, at: Date.now() }
    GM_xmlhttpRequest({
      method: 'POST',
      url: API,
      headers: { 'Content-Type': 'application/json', 'X-Overlay-Key': k },
      data: JSON.stringify({ card: name, via }),
      timeout: 5000,
      onload: (res) => {
        if (res.status === 401) {
          toast('Summit overlay key is wrong. Tampermonkey menu > Set overlay key')
        } else if (res.status >= 400) {
          failures++
        } else {
          failures = 0
        }
      },
      onerror: () => { failures++ },
      ontimeout: () => { failures++ },
    })
    if (failures === 5) toast('Summit overlay: cannot reach sorcererssummit.com')
  }

  document.addEventListener('mouseover', (e) => {
    if (paused) return
    const name = cardNameAt(e.target)
    if (name === current) return
    current = name
    clearTimeout(dwellTimer)
    if (!name) return
    dwellTimer = setTimeout(() => {
      if (current === name && (lastSent.name !== name || Date.now() - lastSent.at > REFRESH_MS)) send(name)
    }, DWELL_MS)
  }, true)

  // A click on a card always sends it (it never stops PSO's own click)
  document.addEventListener('pointerdown', (e) => {
    if (paused || e.button !== 0) return
    const name = cardNameAt(e.target)
    if (name) send(name, 'click')
  }, true)

  // Mouse left the PSO window: stop keeping the card up
  document.documentElement.addEventListener('mouseleave', () => { current = null; clearTimeout(dwellTimer) })

  setInterval(() => {
    if (!paused && current && current === lastSent.name && Date.now() - lastSent.at > REFRESH_MS) send(current)
  }, 1000)

  // --- tiny on-page notice (only on setup, pause and errors) ---------------

  function toast(text) {
    const box = document.createElement('div')
    box.textContent = text
    box.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:2147483647;'
      + 'background:#0d1117;color:#ffd700;border:1px solid #ffd700;border-radius:8px;padding:8px 14px;'
      + 'font:14px system-ui,sans-serif;box-shadow:0 4px 16px rgba(0,0,0,.5);pointer-events:none'
    document.body.appendChild(box)
    setTimeout(() => box.remove(), 2500)
  }

  if (!key()) setTimeout(askKey, 1500)
})()
