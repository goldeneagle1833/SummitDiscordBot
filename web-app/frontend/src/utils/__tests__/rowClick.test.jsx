import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { rowClick, rowLink } from '../rowClick'

describe('rowClick', () => {
  it('runs for plain cells and leaves links and buttons alone', () => {
    const go = vi.fn()
    render(<table><tbody><tr onClick={rowClick(go)}><td>1700</td><td><a href="#x">Alice</a><button type="button"><span>Go</span></button></td></tr></tbody></table>)
    fireEvent.click(screen.getByText('Alice'))
    fireEvent.click(screen.getByText('Go'))
    expect(go).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText('1700'))
    expect(go).toHaveBeenCalledTimes(1)
  })

  it('opens the page, or a new tab with Ctrl held', () => {
    const navigate = vi.fn()
    window.scrollTo = vi.fn()
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    render(<div onClick={rowLink(navigate, '/player/1')}>row</div>)
    fireEvent.click(screen.getByText('row'))
    expect(navigate).toHaveBeenCalledWith('/player/1')
    fireEvent.click(screen.getByText('row'), { ctrlKey: true })
    expect(open).toHaveBeenCalledWith('/player/1', '_blank', 'noopener')
    expect(navigate).toHaveBeenCalledTimes(1)
  })
})
