import { Link } from 'react-router-dom'
import { articlePath, formatArticleDate } from '@/api/articles'

/**
 * On a Top 8 event page: "There's an article about this tournament",
 * linking to each published tournament report tied to the event.
 */
export default function EventArticlesNotice({ articles }) {
  if (!articles?.length) return null
  const one = articles.length === 1
  return (
    <div className="rounded-lg border border-primary/40 bg-primary/10 px-4 py-3">
      <p className="text-sm font-semibold text-text-primary">
        {one ? "There's an article about this tournament" : `There are ${articles.length} articles about this tournament`}
      </p>
      <ul className="mt-2 space-y-2">
        {articles.map((a) => (
          <li key={a.id} className="flex items-start gap-3">
            {a.author_avatar && (
              <img src={a.author_avatar} alt="" className="w-8 h-8 rounded-full shrink-0 mt-0.5" loading="lazy" />
            )}
            <div className="min-w-0">
              <Link
                to={articlePath(a)}
                className="text-sm text-secondary hover:underline font-medium break-words"
              >
                {a.title}
              </Link>
              <p className="text-xs text-text-muted">
                by {a.author_name}
                {a.published_at && ` · ${formatArticleDate(a.published_at)}`}
                {a.external_url && a.external_site && ` · on ${a.external_site}`}
              </p>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
