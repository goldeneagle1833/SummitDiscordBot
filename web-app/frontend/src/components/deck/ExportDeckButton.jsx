import { useEffect, useRef, useState } from 'react'
import { deckListText } from '@/utils/deckLegality'
import { trackBuilder } from '@/api/deckBuilder'

/** Export ▾ : copy the deck list as text, or download it as a .txt file. */
export default function ExportDeckButton({ name = '', avatarName = '', cards = [], sideboard = [] }) {
  const [open, setOpen] = useState(false)
  const [done, setDone] = useState('')
  const ref = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    const off = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', off)
    return () => document.removeEventListener('mousedown', off)
  }, [open])

  const text = () => deckListText({ name, avatarName, cards, sideboard })
  const flash = (msg) => { setDone(msg); setOpen(false); setTimeout(() => setDone(''), 1800) }

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text())
      flash('Copied ✓')
      trackBuilder('export', 'copy')
    } catch {
      flash('Copy failed')
    }
  }
  const download = () => {
    const blob = new Blob([text()], { type: 'text/plain' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${(name || 'deck').replace(/[^\w\- ]+/g, '').trim() || 'deck'}.txt`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    flash('Downloaded ✓')
    trackBuilder('export', 'download')
  }

  const item = 'block w-full text-left px-3 py-2 text-sm text-text-primary hover:bg-secondary/10 hover:text-secondary'
  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        className="text-sm px-3 py-1.5 rounded-lg border border-border bg-bg-raised/80 text-text-primary hover:text-secondary hover:border-secondary whitespace-nowrap"
      >
        {done || 'Export ▾'}
      </button>
      {open && (
        <div role="menu" className="absolute right-0 mt-1 w-44 bg-bg-surface border border-border rounded-lg shadow-lg py-1 z-40">
          <button type="button" role="menuitem" className={item} onClick={copy}>Copy deck list</button>
          <button type="button" role="menuitem" className={item} onClick={download}>Download .txt</button>
        </div>
      )}
    </div>
  )
}
