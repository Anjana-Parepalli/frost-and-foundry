import type { DepositSpec, MapInfo, MapPreset, OnlineStatus, Difficulty, GameAction, NewGameOptions, Position, Snapshot } from './types'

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

// A session reference: the game id, or ``<id>#<seat>`` for an online seat, so one browser
// can hold both seats of a game (or other games) without one key overwriting another.
export type InvitePreview = { map: MapInfo & { deposits: DepositSpec[] }; your_seat: 'white' | 'black'; joined: boolean; over: boolean; expired: boolean }

export const refOf = (s: Snapshot): string => (s.online ? `${s.id}#${s.online.seat}` : s.id)
const gid = (ref: string) => ref.split('#')[0]

// Invitations this browser created (shown again after a refresh until the guest joins).
const INVITES_KEY = 'frost-foundry-invites'
function invites(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(INVITES_KEY) ?? '{}') as Record<string, string>
  } catch {
    return {}
  }
}
export function inviteLink(gameId: string): string | null {
  const invite = invites()[gameId]
  // The secret travels in the fragment, which browsers never send to servers or in referrers.
  return invite ? `${location.origin}/#join=${gameId}.${invite}` : null
}
export function forgetInvite(gameId: string) {
  const all = invites()
  if (!(gameId in all)) return
  delete all[gameId]
  localStorage.setItem(INVITES_KEY, JSON.stringify(all))
}

// A join in progress: kept before the request is sent so a lost response can be retried
// with the same proposed seat key (the server accepts a repeat only with that key).
export const PENDING_JOIN_KEY = 'frost-foundry-join'
export type PendingJoin = { id: string; invite: string; seatKey: string }
export function newSeatKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(32))
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

function requestId(): string {
  return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`
}

async function send(path: string, body: unknown, ref?: string): Promise<Response> {
  const token = ref ? sessions()[ref] : undefined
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
      map: options.map && options.map !== 'custom' ? options.map : undefined,
      deposits: options.map === 'custom' ? options.deposits ?? [] : undefined,
    })) as Snapshot & { token?: string }
    const extra = created as Snapshot & { token?: string; invite?: string }
    if (extra.token) saveSession(refOf(created), extra.token)
    if (extra.invite) {
      localStorage.setItem(INVITES_KEY, JSON.stringify({ ...invites(), [created.id]: extra.invite }))
    }
    delete extra.token
    delete extra.invite
    return created as Snapshot
  },
  get: (ref: string) => request(`/api/games/${gid(ref)}`, undefined, ref),
  /** Cheap poll for online games: changes here mean a fresh snapshot is worth fetching. */
  status: async (ref: string): Promise<OnlineStatus> => {
    const response = await send(`/api/games/${gid(ref)}/status`, undefined, ref)
    if (!response.ok) {
      const data = await response.json().catch(() => null)
      const wait = Number(response.headers.get('Retry-After'))
      throw new ApiError(data?.detail?.code ?? (response.status >= 500 || response.status === 429 ? 'busy' : 'http'),
        data?.detail?.message ?? `Status check failed (${response.status}).`, response.status, Number.isFinite(wait) && wait > 0 ? wait : null)
    }
    return response.json()
  },
  /** What an invitation leads to (map and free seat), without accepting it. */
  previewInvite: (pending: PendingJoin) =>
    request(`/api/games/${pending.id}/join`, { invite: pending.invite, preview: true }) as unknown as Promise<InvitePreview>,
  /** Claim the open seat of an online game with this browser's proposed key. */
  join: async (pending: PendingJoin): Promise<Snapshot> => {
    const joined = await request(`/api/games/${pending.id}/join`, { invite: pending.invite, seat_key: pending.seatKey })
    if (joined.online) saveSession(refOf(joined), pending.seatKey)
    return joined
  },
  /** Difficulties, the server's minimum pause between spectated moves (0 when unpaced), and
   *  whether a client-chosen weather seed is honoured (the cloud service always draws its own). */
  presets: async (): Promise<{ difficulties: Difficulty[]; spectatorPauseS: number; seedsAllowed: boolean; online: boolean; maps: MapPreset[] }> => {
    const response = await fetch('/api/presets')
    if (!response.ok) throw new ApiError('unavailable', 'Could not load difficulties.', response.status)
    const data = (await response.json()) as { difficulties: Difficulty[]; spectator_pause_s?: number; client_seeds?: boolean; online?: boolean; maps?: MapPreset[] }
    return { difficulties: data.difficulties, spectatorPauseS: data.spectator_pause_s ?? 0, seedsAllowed: data.client_seeds ?? true,
      online: data.online ?? false, maps: data.maps ?? [] }
  },
  act: (ref: string, revision: number, action: GameAction) =>
    request(`/api/games/${gid(ref)}/actions`, { revision, action }, ref),
  /** The engine's turn: versus games and spectated games use separate routes and capacity. */
  aiMove: (id: string, revision: number, spectating: boolean) =>
    request(`/api/games/${id}/${spectating ? 'spectate-move' : 'ai-move'}`, { revision }, id),
  /** Online: end the game when the opponent has been silent on their turn past the limit. */
  claim: (ref: string, revision: number) =>
    request(`/api/games/${gid(ref)}/actions`, { revision, action: { type: 'claim_abandonment' } }, ref),
  resign: (ref: string, revision: number) => request(`/api/games/${gid(ref)}/resign`, { revision }, ref),
  record: async (ref: string, format: 'txt' | 'json'): Promise<string> => {
    const response = await text(`/api/games/${gid(ref)}/${format === 'txt' ? 'record.txt' : 'record'}`, ref)
    return format === 'txt' ? response.text() : JSON.stringify(await response.json(), null, 2)
  },
  positions: async (ref: string): Promise<Position[]> => {
    const response = await text(`/api/games/${gid(ref)}/positions`, ref)
    return (await response.json()) as Position[]
  },
}
