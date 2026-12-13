import React, { useEffect, useState, type MouseEvent, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { showDateBadge } from './dateBadge';
import './styles.css';

const events = [
  { id: 'gece-cazi', title: 'Gece Cazı', category: 'Müzik', date: '18 Aralık', venue: 'Moda Sahnesi',
    description: 'Bir caz üçlüsüyle akustik bir akşam.', accent: 'music' },
  { id: 'tasarim-pazari', title: 'Tasarım Pazarı', category: 'Tasarım', date: '20 Aralık', venue: 'Karaköy',
    description: 'Bağımsız üreticilerin baskı, seramik ve tasarım işleri.', accent: 'design' },
  { id: 'kis-sergisi', title: 'Kış Sergisi', category: 'Sanat', date: '22 Aralık', venue: 'Pera Galeri',
    description: 'Fotoğraf ve çizimlerden oluşan bir kış sergisi.', accent: 'art' },
];

const categories = ['Tümü', ...events.map(event => event.category)];
const mount = window.location.pathname.match(/^\/v\/[^/]+/)?.[0] ?? '';
const readRoute = () => {
  if (window.location.hash.startsWith('#/')) return window.location.hash.slice(1);
  return window.location.pathname.slice(mount.length) || '/';
};

function loadFavorites(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem('devloop-event-favorites') ?? '[]');
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [];
  } catch {
    return [];
  }
}

function App() {
  const [route, setRoute] = useState(readRoute);
  const [category, setCategory] = useState(categories[0]);
  const [favorites, setFavorites] = useState(loadFavorites);

  useEffect(() => {
    const sync = () => setRoute(readRoute());
    window.addEventListener('popstate', sync);
    window.addEventListener('hashchange', sync);
    return () => {
      window.removeEventListener('popstate', sync);
      window.removeEventListener('hashchange', sync);
    };
  }, []);

  function link(path: string, label: ReactNode) {
    function navigate(event: MouseEvent<HTMLAnchorElement>) {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      try {
        window.history.pushState(null, '', mount + path);
      } catch {
        window.location.hash = '#' + path;
      }
      setRoute(path);
    }
    return <a href={mount + path} onClick={navigate} aria-current={route === path ? 'page' : undefined}>{label}</a>;
  }

  function toggle(id: string) {
    const next = favorites.includes(id) ? favorites.filter(item => item !== id) : [...favorites, id];
    setFavorites(next);
    try { localStorage.setItem('devloop-event-favorites', JSON.stringify(next)); } catch { /* session only */ }
  }

  function favoriteButton(id: string) {
    const saved = favorites.includes(id);
    return <button type="button" aria-pressed={saved} onClick={() => toggle(id)}>
      {saved ? 'Favoriden çıkar' : 'Favoriye ekle'}
    </button>;
  }

  const detail = route.startsWith('/events/');
  const selected = detail ? events.find(event => route === '/events/' + event.id) : undefined;
  const favoritesPage = route === '/favorites';
  const cards = events.filter(event => favoritesPage
    ? favorites.includes(event.id)
    : category === 'Tümü' || event.category === category);

  return <main>
    <nav aria-label="Ana menü">{link('/discover', 'Keşfet')}{link('/favorites', 'Favoriler')}</nav>
    {detail ? selected ? <article className={'card ' + selected.accent}>
      <h1>{selected.title}</h1>
      <p>{selected.date} · {selected.venue}</p>
      <p>{selected.description}</p>
      {favoriteButton(selected.id)}
    </article> : <h1>Etkinlik bulunamadı</h1> : <>
      <h1>{favoritesPage ? 'Favoriler' : 'Etkinlikleri keşfet'}</h1>
      {!favoritesPage && <div className="filters" aria-label="Kategori filtresi">
        {categories.map(item => <button key={item} type="button"
          aria-pressed={category === item} onClick={() => setCategory(item)}>{item}</button>)}
      </div>}
      <section className="grid" aria-label="Etkinlikler">
        {cards.map(event => <article key={event.id} className={'card ' + event.accent}>
          <p className="category">{event.category}</p>
          {showDateBadge && <span className="date-badge">{event.date}</span>}
          <h2>{link('/events/' + event.id, event.title)}</h2>
          <p>{event.date} · {event.venue}</p>
          {favoriteButton(event.id)}
        </article>)}
      </section>
      {cards.length === 0 && <p>Henüz favori etkinlik yok.</p>}
    </>}
  </main>;
}

createRoot(document.getElementById('root')!).render(<App />);
