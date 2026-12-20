export type Colour = 'white' | 'black'
export type PieceKind = 'pawn' | 'knight' | 'bishop' | 'rook' | 'queen' | 'king'
export type Resource = 'gold' | 'iron' | 'coal'
export type WeatherName = 'clear' | 'snowfall' | 'blizzard'
export type Resources = Record<Resource, number>

/** ``coal`` is the server's movement cost; it is present on moves in snapshots and ignored when submitted. */
export type MoveAction = { type: 'move'; from: string; to: string; promotion: PieceKind | null; coal?: number }
export type BuildAction = { type: 'build'; square: string; deploy: string }
export type ManufactureAction = { type: 'manufacture'; factory: string; piece: PieceKind }
export type ResearchAction = { type: 'research'; tech: string }
export type GameAction = MoveAction | BuildAction | ManufactureAction | ResearchAction

export interface TechSpec {
  id: string
  name: string
  category: string
  effect: string
  cost: Resources
  /** The technology that must be owned first (tiered rulesets only). */
  requires?: string
}

/** A deposit placement, as sent to the server for a custom map. */
export interface DepositSpec {
  square: string
  resource: Resource
}

export interface MapPreset {
  id: string
  name: string
  summary: string
  deposits: DepositSpec[]
}

export interface MapInfo {
  id: string
  name: string
  symmetric: boolean
  counts: Record<Resource, number>
}

export interface Factory {
  square: string
  owner: Colour
  deploy: string
  order: { piece: PieceKind; remaining: number; total: number } | null
}

export interface PlayerInfo {
  inventory: Resources
  income_per_turn: Resources
  factories: number
  in_check: boolean
  captured: PieceKind[]
  material: number
  technologies: string[]
  slide_range: number
  heating: Record<WeatherName, number>
  production_upkeep: Record<WeatherName, number>
  /** Cold exposure: 0 is warm; reaching ``threshold`` freezes the king. */
  exposure: { level: number; threshold: number; name: 'warm' | 'cold' | 'critical' | 'frozen' }
  /** Coal for king heating at this side's next turn start in the current weather. */
  heating_now: number
  /** The next turn start's heating, before any further spending this turn (server-computed). */
  heating_outlook: {
    available: number
    costs: { weather: WeatherName; probability: number; heating: number }[]
    p_unpaid: number
    freezes_if_unpaid: boolean
    unheated_turns_to_freeze: number
  }
}

export interface AiInfo {
  agent: string
  player: Colour
  action: GameAction
  description: string
  value?: number | null
  completed_depth?: number
  nodes?: number
  evaluations?: number
  chance_outcomes?: number
  elapsed_s?: number
  timed_out?: boolean
  fallback?: boolean
  root_candidates?: number
  legal_actions?: number
  candidates?: number
}

export interface HistoryEvent {
  type:
    | 'capture'
    | 'factory_destroyed'
    | 'weather'
    | 'resources'
    | 'king_frozen'
    | 'deployed'
    | 'production_paused'
    | 'deployment_blocked'
    | 'fuel'
    | 'exposure'
  phase: 'action' | 'round' | 'turn_start'
  token: string | null
  text: string
  square?: string
  /** Weather names for weather events; exposure levels for exposure events. */
  from?: WeatherName | number
  to?: WeatherName | number
  coal?: number
  level?: string
  player?: Colour
  piece?: PieceKind
  delta?: Resources
}

export interface HistoryEntry {
  ply: number
  round: number
  player: Colour
  actor: 'human' | 'ai'
  action: GameAction
  description: string
  notation: string
  check: boolean
  checkmate: boolean
  events: HistoryEvent[]
  action_delta: Resources
  engine?: { preset: string; completed_depth?: number; nodes?: number; elapsed_s?: number; value?: number | null }
}

export interface Config {
  round_limit: number
  passive_income: Resources
  deposit_yield: Resources
  capture_reward_gold: Partial<Record<PieceKind, number>>
  factory_cost: Resources
  max_factories_per_player: number | null
  production: Partial<Record<PieceKind, { cost: Resources; ticks: number }>>
  ruleset: string
  initial_stock: Resources
  king_upkeep: Record<WeatherName, number>
  exposure_threshold: number
  movement_cost: Record<PieceKind, Record<WeatherName, number>>
  factory_upkeep: Record<WeatherName, number>
  max_slide_range: Record<WeatherName, number>
  research: TechSpec[]
  weather_transitions: Record<WeatherName, Partial<Record<WeatherName, number>>>
}

export type GameMode = 'versus' | 'local' | 'spectate' | 'online'

/** Online games: this browser's seat, whether the opponent has joined, and the invitation's expiry (Unix seconds). */
export interface OnlineSeat {
  seat: Colour
  joined: boolean
  host: Colour
  invite_expires: number | null
  /** Seconds since the opponent last polled or moved, and whether this seat may claim the game. */
  opponent_idle: number
  claimable: boolean
  abandon_after: number
}

/** The lightweight poll for online games. */
export interface OnlineStatus {
  revision: number
  over: boolean
  joined: boolean
  opponent_idle?: number
  claimable?: boolean
}
export type Seat = { type: 'human' } | { type: 'ai'; preset: string; label: string }

/** A past position, rebuilt by the server for reviewing earlier moves. */
export interface Position {
  ply: number
  completed_rounds: number
  weather: WeatherName
  last_move: { from: string; to: string } | null
  notation: string | null
  pieces: Snapshot['pieces']
  factories: Factory[]
  exposure: Record<Colour, Snapshot['players']['white']['exposure']['name']>
}

export interface Snapshot {
  id: string
  seed: number | null
  revision: number
  mode: GameMode
  seats: Record<Colour, Seat>
  /** The side shown at the bottom by default: the human's side against an AI, otherwise White. */
  human: Colour
  ai: { preset: string; label: string } | null
  active: Colour
  completed_rounds: number
  weather: WeatherName
  max_slide_range: number
  /** Coal to move each kind of piece in the current weather, whatever the distance. */
  movement_cost: Record<PieceKind, number>
  forecast: { weather: WeatherName; probability: number }[]
  forecast_after_this_turn: boolean
  pieces: { square: string; owner: Colour; kind: PieceKind }[]
  factories: Factory[]
  deposits: { square: string; resource: Resource; controller: Colour | null }[]
  map?: MapInfo
  influence: Record<Colour, number[]>
  players: Record<Colour, PlayerInfo>
  result: { winner: Colour | null; reason: string } | null
  legal_actions: GameAction[]
  /** King-safe moves that only lack coal: shown, never playable. */
  unaffordable_moves: MoveAction[]
  awaiting: 'human' | 'ai' | 'opponent' | null
  online?: OnlineSeat
  last_ai: AiInfo | null
  history: HistoryEntry[]
  config: Config
}

/** A server-defined AI difficulty, weakest first in ``/api/presets``. */
export interface Difficulty {
  id: string
  name: string
  time_budget_s: number
  description: string
}

export interface NewGameOptions {
  mode: GameMode
  human: Colour
  ai: string
  black_ai: string
  seed: number | null
  /** A preset id, or 'custom' with ``deposits``. */
  map?: string
  deposits?: DepositSpec[]
}
