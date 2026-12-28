import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import ImageLightbox from '@/components/store/ImageLightbox'

describe('ImageLightbox', () => {
  it('closes when the big card is clicked, but product photos stay open', () => {
    const onClose = vi.fn()
    const { unmount } = render(<ImageLightbox images={['/a.png']} alt="Token" onClose={onClose} />)
    fireEvent.click(screen.getByAltText('Token'))
    expect(onClose).not.toHaveBeenCalled()
    unmount()
    render(<ImageLightbox closeOnImage images={['/a.png', '/b.png']} alt="Deck" alts={['Card A', 'Card B']} onClose={onClose} />)
    fireEvent.click(screen.getByAltText('Card A'))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('still steps with the arrows and shows how to browse', () => {
    const onClose = vi.fn()
    render(<ImageLightbox images={['/a.png', '/b.png']} alt="Deck" alts={['Card A', 'Card B']} onClose={onClose} />)
    fireEvent.click(screen.getByLabelText('Next image'))
    expect(screen.getByAltText('Card B')).toBeInTheDocument()
    expect(screen.getByText(/2 \/ 2/)).toBeInTheDocument()
    expect(screen.getByText(/to browse/, { selector: 'span.hidden' })).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
  })
})
