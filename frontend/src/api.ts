import type { Difficulty, GameAction, NewGameOptions, Position, Snapshot } from './types'

export class ApiError extends Error {
  code: string
  status: number
  /** Seconds the server asked us to wait before retrying (busy engines, spectator pacing, rate limits). */
  retryAfter: number | null
  constructor(code: string, message: string, status = 0, retryAfter: number | null = null) {
    super(message)
    this.code = code
    this.status = status
    this.retryAfter = retryAfter
  }
}

// Each game's secret session key, kept only in this browser. The server stores a digest.
const SESSIONS_KEY = 'frost-foundry-sessions'

function sessions(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(SESSIONS_KEY) ?? '{}') as Record<string, string>
  } catch {
    return {}
  }
}

function saveSession(id: string, token: string) {
  const all = sessions()
  all[id] = token
  // Keep the most recent games only.
  const ids = Object.keys(all)
  for (const old of ids.slice(0, Math.max(0, ids.length - 20))) delete all[old]
  localStorage.setItem(SESSIONS_KEY, JSON.stringify(all))
}

function requestId(): string {
  return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`
}

async function send(path: string, body: unknown, gameId?: string): Promise<Response> {
  const token = gameId ? sessions()[gameId] : undefined
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (token) headers.Authorization = `Bearer ${token}`
  const init: RequestInit = {
    method: body === undefined ? 'GET' : 'POST',
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  }
  try {
    return await fetch(path, init)
  } catch (first) {
    // A lost connection: retry once with the same request id, which the server answers idempotently.
    if (body === undefined) throw first
    await new Promise((r) => setTimeout(r, 1000))
    return fetch(path, init)
  }
}

async function request(path: string, body?: Record<string, unknown>, gameId?: string): Promise<Snapshot> {
  const payload = body === undefined ? undefined : { ...body, request_id: requestId() }
  const response = await send(path, payload, gameId)
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    const wait = Number(response.headers.get('Retry-After'))
    const retryAfter = Number.isFinite(wait) && wait > 0 ? wait : null
    if (detail && typeof detail === 'object' && 'code' in detail)
      throw new ApiError(detail.code, detail.message, response.status, retryAfter)
    // Throttling by API Gateway or Lambda arrives without our error body: treat it as busy.
    if (response.status === 503 || response.status === 429)
      throw new ApiError('busy', 'The server is busy. Retrying shortly.', response.status, retryAfter ?? 2)
    throw new ApiError('http', `The server rejected the request (${response.status}).`, response.status, retryAfter)
  }
  return data as Snapshot
}

async function text(path: string, gameId: string): Promise<Response> {
  const response = await send(path, undefined, gameId)
  if (!response.ok) throw new ApiError('http', `Could not load ${path} (${response.status}).`, response.status)
  return response
}

export const api = {
  create: async (options: NewGameOptions) => {
    const created = (await request('/api/games', {
      mode: options.mode,
      human: options.human,
      ai: options.ai,
      black_ai: options.mode === 'spectate' ? options.black_ai : undefined,
      seed: options.seed ?? undefined,
    })) as Snapshot & { token?: string }
    if (created.token) saveSession(created.id, created.token)
    delete created.token
    return created as Snapshot
  },
  get: (id: string) => request(`/api/games/${id}`, undefined, id),
  /** Difficulties, the server's minimum pause between spectated moves (0 when unpaced), and
   *  whether a client-chosen weather seed is honoured (the cloud service always draws its own). */
  presets: async (): Promise<{ difficulties: Difficulty[]; spectatorPauseS: number; seedsAllowed: boolean }> => {
    const response = await fetch('/api/presets')
    if (!response.ok) throw new ApiError('unavailable', 'Could not load difficulties.', response.status)
    const data = (await response.json()) as { difficulties: Difficulty[]; spectator_pause_s?: number; client_seeds?: boolean }
    return { difficulties: data.difficulties, spectatorPauseS: data.spectator_pause_s ?? 0, seedsAllowed: data.client_seeds ?? true }
  },
  act: (id: string, revision: number, action: GameAction) =>
    request(`/api/games/${id}/actions`, { revision, action }, id),
  /** The engine's turn: versus games and spectated games use separate routes and capacity. */
  aiMove: (id: string, revision: number, spectating: boolean) =>
    request(`/api/games/${id}/${spectating ? 'spectate-move' : 'ai-move'}`, { revision }, id),
  resign: (id: string, revision: number) => request(`/api/games/${id}/resign`, { revision }, id),
  record: async (id: string, format: 'txt' | 'json'): Promise<string> => {
    const response = await text(`/api/games/${id}/${format === 'txt' ? 'record.txt' : 'record'}`, id)
    return format === 'txt' ? response.text() : JSON.stringify(await response.json(), null, 2)
  },
  positions: async (id: string): Promise<Position[]> => {
    const response = await text(`/api/games/${id}/positions`, id)
    return (await response.json()) as Position[]
  },
}
