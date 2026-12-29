import { useEffect, useState } from 'react'

const HEADER = 64 + 52 // site top bar + this pill row

/**
 * Sticky pill row for an event page on phones. Each pill opens its folded
 * section (when it has one) and scrolls to it; the pill for the section on
 * screen is highlighted.
 */
export default function EventPills({ items, onPick, label = 'Event sections' }) {
  const [active, setActive] = useState(items[0]?.id)
  const ids = items.map((item) => item.id).join(',')

  useEffect(() => {
    const onScroll = () => {
      const list = ids.split(',')
      let current = list[0]
      for (const id of list) {
        const el = document.getElementById(id)
        if (el && el.getBoundingClientRect().top <= HEADER + 8) current = id
      }
      setActive(current)
    }
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [ids])

  const pick = (item) => {
    onPick?.(item)
    setActive(item.id)
    // Wait a frame so a section that was just opened has its full height.
    requestAnimationFrame(() => {
      const el = document.getElementById(item.id)
      if (!el) return
      window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - HEADER + 4, behavior: 'smooth' })
    })
  }

  // Keep the highlighted pill in view when the row is wider than the screen.
  useEffect(() => {
    const pill = document.querySelector(`[data-event-pill="${active}"]`)
    const row = pill?.parentElement
    if (!pill || !row || row.scrollWidth <= row.clientWidth) return
    row.scrollLeft = pill.offsetLeft - (row.clientWidth - pill.offsetWidth) / 2
  }, [active])

  if (items.length < 2) return null
  return (
    <nav
      aria-label={label}
      className="sticky top-16 z-[890] -mx-4 px-4 py-2 bg-bg-base/95 backdrop-blur border-b border-border flex gap-1.5 overflow-x-auto"
      style={{ scrollbarWidth: 'none' }}
    >
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          onClick={() => pick(item)}
          aria-current={active === item.id ? 'true' : undefined}
          data-track-label={`${label === 'Event sections' ? 'Event' : 'Section'} pill: ${item.label}`}
          data-event-pill={item.id}
          className={`flex-shrink-0 rounded-full border px-3 py-1.5 min-h-[36px] text-[13px] whitespace-nowrap transition-colors ${
            active === item.id
              ? 'bg-brand-blue border-brand-blue text-white'
              : 'bg-bg-surface border-border text-text-secondary hover:text-text-primary'
          }`}
        >
          {item.label}
        </button>
      ))}
    </nav>
  )
}
