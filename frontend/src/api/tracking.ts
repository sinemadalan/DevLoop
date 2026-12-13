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
  error: { code: string; message: string } | null;
}
interface Progress {
  run_id: string;
  seq: number;
  timestamp: string;
  status: Status;
  round: number;
  message: string;
  version_id: string | null;
}

const terminal = new Set<Status>(['completed', 'failed', 'cancelled', 'interrupted']);

export function runTracker(baseUrl: string, projectId: string, storage: Storage = sessionStorage) {
  const base = baseUrl.replace(/\/+$/, '');
  const request = httpClient(base);
  const prefix = 'devloop:' + base + ':' + projectId + ':';
  const path = (id: string) => '/runs/' + encodeURIComponent(id);
  return {
    get: (id: string, signal?: AbortSignal) => request<Run>(path(id), {signal}),
    activeRun: () => storage.getItem(prefix + 'active'),
    cancel: (id: string) => request<Run>(path(id) + '/cancel', { method: 'POST' }),
    async watch(id: string, onRun: (run: Run) => void, onProgress: (event: Progress) => void,
      onConnection: (state: 'connected' | 'reconnecting' | 'closed') => void, signal: AbortSignal) {
      const run = await request<Run>(path(id), { signal });
      if (signal.aborted) return;
      if (run.project_id !== projectId || run.id !== id) throw new Error('RUN_MISMATCH');
      storage.setItem(prefix + 'active', id);
      onRun(run);
      if (terminal.has(run.status) || signal.aborted) {
        onConnection('closed');
        return;
      }
      const cursorKey = prefix + id + ':seq';
      let cursor = Number(storage.getItem(cursorKey));
      if (!Number.isSafeInteger(cursor) || cursor < 0) cursor = 0;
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
        onProgress(event);
        cursor = event.seq;
        storage.setItem(cursorKey, String(cursor));
        if (terminal.has(event.status)) close();
      });
    },
  };
}
