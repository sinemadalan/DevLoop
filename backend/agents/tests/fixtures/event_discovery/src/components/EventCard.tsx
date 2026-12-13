import type { DiscoveryEvent } from '../sample-data/events'

export default function EventCard({ event }: { event: DiscoveryEvent }) {
  return (
    <article>
      <h2><a href={`#/events/${event.id}`}>{event.title}</a></h2>
      <p>{event.venue}</p>
      <time dateTime={event.date}>{event.dateLabel}</time>
    </article>
  )
}
