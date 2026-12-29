import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import BottomTabBar, { TAB_SECTIONS } from '../BottomTabBar'

const show = (path = '/', props = {}) => render(
  <MemoryRouter initialEntries={[path]}>
    <BottomTabBar onOpenMenu={() => {}} isNew={() => false} {...props} />
  </MemoryRouter>,
)

describe('BottomTabBar', () => {
  it('has Home, Decks, Stats, Ranked and Menu, and no Play button', () => {
    show()
    expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '/')
    for (const name of ['Decks', 'Stats', 'Ranked', 'Menu']) {
      expect(screen.getByRole('button', { name })).toBeInTheDocument()
    }
    expect(screen.queryByText(/play/i)).toBeNull()
  })

  it('opens a tab list with that section\'s pages', () => {
    show()
    fireEvent.click(screen.getByRole('button', { name: 'Ranked' }))
    const dialog = screen.getByRole('dialog', { name: 'Ranked' })
    const hrefs = [...dialog.querySelectorAll('a')].map((a) => a.getAttribute('href'))
    expect(hrefs).toEqual(TAB_SECTIONS.Ranked.map((l) => l.to))
  })

  it('Menu and "Everything else" open the full menu', () => {
    const onOpenMenu = vi.fn()
    show('/', { onOpenMenu })
    fireEvent.click(screen.getByRole('button', { name: 'Menu' }))
    fireEvent.click(screen.getByRole('button', { name: 'Decks' }))
    fireEvent.click(screen.getByRole('button', { name: /Everything else/ }))
    expect(onOpenMenu).toHaveBeenCalledTimes(2)
  })

  it('stays out of the way on the Life Counter', () => {
    const { container } = show('/life-counter')
    expect(container).toBeEmptyDOMElement()
  })
})
