import { describe, it, expect } from 'vitest'
import { checkDeck, parseDeckText, buildDeckText, splitMainboard } from '@/utils/deckRules'

const card = (name, type, rarity = 'Ordinary', quantity = 1) => ({ name, type, rarity, quantity })
const AVATAR = card('Sparkmage', 'Avatar', 'Unique')

describe('checkDeck', () => {
  it('passes a legal deck', () => {
    const mainboard = [
      ...Array.from({ length: 15 }, (_, i) => card(`Spell ${i}`, 'Minion', 'Ordinary', 4)),
      ...Array.from({ length: 10 }, (_, i) => card(`Site ${i}`, 'Site', 'Ordinary', 3)),
    ]
    const res = checkDeck({ avatar: AVATAR, mainboard, sideboard: [card('Extra', 'Magic')] })
    expect(res.counts).toEqual({ spellbook: 60, atlas: 30, collection: 1 })
    expect(res.problems).toEqual([])
    expect(res.legal).toBe(true)
  })

  it('flags size, avatar, collection and copy limits', () => {
    const res = checkDeck({
      avatar: null,
      mainboard: [card('Big Unique', 'Minion', 'Unique', 2), card('Elite One', 'Magic', 'Elite', 2)],
      sideboard: [card('Elite One', 'Magic', 'Elite', 1), card('Filler', 'Minion', 'Ordinary', 10)],
    })
    expect(res.legal).toBe(false)
    const text = res.problems.join('\n')
    expect(text).toMatch(/Pick an Avatar/)
    expect(text).toMatch(/Spellbook needs at least 60/)
    expect(text).toMatch(/Atlas needs at least 30/)
    expect(text).toMatch(/Collection can hold at most 10/)
    expect(text).toMatch(/Big Unique: 2 copies, Unique cards allow 1/)
    // Copies in the Collection count too
    expect(text).toMatch(/Elite One: 3 copies, Elite cards allow 2/)
  })
})

describe('parseDeckText', () => {
  const all = [AVATAR, card('Avatar of Air', 'Minion', 'Elite'), card('Raging Taurus', 'Minion'), card('Arid Desert', 'Site'), card("Lucky Charm", 'Artifact')]

  it('reads counts, headings, avatars and unknown lines', () => {
    const text = `Avatar (1)
1 Sparkmage

Spellbook (2)
2x Raging Taurus
1 Avatar of Air
Atlas
4 arid desert
Collection:
Lucky Charm
3 Not A Card`
    const res = parseDeckText(text, all)
    expect(res.avatar.name).toBe('Sparkmage')
    expect(res.mainboard.map((c) => [c.name, c.quantity])).toEqual([['Raging Taurus', 2], ['Avatar of Air', 1], ['Arid Desert', 4]])
    expect(res.sideboard.map((c) => [c.name, c.quantity])).toEqual([['Lucky Charm', 1]])
    expect(res.unknown).toEqual(['3 Not A Card'])
  })

  it('merges repeated lines and finds the avatar without a heading', () => {
    const res = parseDeckText('1 Sparkmage\n2 Raging Taurus\n1 Raging Taurus', all)
    expect(res.avatar.name).toBe('Sparkmage')
    expect(res.mainboard).toHaveLength(1)
    expect(res.mainboard[0].quantity).toBe(3)
  })
})

describe('buildDeckText', () => {
  it('puts the Avatar first, then Spellbook, then Atlas, and leaves out the Collection', () => {
    const mainboard = [card('Arid Desert', 'Site', 'Ordinary', 4), card('Raging Taurus', 'Minion', 'Ordinary', 2)]
    expect(splitMainboard(mainboard).atlas).toHaveLength(1)
    expect(buildDeckText({ avatar: AVATAR, mainboard, sideboard: [card('X', 'Magic')] }))
      .toBe('1 Sparkmage\n2 Raging Taurus\n4 Arid Desert')
  })
})
