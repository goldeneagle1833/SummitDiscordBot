import { useEffect, useRef, useState } from 'react'

/** Short button text for the picked states. */
export function stateFilterLabel(picked) {
  if (!picked.length) return 'All states'
  if (picked.length <= 3) return picked.join(', ')
  return `${picked.length} states`
}

/**
 * Pick any number of states at once (e.g. OH + MI). An empty pick means
 * every state. `counts` maps a state to how many applications it has.
 */
export default function StateMultiSelect({ states, counts = {}, value, onChange, className = '' }) {
  const [open, setOpen] = useState(false)
  // Open towards the left when the list would run off the right edge (phones).
  const [alignRight, setAlignRight] = useState(false)
  const box = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    const close = (e) => {
      if (box.current && !box.current.contains(e.target)) setOpen(false)
    }
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', close)
    document.addEventListener('touchstart', close)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('touchstart', close)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const toggle = (state) => {
    onChange(value.includes(state) ? value.filter((s) => s !== state) : [...value, state].sort((a, b) => a.localeCompare(b)))
  }

  return (
    <div ref={box} className="relative">
      <button
        type="button"
        aria-label="Filter by state"
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => {
          const rect = box.current?.getBoundingClientRect()
          setAlignRight(Boolean(rect && rect.left + 232 > window.innerWidth))
          setOpen(!open)
        }}
        className={`${className} inline-flex items-center gap-2 ${value.length ? 'border-secondary text-text-primary font-medium' : ''}`}
      >
        <span>{stateFilterLabel(value)}</span>
        <span aria-hidden="true" className="text-xs text-text-muted">▾</span>
      </button>
      {open && (
        <div
          role="group"
          aria-label="States"
          className={`absolute ${alignRight ? 'right-0' : 'left-0'} z-30 mt-1 w-56 max-h-72 overflow-y-auto rounded border border-border bg-bg-surface shadow-lg p-1`}
        >
          <button
            type="button"
            onClick={() => onChange([])}
            className="w-full text-left text-sm px-2 py-1.5 rounded hover:bg-secondary/10 text-text-muted"
          >
            All states (clear)
          </button>
          {states.map((state) => (
            <label key={state} className="flex items-center gap-2 text-sm px-2 py-1.5 rounded hover:bg-secondary/10 cursor-pointer">
              <input type="checkbox" checked={value.includes(state)} onChange={() => toggle(state)} />
              <span className="flex-1">{state}</span>
              {counts[state] != null && <span className="text-xs text-text-muted">{counts[state]}</span>}
            </label>
          ))}
        </div>
      )}
    </div>
  )
}
