import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import TryBuilderDeckButton, { PSO_PLAY_URL } from '../TryBuilderDeckButton'

const cards = [
  { name: 'Spire', type: 'Site', qty: 2 },
  { name: 'Lightning Bolt', type: 'Magic', qty: 3 },
]

function decklistOf(href) {
  const raw = new URL(href).searchParams.get('decklist')
  return JSON.parse(raw)
}

describe('TryBuilderDeckButton', () => {
  it('links to a Play Sorcery Online table with the list in the link', () => {
    // CompressionStream is missing in jsdom, so the plain JSON link stays
    render(<TryBuilderDeckButton deckName="Test" avatarName="Sparkmage" cards={cards} sideboard={[{ name: 'Frog', qty: 1 }]} />)
    const a = screen.getByTestId('try-builder-deck')
    expect(a.getAttribute('href').startsWith(`${PSO_PLAY_URL}?decklist=`)).toBe(true)
    expect(a.textContent).toContain('Try this Deck')
    expect(decklistOf(a.getAttribute('href'))).toEqual({
      name: 'Test',
      avatar: 'Sparkmage',
      atlas: [['Spire', 2]],
      spellbook: [['Lightning Bolt', 3]],
      collection: [['Frog', 1]],
    })
  })

  it("puts the Dragonlord's Dragon in the collection", () => {
    render(<TryBuilderDeckButton deckName="D" avatarName="Dragonlord" cards={cards} sideboard={[]} champion="Talamh Dreig" />)
    const list = decklistOf(screen.getByTestId('try-builder-deck').getAttribute('href'))
    expect(list.collection).toEqual([['Talamh Dreig', 1]])
  })

  it('hides until the deck has an Avatar and cards', () => {
    render(<TryBuilderDeckButton deckName="E" avatarName="" cards={cards} sideboard={[]} />)
    expect(screen.queryByTestId('try-builder-deck')).toBeNull()
  })
})

describe('withChampion', () => {
  it('adds the dragon once', async () => {
    const { withChampion } = await import('../TryBuilderDeckButton')
    expect(withChampion([{ name: 'Frog', qty: 1 }], 'Talamh Dreig')).toEqual([{ name: 'Frog', qty: 1 }, { name: 'Talamh Dreig', qty: 1 }])
    expect(withChampion([{ name: 'Talamh Dreig', qty: 1 }], 'Talamh Dreig')).toHaveLength(1)
    expect(withChampion(null, null)).toEqual([])
  })
})
