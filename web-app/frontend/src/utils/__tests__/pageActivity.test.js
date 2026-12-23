import { describe, it, expect, vi, afterEach } from 'vitest'
import { clickLabel, createPageActivityTracker, deviceFor, isExcluded, pageKey } from '../pageActivity'

function setup() {
  let t = 1000
  const sent = []
  const tracker = createPageActivityTracker({ sid: 's1', send: (b) => sent.push(b), now: () => t })
  return { tracker, sent, tick: (ms) => { t += ms } }
}

describe('pageActivity', () => {
  let tracker
  afterEach(() => tracker?.stop())

  it('names pages, keeping only the store tab from the query', () => {
    expect(pageKey('/store', '?storefront=coaching&coach=7')).toBe('/store?storefront=coaching')
    expect(pageKey('/cards/', '?q=x')).toBe('/cards')
    expect(pageKey('/', '')).toBe('/')
    expect(isExcluded('/admin/views')).toBe(true)
    expect(isExcluded('/store/checkout')).toBe(true)
    expect(isExcluded('/store')).toBe(false)
    expect(isExcluded('/mediocre')).toBe(false)
    expect(deviceFor(390)).toBe('phone')
    expect(deviceFor(800)).toBe('tablet')
    expect(deviceFor(1366)).toBe('desktop')
  })

  it('labels clicks without ever reading what was typed', () => {
    document.body.innerHTML = `
      <button id="b"><span id="inner">Book   coaching</span></button>
      <input id="i" type="text" aria-label="Search" value="secret words" />
      <div id="d">plain text</div>
      <a id="a" href="/cards"></a>
      <div data-no-track><button id="hidden">Private</button></div>`
    expect(clickLabel(document.getElementById('inner'))).toBe('Book coaching')
    expect(clickLabel(document.getElementById('i'))).toBe('text field: Search')
    expect(clickLabel(document.getElementById('d'))).toBe('(not a link or button) text "plain text"')
    expect(clickLabel(document.getElementById('a'))).toBe('link to /cards')
    expect(clickLabel(document.getElementById('hidden'))).toBe('')
  })

  it('names backdrops, pointer-cursor elements, dropdowns and dead clicks', () => {
    document.body.innerHTML = `
      <div id="backdrop" data-track-label="Close image viewer (backdrop)">
        <button id="x" aria-label="Close image viewer">x</button>
        <span id="count">1 / 40</span>
      </div>
      <div id="tile" style="cursor: pointer"><span id="tileText">Imposter</span></div>
      <span>Event:</span><select id="ev"><option>All Events</option></select>
      <select id="sorted" aria-label="Sort by"><option>Score</option></select>
      <img id="card" alt="The Pallid Bust" />
      <div id="editor" contenteditable="true"><p id="typed">my private draft</p></div>
      <section id="empty"><div><p>a</p><p>b</p><p>c</p></div></section>`
    const $ = (id) => document.getElementById(id)
    expect(clickLabel($('backdrop'))).toBe('Close image viewer (backdrop)')
    expect(clickLabel($('count'))).toBe('Close image viewer (backdrop)')
    expect(clickLabel($('x'))).toBe('Close image viewer')
    expect(clickLabel($('tileText'))).toBe('Imposter')
    expect(clickLabel($('ev'))).toBe('select field: Event')
    expect(clickLabel($('sorted'))).toBe('select field: Sort by')
    expect(clickLabel($('card'))).toBe('(not a link or button) image "The Pallid Bust"')
    expect(clickLabel($('typed'))).toBe('(not a link or button) text editor')
    expect(clickLabel($('empty'))).toBe('(not a link or button) empty space')
    expect(clickLabel(document.body)).toBe('(not a link or button) empty space')
  })

  it('times each page, sends the next page, and skips private pages', () => {
    const s = setup()
    tracker = s.tracker
    tracker.setPage('/store')
    s.tick(12000)
    document.body.innerHTML = '<button id="b">Tokens</button>'
    document.getElementById('b').dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 10, clientY: 20 }))
    tracker.setPage('/store?storefront=coaching')
    expect(s.sent).toHaveLength(1)
    expect(s.sent[0]).toMatchObject({ page: '/store', seconds: 12, next_page: '/store?storefront=coaching', sid: 's1' })
    expect(s.sent[0].clicks).toHaveLength(1)
    expect(s.sent[0].clicks[0].label).toBe('Tokens')

    s.tick(3000)
    tracker.setPage('/admin/views')
    expect(s.sent[1]).toMatchObject({ page: '/store?storefront=coaching', seconds: 3, next_page: '/admin/views' })
    s.tick(5000)
    tracker.setPage('/cards')
    expect(s.sent).toHaveLength(2) // nothing sent for the admin page
  })

  it('stops the clock while the tab is hidden and marks leaving', () => {
    const s = setup()
    tracker = s.tracker
    tracker.setPage('/cards')
    s.tick(4000)
    const vis = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
    document.dispatchEvent(new Event('visibilitychange'))
    expect(s.sent.at(-1)).toMatchObject({ page: '/cards', seconds: 4, left_site: true })
    s.tick(60000) // away: not counted
    vis.mockReturnValue('visible')
    document.dispatchEvent(new Event('visibilitychange'))
    s.tick(2000)
    tracker.setPage('/')
    expect(s.sent.at(-1)).toMatchObject({ page: '/cards', seconds: 6, next_page: '/' })
    expect(s.sent.at(-1).visit_id).toBe(s.sent[0].visit_id)
    vis.mockRestore()
  })
})
