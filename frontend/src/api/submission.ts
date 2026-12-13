import { ApiError, httpClient } from './client.ts';

interface GenerationInput {
  prompt: string;
  image?: File;
  baseVersionId?: string;
}

export function prepareSubmission(baseUrl: string, projectId: string, input: GenerationInput) {
  const prompt = input.prompt.trim();
  if (!prompt) throw new ApiError('EMPTY_PROMPT', 422);
  if (Array.from(prompt).length > 8000) throw new ApiError('PROMPT_TOO_LONG', 422);
  const body = new FormData();
  body.set('prompt', prompt);
  if (input.image) {
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(input.image.type)) {
      throw new ApiError('UNSUPPORTED_IMAGE', 415);
    }
    if (input.image.size > 5 * 1024 * 1024) throw new ApiError('IMAGE_TOO_LARGE', 413);
    body.set('image', input.image);
  }
  if (input.baseVersionId) body.set('base_version_id', input.baseVersionId);
  const key = crypto.randomUUID();
  const request = httpClient(baseUrl);
  const submit = () => request<{ run_id: string; status: 'queued' }>(
    '/projects/' + encodeURIComponent(projectId) + '/runs',
    { method: 'POST', headers: { 'Idempotency-Key': key }, body },
  );
  let pending: ReturnType<typeof submit> | undefined;
  return () => pending ??= submit().catch(error => {
    pending = undefined;
    throw error;
  });
}
