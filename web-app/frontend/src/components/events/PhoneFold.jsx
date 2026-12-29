/**
 * One folded section of an event page on phones: a tap target with a
 * one-line summary, opening to the full section underneath. Desktop shows
 * the sections open, so this is only used below the md breakpoint.
 */
export default function PhoneFold({ id, title, summary, open, onToggle, children }) {
  const bodyId = `${id}-body`
  return (
    <section id={id} className="scroll-mt-32">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        aria-controls={bodyId}
        data-track-label={`Event fold: ${title}`}
        className={`w-full flex items-center justify-between gap-3 text-left bg-bg-surface border border-border px-4 py-3 min-h-[56px] ${open ? 'rounded-t-lg border-b-0' : 'rounded-lg'}`}
      >
        <span className="min-w-0">
          <span className="block font-semibold text-text-primary">{title}</span>
          {summary && <span className="block text-xs text-text-muted truncate">{summary}</span>}
        </span>
        <span aria-hidden="true" className={`text-text-muted text-xs transition-transform ${open ? 'rotate-90' : ''}`}>▶</span>
      </button>
      {open && (
        <div id={bodyId} className="border border-border border-t-0 rounded-b-lg p-3 space-y-4">
          {children}
        </div>
      )}
    </section>
  )
}
