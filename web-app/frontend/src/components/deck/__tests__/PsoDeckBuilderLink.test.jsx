import { describe, it, expect } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { inflateRawSync } from 'node:zlib'
import PsoDeckBuilderLink, { psoDecklist, psoPlainLink, psoCompactLink, PSO_DECK_BUILDER_URL } from '../PsoDeckBuilderLink'

const cards = [
  { name: 'Coy Nixie', qty: 3, type: 'Minion' },
  { name: 'Spring River', qty: 2, type: 'Site' },
  { name: 'Spring River', qty: 1, type: 'Site' },
  { name: 'Druid', qty: 1, type: 'Avatar' },
  { name: 'Blink', qty: 0, type: 'Magic' },
]
const collection = [{ name: 'Dispel', qty: 2, type: 'Magic' }]

const decodeCompact = (href) => {
  const value = new URL(href).searchParams.get('decklist')
  expect(value.startsWith('z.')).toBe(true)
  return JSON.parse(inflateRawSync(Buffer.from(value.slice(2), 'base64url')).toString())
}

describe('psoDecklist', () => {
  it('splits sites into the atlas, adds copies, leaves out the Avatar card and empty rows', () => {
    expect(psoDecklist({ deckName: 'Nixie Druid', avatarName: 'Druid', cards, collection })).toEqual({
      name: 'Nixie Druid',
      avatar: 'Druid',
      atlas: [['Spring River', 3]],
      spellbook: [['Coy Nixie', 3]],
      collection: [['Dispel', 2]],
    })
  })

  it('takes Curiosa-style spellbook and atlas lists with quantity or one row per copy', () => {
    const list = psoDecklist({
      avatarName: 'Sorcerer',
      spellbook: [{ name: 'Fireball', quantity: 2 }, { name: 'Fireball' }],
      atlas: [{ name: 'Wasteland', quantity: 4 }],
      collection: [{ name: 'Dispel', quantity: 1 }],
    })
    expect(list).toEqual({
      avatar: 'Sorcerer',
      atlas: [['Wasteland', 4]],
      spellbook: [['Fireball', 3]],
      collection: [['Dispel', 1]],
    })
  })

  it('drops an unknown Avatar and an empty collection', () => {
    const list = psoDecklist({ avatarName: 'Unknown', cards })
    expect(list).not.toHaveProperty('avatar')
    expect(list).not.toHaveProperty('collection')
    expect(list).not.toHaveProperty('name')
  })
})

describe('PSO links', () => {
  it('builds the plain link on the deck builder (not /play)', () => {
    const list = psoDecklist({ avatarName: 'Druid', cards })
    const url = new URL(psoPlainLink(list))
    expect(url.origin + url.pathname).toBe(PSO_DECK_BUILDER_URL)
    expect(JSON.parse(url.searchParams.get('decklist'))).toEqual(list)
  })

  it('builds the compact z. link that decodes back to the same list', async () => {
    const list = psoDecklist({ deckName: 'Nixie Druid', avatarName: 'Druid', cards, collection })
    const href = await psoCompactLink(list)
    expect(href.startsWith(PSO_DECK_BUILDER_URL + '?decklist=z.')).toBe(true)
    expect(decodeCompact(href)).toEqual(list)
  })
})

describe('PsoDeckBuilderLink', () => {
  it('renders a new-tab link that ends up in the compact form', async () => {
    render(<PsoDeckBuilderLink deckName="Nixie Druid" avatarName="Druid" cards={cards} collection={collection} />)
    const link = screen.getByText('Open in PSO deck builder ↗').closest('a')
    expect(link).toHaveAttribute('target', '_blank')
    await waitFor(() => expect(link.getAttribute('href')).toContain('decklist=z.'))
    expect(decodeCompact(link.getAttribute('href')).spellbook).toEqual([['Coy Nixie', 3]])
  })

  it('shows nothing when there is no deck', () => {
    render(<PsoDeckBuilderLink avatarName="Unknown" cards={[]} />)
    expect(screen.queryByText('Open in PSO deck builder ↗')).toBeNull()
  })
})
