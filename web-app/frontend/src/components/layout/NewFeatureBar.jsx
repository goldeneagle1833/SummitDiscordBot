import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import useSiteFeatures from '@/hooks/useSiteFeatures'
import { isSiteLink } from '@/utils/siteFeatures'

// Bar under the menu announcing the newest site feature this person hasn't
// dismissed. Shows on every page until dismissed or opened.
export default function NewFeatureBar({ user, pathname }) {
  const { unseen, dismiss } = useSiteFeatures(user)
  const onListPage = pathname === '/new-features'

  // Opening the list of new features counts as seeing them
  useEffect(() => {
    if (onListPage && unseen.length) dismiss()
  }, [onListPage, unseen.length, dismiss])

  if (!unseen.length || onListPage) return null
  const feature = unseen[0]
  const more = unseen.length - 1
  const linkClass = 'text-secondary font-semibold hover:underline whitespace-nowrap'

  return (
    <div className="bg-secondary/10 border-b border-secondary/30" role="status">
      <div className="max-w-content mx-auto px-4 py-2.5 flex items-start sm:items-center gap-3 text-sm">
        <span className="shrink-0 mt-0.5 sm:mt-0 text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded bg-secondary text-bg-base">
          New feature
        </span>
        <span className="flex-1 min-w-0">
          <span className="font-semibold text-text-primary">{feature.title}</span>
          {feature.body && <span className="text-text-muted"> · {feature.body}</span>}
          <span className="flex flex-wrap gap-x-3 mt-1 sm:mt-0 sm:ml-2 sm:inline-flex">
            {feature.link && (isSiteLink(feature.link) ? (
              <Link to={feature.link} onClick={dismiss} className={linkClass}>Try it →</Link>
            ) : (
              <a href={feature.link} target="_blank" rel="noopener noreferrer" onClick={dismiss} className={linkClass}>
                Try it →
              </a>
            ))}
            {more > 0 && (
              <Link to="/new-features" className="text-text-muted hover:text-text hover:underline whitespace-nowrap">
                +{more} more
              </Link>
            )}
          </span>
        </span>
        <button
          type="button"
          onClick={dismiss}
          className="text-text-muted hover:text-text text-lg leading-none px-1 shrink-0"
          aria-label="Dismiss new feature"
          title="Dismiss"
        >
          &times;
        </button>
      </div>
    </div>
  )
}
