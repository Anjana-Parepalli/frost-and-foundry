import type { Difficulty, GameAction, NewGameOptions, Snapshot } from './types'

export class ApiError extends Error {
  code: string
  constructor(code: string, message: string) {
    super(message)
    this.code = code
  }
}

async function request(path: string, body?: unknown): Promise<Snapshot> {
  const response = await fetch(path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    if (detail && typeof detail === 'object' && 'code' in detail) throw new ApiError(detail.code, detail.message)
    throw new ApiError('http', `The server rejected the request (${response.status}).`)
  }
  return data as Snapshot
}

export const api = {
  create: (options: NewGameOptions) =>
    request('/api/games', {
      mode: options.mode,
      human: options.human,
      ai: options.ai,
      black_ai: options.mode === 'spectate' ? options.black_ai : undefined,
      seed: options.seed ?? undefined,
    }),
  get: (id: string) => request(`/api/games/${id}`),
  difficulties: async (): Promise<Difficulty[]> => {
    const response = await fetch('/api/presets')
    if (!response.ok) throw new ApiError('unavailable', 'Could not load difficulties.')
    return ((await response.json()) as { difficulties: Difficulty[] }).difficulties
  },
  act: (id: string, revision: number, action: GameAction) =>
    request(`/api/games/${id}/actions`, { revision, action }),
  aiMove: (id: string, revision: number) => request(`/api/games/${id}/ai-move`, { revision }),
  resign: (id: string, revision: number) => request(`/api/games/${id}/resign`, { revision }),
  record: async (id: string, format: 'txt' | 'json'): Promise<string> => {
    const response = await fetch(`/api/games/${id}/${format === 'txt' ? 'record.txt' : 'record'}`)
    if (!response.ok) throw new ApiError('http', `Could not load the game record (${response.status}).`)
    return format === 'txt' ? response.text() : JSON.stringify(await response.json(), null, 2)
  },
}
