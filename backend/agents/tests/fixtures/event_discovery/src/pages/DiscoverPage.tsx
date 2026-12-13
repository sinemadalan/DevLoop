import { useState } from 'react'
import EventCard from '../components/EventCard'
import type { DiscoveryEvent } from '../sample-data/events'

export default function DiscoverPage({ events }: { events: DiscoveryEvent[] }) {
  const [category, setCategory] = useState('')
  const categories = [...new Set(events.map((event) => event.category))]
  const visibleEvents = category ? events.filter((event) => event.category === category) : events

  return (
    <>
      <h1>Etkinlikleri keşfet</h1>
      <label>
        Kategori
        <select value={category} onChange={(event) => setCategory(event.target.value)}>
          <option value="">Tüm kategoriler</option>
          {categories.map((item) => <option key={item}>{item}</option>)}
        </select>
      </label>
      <div className="event-grid">
        {visibleEvents.map((event) => <EventCard key={event.id} event={event} />)}
      </div>
    </>
  )
}
