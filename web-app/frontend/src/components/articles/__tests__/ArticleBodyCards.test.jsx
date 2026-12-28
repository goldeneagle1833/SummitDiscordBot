import { describe, it, expect } from 'vitest'
import { screen, fireEvent } from '@testing-library/react'
import { renderWithRouter } from '@/test/test-utils'
import { ArticleBody } from '@/components/articles/ArticleBits'

const cards = { "hunter's lodge": { name: "Hunter's Lodge", image: 'lodge.webp' } }

describe('ArticleBody card names', () => {
  it('opens the card from its bold name and leaves other bold text alone', () => {
    renderWithRouter(<ArticleBody html={'<p>Play <strong>Hunter\u2019s Lodge,</strong> and <strong>mulligan</strong></p>'} cards={cards} />)
    fireEvent.click(screen.getByText('mulligan'))
    expect(screen.queryByRole('dialog')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /Lodge/ }))
    expect(screen.getByRole('dialog', { name: "Hunter's Lodge" })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'See the card page' })).toHaveAttribute('href', "/card/Hunter's%20Lodge")
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('renders the article untouched with no card list', () => {
    renderWithRouter(<ArticleBody html="<p><strong>Druid</strong></p>" />)
    expect(screen.queryByRole('button')).toBeNull()
  })
})
