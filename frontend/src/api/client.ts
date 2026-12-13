import health from '../../../contracts/fixtures/health.json' with { type: 'json' };
import projects from '../../../contracts/fixtures/projects_list.json' with { type: 'json' };

export interface Project {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
  latest_run_status: 'queued' | 'planning' | 'coding' | 'testing' | 'correcting' | 'completed' | 'failed' | 'cancelled' | 'interrupted' | null;
  latest_viewable_version_id: string | null;
}

interface ProjectApi {
  deleteProject?: (id: string) => Promise<void>;
  health(): Promise<{ status: string }>;
  listProjects(): Promise<{ items: Project[] }>;
  createProject(name: string): Promise<Project>;
}

const messages = {
  tr: { invalid: 'Proje adı 1–100 karakter olmalı.', request: 'İstek tamamlanamadı.', network: 'Sunucuya bağlanılamadı.' },
  en: { invalid: 'Project names must contain 1–100 characters.', request: 'The request could not be completed.', network: 'Could not connect to the server.' },
};

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(code: string, status: number) {
    super(code);
    this.code = code;
    this.status = status;
  }

  localize(locale: keyof typeof messages) {
    const inputErrors: Record<string, [string, string]> = {
      EMPTY_PROMPT: ['İsteğinizi yazın.', 'Enter a prompt.'],
      PROMPT_TOO_LONG: ['İstek en fazla 8000 karakter olabilir.', 'Prompt must be at most 8000 characters.'],
      UNSUPPORTED_IMAGE: ['PNG, JPEG veya WebP görsel seçin.', 'Choose a PNG, JPEG or WebP image.'],
      IMAGE_TOO_LARGE: ['En fazla 5 MB boyutunda bir görsel seçin.', 'Choose an image up to 5 MB.'],
    };
    if (Object.hasOwn(inputErrors, this.code)) return inputErrors[this.code][locale === 'tr' ? 0 : 1];
    const key = this.code === 'INVALID_PROJECT_NAME' ? 'invalid' : this.code === 'NETWORK_ERROR' ? 'network' : 'request';
    return messages[locale][key];
  }
}

function projectName(input: string) {
  const name = input.trim();
  if (!name || Array.from(name).length > 100) throw new ApiError('INVALID_PROJECT_NAME', 422);
  return name;
}

export function createApi(options: { mode: 'mock' | 'real'; baseUrl?: string }): ProjectApi {
  if (options.mode === 'mock') {
    const storageKey = 'devloop.mock.projects.v1';
    let items = structuredClone(projects.items) as Project[];
    if (typeof localStorage !== 'undefined') {
      try {
        const saved: unknown = JSON.parse(localStorage.getItem(storageKey) ?? 'null');
        if (Array.isArray(saved) && saved.every(p=>p && typeof p.id==='string' && typeof p.name==='string')) items = saved;
      } catch { /* Start with fixture projects if storage is unavailable. */ }
    }
    function replace(next: Project[]) {
      if(typeof localStorage !== 'undefined') localStorage.setItem(storageKey,JSON.stringify(next));
      items=next;
    }
    return {
      async health() { return { ...health }; },
      async listProjects() {
        return { items: structuredClone(items).sort((a, b) =>
          Date.parse(b.updated_at) - Date.parse(a.updated_at) || a.id.localeCompare(b.id)) };
      },
      async createProject(input) {
        const name = projectName(input);
        const now = new Date().toISOString();
        const project = { id: crypto.randomUUID(), name, created_at: now, updated_at: now,
          latest_run_status: null, latest_viewable_version_id: null };
        replace([...items,project]);
        return { ...project };
      },
      async deleteProject(id) { replace(items.filter(p=>p.id!==id)); },
    };
  }

  const base = (options.baseUrl ?? '').replace(/\/+$/, '');
  const request = httpClient(base);
  return {
    health: () => request('/health'),
    listProjects: () => request('/projects'),
    async createProject(input) {
      return request('/projects', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: projectName(input) }),
      });
    },
  };
}

export function httpClient(baseUrl: string) {
  const base = baseUrl.replace(/\/+$/, '');
  return async function request<T>(path: string, init?: RequestInit): Promise<T> {
    let response: Response;
    try {
      response = await fetch(base + path, init);
    } catch {
      throw new ApiError('NETWORK_ERROR', 0);
    }
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new ApiError(body?.error?.code ?? 'HTTP_ERROR', response.status);
    }
    return response.json();
  };
}
