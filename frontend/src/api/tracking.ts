import { httpClient, type Project } from './client.ts';

type Status = NonNullable<Project['latest_run_status']>;
export type RunMode = 'mock' | 'recorded' | 'real';
export interface Run {
  created_at: string;
  finished_at: string | null;
  mode: RunMode;
  id: string;
  project_id: string;
  status: Status;
  round: number;
  latest_version_id: string | null;
  last_successful_version_id: string | null;
  reference_url?: string | null;
  error: { code: string; message: string } | null;
}
export interface Progress {
  run_id: string;
  seq: number;
  timestamp: string;
  status: Status;
  round: number;
  message: string;
  version_id: string | null;
}

const terminal = new Set<Status>(['completed', 'failed', 'cancelled', 'interrupted']);

function readCachedEvents(storage: Storage, key: string, runId: string): Progress[] {
  try {
    const raw: unknown = JSON.parse(storage.getItem(key) ?? 'null');
    if (!Array.isArray(raw)) return [];
    return raw.filter((item): item is Progress =>
      !!item && typeof item === 'object' && item.run_id === runId
      && Number.isSafeInteger(item.seq) && typeof item.status === 'string' && typeof item.message === 'string',
    );
  } catch {
    return [];
  }
}

function saveCachedEvents(storage: Storage, key: string, events: Progress[]) {
  try {
    storage.setItem(key, JSON.stringify(events));
  } catch {
    /* Ignore storage quota errors. */
  }
}

export function runTracker(baseUrl: string, projectId: string, storage: Storage = sessionStorage) {
  const base = baseUrl.replace(/\/+$/, '');
  const request = httpClient(base);
  const prefix = 'devloop:' + base + ':' + projectId + ':';
  const path = (id: string) => '/runs/' + encodeURIComponent(id);
  const eventsKey = (id: string) => prefix + id + ':events';
  const revisionKey = (id: string) => prefix + id + ':revision';
  return {
    get: (id: string, signal?: AbortSignal) => request<Run>(path(id), {signal}),
    activeRun: () => storage.getItem(prefix + 'active'),
    cachedEvents: (id: string) => readCachedEvents(storage, eventsKey(id), id),
    markRevision: (id: string, value: boolean) => {
      try {
        if (value) storage.setItem(revisionKey(id), '1');
        else storage.removeItem(revisionKey(id));
      } catch { /* Ignore storage errors. */ }
    },
    isRevision: (id: string) => storage.getItem(revisionKey(id)) === '1',
    cancel: (id: string) => request<Run>(path(id) + '/cancel', { method: 'POST' }),
    async watch(id: string, onRun: (run: Run) => void, onProgress: (event: Progress) => void,
      onConnection: (state: 'connected' | 'reconnecting' | 'closed') => void, signal: AbortSignal) {
      const run = await request<Run>(path(id), { signal });
      if (signal.aborted) return;
      if (run.project_id !== projectId || run.id !== id) throw new Error('RUN_MISMATCH');
      storage.setItem(prefix + 'active', id);
      onRun(run);
      const cached = readCachedEvents(storage, eventsKey(id), id);
      if (terminal.has(run.status) || signal.aborted) {
        if (signal.aborted || cached.length > 0) {
          onConnection('closed');
          return;
        }
        // Replay persisted events once for a completed run when no local cache exists.
        const replay = new EventSource(base + path(id) + '/events?after_seq=0');
        let seen: Progress[] = [];
        const closeReplay = () => {
          replay.close();
          signal.removeEventListener('abort', closeReplay);
          onConnection('closed');
        };
        signal.addEventListener('abort', closeReplay, { once: true });
        replay.onerror = closeReplay;
        replay.addEventListener('progress', (message: MessageEvent<string>) => {
          const event: Progress = JSON.parse(message.data);
          if (event.run_id !== id || !Number.isSafeInteger(event.seq)) return;
          if (seen.some((item) => item.seq === event.seq)) return;
          seen = [...seen, event];
          saveCachedEvents(storage, eventsKey(id), seen);
          onProgress(event);
          if (terminal.has(event.status)) closeReplay();
        });
        return;
      }
      const cursorKey = prefix + id + ':seq';
      let cursor = Number(storage.getItem(cursorKey));
      if (!Number.isSafeInteger(cursor) || cursor < 0) cursor = 0;
      let stored = cached;
      const stream = new EventSource(base + path(id) + '/events?after_seq=' + cursor);
      const close = () => {
        stream.close();
        signal.removeEventListener('abort', close);
        onConnection('closed');
      };
      signal.addEventListener('abort', close, { once: true });
      stream.onopen = () => onConnection('connected');
      stream.onerror = () => onConnection('reconnecting');
      stream.addEventListener('progress', (message: MessageEvent<string>) => {
        const event: Progress = JSON.parse(message.data);
        if (event.run_id !== id || !Number.isSafeInteger(event.seq) || event.seq <= cursor) return;
        if (!stored.some((item) => item.seq === event.seq)) {
          stored = [...stored, event];
          saveCachedEvents(storage, eventsKey(id), stored);
        }
        onProgress(event);
        cursor = event.seq;
        storage.setItem(cursorKey, String(cursor));
        if (terminal.has(event.status)) close();
      });
    },
  };
}
