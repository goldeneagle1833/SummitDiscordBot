import { useEffect, useRef, useState } from 'react'
import { adminReorderDecks, adminResetDeckOrder } from '@/api/decks'

// Admin-only list for setting the Staff Pick order. Drag the grip (works by
// touch) or tap the arrows; each change saves straight away for every visitor.
// New staff picks go to the top until an admin moves them.

function move(list, from, to) {
  const next = [...list]
  const [row] = next.splice(from, 1)
  next.splice(to, 0, row)
  return next
}

function GripIcon() {
  return (
    <svg viewBox="0 0 20 20" className="h-5 w-5" fill="currentColor" aria-hidden="true">
      {[6, 10, 14].map((y) => [7, 13].map((x) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1.5" />))}
    </svg>
  )
}

export default function StaffPickReorder({ decks, onOrderChange, onReload }) {
  const [rows, setRows] = useState(decks)
  const [dragId, setDragId] = useState(null)
  const [status, setStatus] = useState(null) // 'saving' | 'saved' | error text
  const rowsRef = useRef(rows)
  rowsRef.current = rows
  const dragStart = useRef(null)

  // Pick up decks added, removed or hidden while the list is open
  useEffect(() => { if (!dragStart.current) setRows(decks) }, [decks])

  const save = async (list) => {
    const ids = list.map((d) => d.deck_id)
    onOrderChange?.(ids)
    setStatus('saving')
    try {
      await adminReorderDecks(ids)
      setStatus('saved')
    } catch (e) {
      setStatus(e.message || 'Save failed')
      onReload?.() // show the order that is actually saved
    }
  }

  const resetToNewest = async () => {
    setStatus('saving')
    try {
      await adminResetDeckOrder()
      setStatus('saved')
    } catch (e) {
      setStatus(e.message || 'Save failed')
    }
    onReload?.()
  }

  const nudge = (i, dir) => {
    const j = i + dir
    if (j < 0 || j >= rows.length) return
    const next = move(rows, i, j)
    setRows(next)
    save(next)
  }

  const onGripDown = (e, id) => {
    if (e.button != null && e.button !== 0) return
    e.preventDefault()
    e.currentTarget.setPointerCapture?.(e.pointerId)
    dragStart.current = { id, order: rowsRef.current.map((d) => d.deck_id).join() }
    setDragId(id)
    document.body.style.userSelect = 'none'
  }
  const onGripMove = (e) => {
    if (!dragStart.current) return
    const { clientX: x, clientY: y } = e
    if (y < 120) window.scrollBy?.(0, -14)
    else if (y > window.innerHeight - 80) window.scrollBy?.(0, 14)
    const target = document.elementFromPoint?.(x, y)?.closest?.('[data-deck-id]')?.dataset.deckId
    if (target && target !== dragStart.current.id) {
      setRows((list) => {
        const from = list.findIndex((d) => d.deck_id === dragStart.current.id)
        const to = list.findIndex((d) => d.deck_id === target)
        return from < 0 || to < 0 ? list : move(list, from, to)
      })
    }
  }
  const onGripUp = () => {
    const start = dragStart.current
    dragStart.current = null
    setDragId(null)
    document.body.style.userSelect = ''
    if (start && rowsRef.current.map((d) => d.deck_id).join() !== start.order) save(rowsRef.current)
  }

  const arrowCls = 'block px-2 py-0.5 leading-none text-text-muted hover:text-text-primary disabled:opacity-20 disabled:cursor-default'

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 mb-3">
        <p className="text-sm text-text-muted flex-1 min-w-[14rem]">
          Drag the grip or use the arrows. Changes save straight away for everyone. New decks start at the top.
        </p>
        {status === 'saving' && <span className="text-xs text-text-muted">Saving…</span>}
        {status === 'saved' && <span className="text-xs text-accent-green">Saved</span>}
        {status && status !== 'saving' && status !== 'saved' && <span className="text-xs text-accent-red">{status}</span>}
        <button
          type="button"
          onClick={resetToNewest}
          className="text-xs border border-border text-text-primary px-3 py-1 rounded hover:border-secondary"
        >
          Reset to newest first
        </button>
      </div>
      <ol className="space-y-2">
        {rows.map((d, i) => (
          <li
            key={d.deck_id}
            data-deck-id={d.deck_id}
            className={`flex items-center gap-2 sm:gap-3 rounded border bg-bg-surface p-2 ${
              dragId === d.deck_id ? 'border-primary bg-primary/10' : 'border-border'} ${d.is_hidden ? 'opacity-60' : ''}`}
          >
            <div className="flex items-center select-none shrink-0">
              <button
                type="button"
                onPointerDown={(e) => onGripDown(e, d.deck_id)}
                onPointerMove={onGripMove}
                onPointerUp={onGripUp}
                onPointerCancel={onGripUp}
                style={{ touchAction: 'none' }}
                className={`p-1.5 rounded text-text-muted hover:text-text-primary ${dragId === d.deck_id ? 'cursor-grabbing' : 'cursor-grab'}`}
                aria-label={`Drag to reorder ${d.deck_name}`}
                title="Drag to reorder"
              >
                <GripIcon />
              </button>
              <div className="flex flex-col">
                <button type="button" onClick={() => nudge(i, -1)} disabled={i === 0}
                  className={arrowCls} aria-label={`Move ${d.deck_name} up`}>▲</button>
                <button type="button" onClick={() => nudge(i, 1)} disabled={i === rows.length - 1}
                  className={arrowCls} aria-label={`Move ${d.deck_name} down`}>▼</button>
              </div>
            </div>
            <span className="w-6 text-right text-xs text-text-muted shrink-0">{i + 1}</span>
            <div className="min-w-0 flex-1">
              <div className="text-sm font-semibold text-text-primary truncate">{d.deck_name}</div>
              <div className="text-xs text-text-muted truncate">
                {d.avatar_name}{d.is_hidden ? ' · Hidden' : ''}
              </div>
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}
