import { SiteImage } from '@/components/deck/CardBrowser'
import { useCardDetails, pct } from './useOverlay'

/**
 * The card pop-up: card image, name and Summit stats underneath. It fills the
 * width it is given, so the OBS Browser Source size decides how big it is.
 */
export default function OverlayCardPanel({ name, visible, settings = {}, bare = false }) {
  const card = useCardDetails(name)
  const showStats = settings.show_stats !== false
  const shown = visible && card

  return (
    <div
      className={`transition-all duration-300 ease-out ${shown ? 'opacity-100 translate-x-0' : 'opacity-0 -translate-x-6 pointer-events-none'}`}
      data-testid="overlay-card"
      aria-hidden={!shown}
    >
      {card && <CardBody key={card.name} card={card} showStats={showStats} showText={!!settings.show_text} bare={bare} />}
    </div>
  )
}

function CardBody({ card, showStats, showText, bare }) {
  const src = card.image ? `/card-images/${card.image}` : null
  const isSite = card.type === 'Site'
  const games = card.total_matches
  const meta = [card.type, card.rarity, card.cost != null && card.type !== 'Site' ? `Cost ${card.cost}` : null]
    .filter(Boolean).join(' · ')

  return (
    <div className={`animate-[overlayIn_300ms_ease-out] ${bare ? '' : 'rounded-2xl border-2 border-secondary/80 bg-[#0d1117]/90 p-3 shadow-[0_8px_30px_rgba(0,0,0,0.6)]'}`}>
      {src ? (
        isSite
          ? <SiteImage src={src} alt={card.name} className="rounded-xl" />
          : <img src={src} alt={card.name} className="w-full rounded-xl" />
      ) : (
        <div className="aspect-[5/7] w-full rounded-xl bg-brand-panel flex items-center justify-center font-display text-3xl text-secondary text-center p-4">
          {card.name}
        </div>
      )}
      <div className="mt-2 px-1">
        <div className="font-display text-[1.6em] leading-tight text-secondary">{card.name}</div>
        {meta && <div className="text-[0.85em] text-text-muted">{meta}</div>}
        {showText && card.text && (
          <p className="mt-1 text-[0.85em] text-text-primary whitespace-pre-line">{card.text}</p>
        )}
        {showStats && (
          <div className="mt-2 grid grid-cols-2 gap-2">
            <Stat label="Summit win rate" value={games ? pct(card.win_rate) : 'New'} />
            <Stat label="Ranked games" value={games ? games.toLocaleString() : '0'} />
          </div>
        )}
        <div className="mt-2 text-[0.7em] uppercase tracking-[0.18em] text-text-muted text-right">sorcererssummit.com</div>
      </div>
    </div>
  )
}

function Stat({ label, value }) {
  return (
    <div className="rounded-lg border border-brand-line bg-brand-panel/80 px-2 py-1.5 text-center">
      <div className="text-[1.4em] font-bold text-text-primary leading-none">{value}</div>
      <div className="mt-1 text-[0.7em] uppercase tracking-wider text-brand-sky">{label}</div>
    </div>
  )
}
