export type Colour = 'white' | 'black'
export type PieceKind = 'pawn' | 'knight' | 'bishop' | 'rook' | 'queen' | 'king'
export type Resource = 'gold' | 'iron' | 'coal'
export type WeatherName = 'clear' | 'snowfall' | 'blizzard'
export type Resources = Record<Resource, number>

export type MoveAction = { type: 'move'; from: string; to: string; promotion: PieceKind | null }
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
  phase: 'action' | 'round' | 'turn_start'
  token: string | null
  text: string
  square?: string
  from?: WeatherName
  to?: WeatherName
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
  king_upkeep: Record<WeatherName, number>
  factory_upkeep: Record<WeatherName, number>
  max_slide_range: Record<WeatherName, number>
  research: TechSpec[]
  weather_transitions: Record<WeatherName, Partial<Record<WeatherName, number>>>
}

export type GameMode = 'versus' | 'local' | 'spectate'
export type Seat = { type: 'human' } | { type: 'ai'; preset: string; label: string }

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
  forecast: { weather: WeatherName; probability: number }[]
  forecast_after_this_turn: boolean
  pieces: { square: string; owner: Colour; kind: PieceKind }[]
  factories: Factory[]
  deposits: { square: string; resource: Resource; controller: Colour | null }[]
  influence: Record<Colour, number[]>
  players: Record<Colour, PlayerInfo>
  result: { winner: Colour | null; reason: string } | null
  legal_actions: GameAction[]
  awaiting: 'human' | 'ai' | null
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
}
