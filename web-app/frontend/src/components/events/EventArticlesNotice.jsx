import { Link } from 'react-router-dom'
import { articlePath, formatArticleDate } from '@/api/articles'

/**
 * On a Top 8 event page: the published tournament reports tied to this
 * event (if any), plus a "Did you play this event?" button that opens the
 * article editor already set to Tournament Report for this event.
 */
export default function EventArticlesNotice({ folder, articles }) {
  const list = articles || []
  const one = list.length === 1
  const writeTo = `/articles/new?event=${encodeURIComponent(folder)}`
  return (
    <div className="rounded-lg border border-primary/40 bg-primary/10 px-4 py-3 space-y-3">
      {list.length > 0 && (
        <div>
          <p className="text-sm font-semibold text-text-primary">
            {one ? "There's an article about this tournament" : `There are ${list.length} articles about this tournament`}
          </p>
          <ul className="mt-2 space-y-2">
            {list.map((a) => (
              <li key={a.id} className="flex items-start gap-3">
                {a.author_avatar && (
                  <img src={a.author_avatar} alt="" className="w-8 h-8 rounded-full shrink-0 mt-0.5" loading="lazy" />
                )}
                <div className="min-w-0">
                  <Link to={articlePath(a)} className="text-sm text-secondary hover:underline font-medium break-words">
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
      )}
      <div className={`flex flex-wrap items-center gap-x-4 gap-y-2 ${list.length ? 'pt-3 border-t border-primary/20' : ''}`}>
        <p className="flex-1 min-w-[14rem] text-sm text-text-primary">
          <strong>Did you play this event?</strong>{' '}
          <span className="text-text-muted">Do you want to write a tournament report?</span>
        </p>
        <Link
          to={writeTo}
          className="shrink-0 px-4 h-9 inline-flex items-center rounded-lg text-sm font-semibold bg-primary text-white hover:opacity-90"
        >
          Write a tournament report
        </Link>
      </div>
    </div>
  )
}
