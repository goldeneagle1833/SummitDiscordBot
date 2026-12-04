import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import usePageTitle from '@/hooks/usePageTitle'
import Spinner from '@/components/ui/Spinner'
import { listFeatures } from '@/api/siteFeatures'
import { isSiteLink } from '@/utils/siteFeatures'

export function updateTime(iso) {
  const d = iso ? new Date(iso) : null
  if (!d || Number.isNaN(d.getTime())) return ''
  return d.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

export function featureDate(iso) {
  const d = iso ? new Date(iso) : null
  if (!d || Number.isNaN(d.getTime())) return ''
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

// Every new feature announced on the site, newest first
export default function NewFeatures() {
  usePageTitle('New Features')
  const [features, setFeatures] = useState(null)
  const [updates, setUpdates] = useState([])
  const [updateHours, setUpdateHours] = useState(96)
  const [error, setError] = useState(false)

  useEffect(() => {
    listFeatures()
      .then((data) => {
        setFeatures(data.features || [])
        setUpdates(data.updates || [])
        if (data.update_hours) setUpdateHours(data.update_hours)
      })
      .catch(() => setError(true))
  }, [])

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-display text-secondary">New Features</h1>
        <p className="text-sm text-text-muted mt-1">What's new on Sorcerers Summit, newest first.</p>
      </div>

      {error && <p className="text-sm text-red-400">Couldn't load new features. Try again in a moment.</p>}
      {!error && features === null && <Spinner />}
      {features && updates.length > 0 && (
        <section>
          <h2 className="text-xs font-bold text-text-muted uppercase tracking-wider mb-2">
            Recent updates <span className="normal-case font-normal tracking-normal">· last {updateHours} hours</span>
          </h2>
          <ul className="bg-bg-surface border border-border rounded-soft divide-y divide-border">
            {updates.map((u) => (
              <li key={u.number} className="px-4 py-2.5 flex items-baseline justify-between gap-3 text-sm">
                <span className="text-text-primary">{u.title}</span>
                <span className="text-xs text-text-muted whitespace-nowrap">{updateTime(u.merged_at)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {features && features.length > 0 && (
        <h2 className="text-xs font-bold text-text-muted uppercase tracking-wider -mb-3">Big new features</h2>
      )}
      {features && features.length === 0 && updates.length === 0 && (
        <p className="text-sm text-text-muted">Nothing new yet.</p>
      )}
      {features && features.length > 0 && (
        <ol className="space-y-3">
          {features.map((f) => (
            <li key={f.id} className="bg-bg-surface border border-border rounded-soft p-4">
              <div className="flex items-baseline justify-between gap-3">
                <h2 className="font-semibold text-text-primary">{f.title}</h2>
                <span className="text-xs text-text-muted whitespace-nowrap">{featureDate(f.created_at)}</span>
              </div>
              {f.body && <p className="text-sm text-text-muted mt-1">{f.body}</p>}
              {f.link && (
                <div className="mt-2 text-sm">
                  {isSiteLink(f.link) ? (
                    <Link to={f.link} className="text-secondary font-semibold hover:underline">Try it →</Link>
                  ) : (
                    <a href={f.link} target="_blank" rel="noopener noreferrer" className="text-secondary font-semibold hover:underline">Try it →</a>
                  )}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
