import { useEffect, useState } from 'react'
import DiscoverPage from './pages/DiscoverPage'
import EventPage from './pages/EventPage'
import FavoritesPage from './pages/FavoritesPage'
import { events } from './sample-data/events'

const storageKey = `devloop:event-favorites:${window.location.pathname}`

function currentRoute() {
  return window.location.hash.slice(1) || '/discover'
}

function readFavorites(): string[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(storageKey) ?? '[]')
    return Array.isArray(saved) ? saved.filter((id): id is string => typeof id === 'string') : []
  } catch {
    return []
  }
}

export default function App() {
  const [route, setRoute] = useState(currentRoute)
  const [favorites, setFavorites] = useState(readFavorites)

  useEffect(() => {
    const updateRoute = () => setRoute(currentRoute())
    window.addEventListener('hashchange', updateRoute)
    return () => window.removeEventListener('hashchange', updateRoute)
  }, [])

  useEffect(() => {
    localStorage.setItem(storageKey, JSON.stringify(favorites))
  }, [favorites])

  function toggleFavorite(id: string) {
    setFavorites((saved) => saved.includes(id) ? saved.filter((item) => item !== id) : [...saved, id])
  }

  let page = <DiscoverPage events={events} />
  if (route === '/favorites') {
    page = <FavoritesPage events={events.filter((event) => favorites.includes(event.id))} />
  } else if (route.startsWith('/events/')) {
    const event = events.find((item) => `/events/${item.id}` === route)
    page = <EventPage event={event} favorites={favorites} onToggle={toggleFavorite} />
  }

  return (
    <main>
      <nav aria-label="Ana menü">
        <a href="#/discover" aria-current={route === '/discover' ? 'page' : undefined}>Keşfet</a>
        <a href="#/favorites" aria-current={route === '/favorites' ? 'page' : undefined}>Favoriler</a>
      </nav>
      {page}
    </main>
  )
}
