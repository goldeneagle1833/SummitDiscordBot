import { describe, it, expect, vi } from 'vitest'

vi.mock('@/api/deckBuilder', () => ({}))
vi.mock('@/api/cards', () => ({}))

import { savePayload, fromSaved } from '../DeckBuilderBuild'

describe('deck builder save payload', () => {
  it('turns a builder deck into the saved deck shape and back', () => {
    const deck = {
      name: ' Zoo ',
      avatarName: 'Elementalist',
      cards: [{ name: 'Kettletop Leprechaun', qty: 4, type: 'Minion' }, { name: 'Spring River', quantity: 2, type: 'Site' }],
      sideboard: [{ name: 'Wild Boars', qty: 1 }],
    }
    const p = savePayload(deck)
    expect(p.name).toBe('Zoo')
    expect(p.avatar).toEqual({ name: 'Elementalist', quantity: 1, type: 'Avatar' })
    expect(p.mainboard.map((c) => [c.name, c.quantity, c.qty])).toEqual([['Kettletop Leprechaun', 4, 4], ['Spring River', 2, 2]])
    expect(p.sideboard[0].quantity).toBe(1)

    const back = fromSaved({ id: 3, name: 'Zoo', avatar: p.avatar, mainboard: p.mainboard, sideboard: p.sideboard })
    expect(back).toMatchObject({ name: 'Zoo', avatarName: 'Elementalist', savedId: 3 })
    expect(back.cards).toHaveLength(2)
  })

  it('saves a deck with no Avatar as null', () => {
    expect(savePayload({ name: '', cards: [] }).avatar).toBeNull()
    expect(savePayload({ name: '', cards: [] }).name).toBe('Untitled deck')
  })
})

import { isUniqueDragon, CHAMPION_AVATAR } from '../DeckBuilderBuild'

describe('Dragonlord champion', () => {
  it('only Unique Dragon minions can be the champion', () => {
    expect(isUniqueDragon({ type: 'Minion', rarity: 'Unique', sub_types: 'Dragon' })).toBe(true)
    expect(isUniqueDragon({ type: 'Minion', rarity: 'Unique', sub_types: 'Dragon, Spirit' })).toBe(true)
    expect(isUniqueDragon({ type: 'Minion', rarity: 'Elite', sub_types: 'Dragon' })).toBe(false)
    expect(isUniqueDragon({ type: 'Artifact', rarity: 'Unique', sub_types: 'Relic' })).toBe(false)
    expect(isUniqueDragon({ type: 'Minion', rarity: 'Unique', sub_types: 'Dragonfly' })).toBe(false)
  })

  it('saves and loads the champion with the Avatar, only for Dragonlord', () => {
    const p = savePayload({ name: 'D', avatarName: CHAMPION_AVATAR, champion: 'Adtonitum', cards: [] })
    expect(p.avatar.champion).toBe('Adtonitum')
    expect(fromSaved({ id: 1, avatar: p.avatar }).champion).toBe('Adtonitum')
    expect(savePayload({ name: 'D', avatarName: 'Sparkmage', champion: 'Adtonitum', cards: [] }).avatar.champion).toBeUndefined()
  })
})
