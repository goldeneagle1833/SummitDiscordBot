import { useState, useEffect } from 'react'
import { get } from '@/api/client'
import CardPickList from '@/components/stats/CardPickList'
import Spinner from '@/components/ui/Spinner'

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
        <CardPickList title="Favorite" rows={data.favorite || []} players={data.favorite_players || 0} accent="text-secondary" />
        <CardPickList title="Least Favorite" rows={data.least_favorite || []} players={data.least_favorite_players || 0} accent="text-red-300" />
      </div>
      <p className="text-xs text-text-muted">
        From the Favorite and Least Favorite card players set in Profile showcase. Counts only, not who picked what.
      </p>
    </section>
  )
}
