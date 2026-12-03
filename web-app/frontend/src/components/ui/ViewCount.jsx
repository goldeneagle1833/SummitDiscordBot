/** "👁 1,234 views" line shown on pages whose visits we count. */
export default function ViewCount({ count, noun = 'view', className = '', title }) {
  if (count == null) return null
  return (
    <p className={`inline-flex items-center gap-1.5 text-sm text-text-muted ${className}`} title={title}>
      <svg aria-hidden="true" viewBox="0 0 24 24" className="w-4 h-4 shrink-0" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" />
        <circle cx="12" cy="12" r="3" />
      </svg>
      <span>
        <strong className="text-text-primary tabular-nums">{count.toLocaleString()}</strong>
        {' '}{count === 1 ? noun : `${noun}s`}
      </span>
    </p>
  )
}
