import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { get } from '@/api/client'
import { cardImageUrl } from '@/api/articles'
import Spinner from '@/components/ui/Spinner'

/** One ranked list: card picture, name (links to the card page) and how many picked it. */
function PickList({ title, rows, players, accent }) {
  const max = Math.max(1, rows[0]?.count || 0)
  return (
    <div className="bg-bg-raised border border-border rounded-lg overflow-hidden min-w-0">
      <div className="flex items-baseline justify-between gap-3 px-4 py-3 border-b border-border">
        <h3 className={`text-sm font-bold uppercase tracking-wider ${accent}`}>{title}</h3>
        <span className="text-xs text-text-muted">{players} player{players === 1 ? '' : 's'}</span>
      </div>
      {rows.length === 0 ? (
        <p className="px-4 py-6 text-sm text-text-muted">Nobody has picked one yet.</p>
      ) : (
        <ol className="divide-y divide-border/50 max-h-[32rem] overflow-y-auto">
          {rows.map((r, i) => (
            <li key={r.name} className="flex items-center gap-3 px-4 py-2 text-sm">
              <span className="w-5 text-xs text-text-muted text-right shrink-0">{i + 1}</span>
              {r.image ? (
                <img src={cardImageUrl(r.image)} alt="" loading="lazy" className="w-8 h-11 object-cover rounded-sm bg-bg-surface shrink-0" />
              ) : (
                <span className="w-8 h-11 rounded-sm bg-bg-surface shrink-0" />
              )}
              <div className="flex-1 min-w-0">
                <Link to={`/card/${encodeURIComponent(r.name)}`} className="block truncate text-text-primary hover:text-secondary">
                  {r.name}
                </Link>
                <div className="mt-1 h-1.5 rounded-full bg-white/5 overflow-hidden">
                  <div className="h-full bg-secondary/70 rounded-full" style={{ width: `${(r.count / max) * 100}%` }} />
                </div>
              </div>
              <span className="w-8 text-right shrink-0 tabular-nums text-text-primary font-semibold">{r.count}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

/** Admin: which cards players pick as their favorite and least favorite on their profile. */
export default function FavoriteCardPicksSection() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    get('/api/admin/favorite-card-picks')
      .then(setData)
      .catch((e) => setError(e.message))
  }, [])

  if (error) return <div className="px-4 py-6 text-sm text-accent-red">{error}</div>
  if (!data) return <div className="flex justify-center py-8"><Spinner /></div>

  return (
    <section className="space-y-3">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <PickList title="Favorite" rows={data.favorite || []} players={data.favorite_players || 0} accent="text-secondary" />
        <PickList title="Least Favorite" rows={data.least_favorite || []} players={data.least_favorite_players || 0} accent="text-red-300" />
      </div>
      <p className="text-xs text-text-muted">
        From the Favorite and Least Favorite card players set in Profile showcase. Counts only, not who picked what.
      </p>
    </section>
  )
}
