import EventCard from '../components/EventCard'
import type { DiscoveryEvent } from '../sample-data/events'

export default function FavoritesPage({ events }: { events: DiscoveryEvent[] }) {
  return (
    <>
      <h1>Favoriler</h1>
      {events.length ? (
        <div className="event-grid">
          {events.map((event) => <EventCard key={event.id} event={event} />)}
        </div>
      ) : <p>Henüz favori etkinliğin yok.</p>}
    </>
  )
}
