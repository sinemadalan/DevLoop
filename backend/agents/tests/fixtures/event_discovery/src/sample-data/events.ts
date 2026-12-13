export interface DiscoveryEvent {
  id: string
  title: string
  venue: string
  date: string
  dateLabel: string
  category: string
}

export const events: DiscoveryEvent[] = [
  { id: 'caz', title: 'Gece Cazı', venue: 'Moda Sahnesi', date: '2026-12-18', dateLabel: '18 Aralık 2026', category: 'Müzik' },
  { id: 'tasarim', title: 'Tasarım Pazarı', venue: 'Karaköy', date: '2026-12-20', dateLabel: '20 Aralık 2026', category: 'Tasarım' },
]
