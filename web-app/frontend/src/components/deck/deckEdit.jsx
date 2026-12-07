import { createContext, useContext } from 'react'

/*
 * Deck editing for the shared deck display. When a deck builder wraps a deck
 * view in <DeckEditContext.Provider value={{ onAdd, onRemove }}>, the List rows
 * get − / + on the left and the Visual cards get − / + under them.
 * section is 'main' (spellbook + atlas) or 'collection'.
 */
export const DeckEditContext = createContext(null)
export const useDeckEdit = () => useContext(DeckEditContext)

const btn = 'w-7 h-7 shrink-0 rounded-md border border-border bg-bg-raised text-text-primary text-base leading-none flex items-center justify-center hover:border-secondary hover:text-secondary active:scale-95 transition'

export function QtyButtons({ card, section = 'main', className = '' }) {
  const edit = useDeckEdit()
  if (!edit) return null
  return (
    <span className={`inline-flex items-center gap-1 ${className}`}>
      <button type="button" className={btn} aria-label={`Remove one ${card.name}`}
        onClick={(e) => { e.stopPropagation(); edit.onRemove(card, section) }}>−</button>
      <button type="button" className={btn} aria-label={`Add one ${card.name}`}
        onClick={(e) => { e.stopPropagation(); edit.onAdd(card, section) }}>+</button>
    </span>
  )
}
