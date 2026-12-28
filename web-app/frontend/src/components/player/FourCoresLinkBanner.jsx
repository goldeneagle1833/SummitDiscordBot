import { useState } from 'react'
import { dismissFourCoresPrompt, fourCoresLinkHref } from '@/api/fourCores'

/**
 * Bar at the top of the owner's profile while Four Cores isn't linked.
 * Closing it is remembered on the account, so it never comes back.
 */
export default function FourCoresLinkBanner({ playerId, account }) {
  const [closed, setClosed] = useState(false)
  if (closed || !account?.enabled || account.linked || account.prompt_dismissed) return null

  const dismiss = () => {
    setClosed(true)
    dismissFourCoresPrompt().catch(() => {})
  }

  return (
    <div
      className="flex items-center gap-3 p-3 rounded-lg border"
      style={{ background: 'linear-gradient(135deg, rgba(232,168,0,0.15), rgba(200,146,0,0.1))', borderColor: 'rgba(232,168,0,0.3)' }}
    >
      <span className="text-lg" aria-hidden="true">&#128279;</span>
      <p className="text-sm text-text-primary flex-1">Link your Four Cores account to show your decks and their records on your profile.</p>
      <a
        href={fourCoresLinkHref(`/player/${encodeURIComponent(playerId)}?tab=decks`)}
        className="px-3 py-1.5 text-xs font-medium bg-secondary text-black rounded hover:opacity-90 transition-opacity whitespace-nowrap"
      >
        Link Four Cores
      </a>
      <button onClick={dismiss} aria-label="Dismiss" className="text-text-muted hover:text-text-primary text-lg leading-none">&times;</button>
    </div>
  )
}
