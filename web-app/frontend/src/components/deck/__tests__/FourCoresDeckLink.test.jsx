import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import PsoDeckBuilderLink, { psoDecklist } from '../PsoDeckBuilderLink'
import { fourCoresList, fourCoresLink, FOUR_CORES_IMPORT_URL } from '../FourCoresDeckLink'

const cards = [
  { name: 'Coy Nixie', qty: 3, type: 'Minion' },
  { name: 'Spring River', qty: 3, type: 'Site' },
  { name: 'Druid', qty: 1, type: 'Avatar' },
]
const collection = [{ name: 'Dispel', qty: 2, type: 'Magic' }]

const setPhone = (phone) => {
  window.matchMedia = vi.fn().mockImplementation((query) => ({
    matches: phone, media: query, addEventListener: () => {}, removeEventListener: () => {},
  }))
}

afterEach(() => { delete window.matchMedia })

describe('Four Cores list', () => {
  it('writes count + name lines under Avatar / Spellbook / Atlas / Collection', () => {
    const list = psoDecklist({ deckName: 'Nixie Druid', avatarName: 'Druid', cards, collection })
    expect(fourCoresList(list)).toBe(
      'Avatar\n1 Druid\nSpellbook\n3 Coy Nixie\nAtlas\n3 Spring River\nCollection\n2 Dispel',
    )
  })

  it('builds the import link with name, list and an https source only', () => {
    const list = psoDecklist({ deckName: 'Nixie Druid', avatarName: 'Druid', cards })
    const url = new URL(fourCoresLink(list, { source: 'https://sorcererssummit.com/deck-rec/5' }))
    expect(url.origin + url.pathname).toBe(FOUR_CORES_IMPORT_URL)
    expect(url.searchParams.get('name')).toBe('Nixie Druid')
    expect(url.searchParams.get('source')).toBe('https://sorcererssummit.com/deck-rec/5')
    expect(url.searchParams.get('list')).toContain('3 Coy Nixie')
    expect(new URL(fourCoresLink(list, { source: 'http://x' })).searchParams.has('source')).toBe(false)
    expect(new URL(fourCoresLink(list)).searchParams.has('source')).toBe(false)
  })
})

describe('deck open links by device', () => {
  it('computer: PSO is the main link, Four Cores is the small one', () => {
    setPhone(false)
    render(<PsoDeckBuilderLink deckName="Nixie Druid" avatarName="Druid" cards={cards} />)
    expect(screen.getByText('Open in PSO deck builder ↗')).toBeTruthy()
    expect(screen.getByText('or Four Cores ↗').closest('a').getAttribute('href')).toContain('fourcores.gg/deck/import')
  })

  it('phone: Four Cores is the main link, PSO is the small one', () => {
    setPhone(true)
    render(<PsoDeckBuilderLink deckName="Nixie Druid" avatarName="Druid" cards={cards} />)
    const main = screen.getByText('Open in Four Cores ↗').closest('a')
    expect(main).toHaveAttribute('target', '_blank')
    expect(screen.getByText('or PSO ↗').closest('a').getAttribute('href')).toContain('playsorceryonline.com')
  })
})
