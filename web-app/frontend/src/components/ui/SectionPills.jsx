import { useEffect, useState } from 'react'
import EventPills from '@/components/events/EventPills'

const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

/**
 * Sticky pill row for long pages on phones. It finds the sections itself:
 * any element marked data-pill="Label" on the page becomes a pill, in page
 * order, and keeps up as sections appear (lazy data, a different view).
 */
export default function SectionPills({ label = 'Page sections' }) {
  const [items, setItems] = useState([])

  useEffect(() => {
    let frame = 0
    let last = ''
    const scan = () => {
      frame = 0
      const found = []
      const seen = new Set()
      for (const el of document.querySelectorAll('[data-pill]')) {
        const name = el.getAttribute('data-pill')
        if (!name || seen.has(name)) continue
        seen.add(name)
        if (!el.id) el.id = `section-${slug(name)}`
        found.push({ id: el.id, label: name })
      }
      const key = found.map((f) => `${f.id}:${f.label}`).join('|')
      if (key !== last) { last = key; setItems(found) }
    }
    scan()
    const observer = new MutationObserver(() => { if (!frame) frame = requestAnimationFrame(scan) })
    observer.observe(document.body, { childList: true, subtree: true })
    return () => { observer.disconnect(); if (frame) cancelAnimationFrame(frame) }
  }, [])

  return <EventPills items={items} label={label} />
}
