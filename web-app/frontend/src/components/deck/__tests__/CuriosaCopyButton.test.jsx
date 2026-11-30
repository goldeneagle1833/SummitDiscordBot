import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import CuriosaCopyButton, { curiosaDeckList, CURIOSA_DECK_BUILDER_URL } from '../CuriosaCopyButton'

const cards = [{ name: 'Coy Nixie', qty: 3 }, { name: 'Spring River', qty: 2 }]

describe('curiosaDeckList', () => {
  it('puts the Avatar first in Curiosa bulk format', () => {
    expect(curiosaDeckList('Druid', cards)).toBe('1 Druid\n3 Coy Nixie\n2 Spring River')
  })
  it('leaves out an unknown Avatar', () => {
    expect(curiosaDeckList('Unknown', cards)).toBe('3 Coy Nixie\n2 Spring River')
  })
})

describe('CuriosaCopyButton', () => {
  it('copies the list and opens the deck builder', async () => {
    const open = vi.spyOn(window, 'open').mockImplementation(() => null)
    const writeText = vi.fn().mockResolvedValue()
    Object.assign(navigator, { clipboard: { writeText } })
    render(<CuriosaCopyButton avatarName="Druid" cards={cards} eventUrl="https://sorcerytcg.com/events/abc" />)

    expect(screen.getByText('Event on Curiosa ↗').closest('a')).toHaveAttribute('href', 'https://sorcerytcg.com/events/abc')
    fireEvent.click(screen.getByText('Open in Curiosa deck builder ↗'))

    expect(open).toHaveBeenCalledWith(CURIOSA_DECK_BUILDER_URL, '_blank', 'noopener,noreferrer')
    await waitFor(() => expect(screen.getByText('Deck list copied.')).toBeInTheDocument())
    expect(writeText).toHaveBeenCalledWith('1 Druid\n3 Coy Nixie\n2 Spring River')
    open.mockRestore()
  })

  it('hides the event link when there is none', () => {
    render(<CuriosaCopyButton avatarName="Druid" cards={cards} />)
    expect(screen.queryByText('Event on Curiosa ↗')).toBeNull()
  })
})
