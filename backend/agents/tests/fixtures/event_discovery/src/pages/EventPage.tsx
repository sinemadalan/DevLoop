import type { DiscoveryEvent } from '../sample-data/events'

interface EventPageProps {
  event: DiscoveryEvent | undefined
  favorites: string[]
  onToggle: (id: string) => void
}

export default function EventPage({ event, favorites, onToggle }: EventPageProps) {
  if (!event) return <h1>Etkinlik bulunamadı</h1>

  const isFavorite = favorites.includes(event.id)
  return (
    <>
      <h1>{event.title}</h1>
      <p>{event.venue} · <time dateTime={event.date}>{event.dateLabel}</time></p>
      <button type="button" onClick={() => onToggle(event.id)}>
        {isFavorite ? 'Favoriden çıkar' : 'Favoriye ekle'}
      </button>
    </>
  )
}
