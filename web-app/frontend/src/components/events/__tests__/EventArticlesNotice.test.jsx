import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import EventArticlesNotice from '../EventArticlesNotice'

const FOLDER = 'Cold Foil Heros 3 30 2026'
const show = (articles) => render(
  <MemoryRouter><EventArticlesNotice folder={FOLDER} articles={articles} /></MemoryRouter>,
)

describe('EventArticlesNotice', () => {
  it('always offers a tournament report for this event', () => {
    show([])
    const link = screen.getByRole('link', { name: 'Write a tournament report' })
    expect(link.getAttribute('href')).toBe(`/articles/new?event=${encodeURIComponent(FOLDER)}`)
    expect(screen.getByText('Did you play this event?')).toBeTruthy()
    expect(screen.queryByText(/article about this tournament/)).toBeNull()
  })

  it('lists published reports above the button', () => {
    show([{ id: 4, slug: 'my-run', title: 'My run', author_name: 'Ira' }])
    expect(screen.getByText("There's an article about this tournament")).toBeTruthy()
    expect(screen.getByRole('link', { name: 'My run' }).getAttribute('href')).toBe('/articles/4-my-run')
  })
})
