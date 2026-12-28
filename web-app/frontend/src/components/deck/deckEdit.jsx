import { createContext, useContext } from 'react'

/*
 * Deck editing for the shared deck display. When a deck builder wraps a deck
 * view in <DeckEditContext.Provider value={{ onAdd, onRemove }}>, the List rows
 * get − / + on the left and the Visual cards get − / + under them.
 * section is 'main' (spellbook + atlas) or 'collection'.
 */
export const DeckEditContext = createContext(null)
export const useDeckEdit = () => useContext(DeckEditContext)

// Summit style: round, no fill, light outline
export const roundBtn = 'w-7 h-7 shrink-0 rounded-full border border-text-muted/40 bg-transparent text-text-primary text-base leading-none flex items-center justify-center hover:border-secondary hover:text-secondary active:scale-95 transition disabled:opacity-30 disabled:hover:border-text-muted/40 disabled:hover:text-text-primary'

/** − count + : the copies of a card in the deck, with buttons either side. */
export function QtyStepper({ name, count, onAdd, onRemove, className = '' }) {
  return (
    <span className={`inline-flex items-center gap-1.5 ${className}`}>
      <button type="button" className={roundBtn} aria-label={`Remove one ${name}`} disabled={!count}
        onClick={(e) => { e.stopPropagation(); onRemove() }}>−</button>
      <span className="min-w-[1.25rem] text-center text-sm tabular-nums text-text-primary" data-testid="qty">{count}</span>
      <button type="button" className={roundBtn} aria-label={`Add one ${name}`}
        onClick={(e) => { e.stopPropagation(); onAdd() }}>+</button>
    </span>
  )
}

/** The stepper for a card in a deck view; nothing when the view isn't being edited. */
export function QtyButtons({ card, section = 'main', className = '' }) {
  const edit = useDeckEdit()
  if (!edit) return null
  return (
    <QtyStepper
      name={card.name}
      count={Number(card.qty ?? card.quantity) || 0}
      onAdd={() => edit.onAdd(card, section)}
      onRemove={() => edit.onRemove(card, section)}
      className={className}
    />
  )
}
