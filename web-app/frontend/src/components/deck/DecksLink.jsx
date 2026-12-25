import { Link } from 'react-router-dom'

/** A button on to a list of decks: full width on phones, text width on desktop. */
export default function DecksLink({ to, children }) {
  return (
    <Link
      to={to}
      onClick={() => window.scrollTo(0, 0)}
      className="block sm:inline-block text-center border border-secondary text-secondary rounded-soft font-semibold text-sm px-4 py-2 hover:bg-secondary/10"
    >
      {children} &rarr;
    </Link>
  )
}
