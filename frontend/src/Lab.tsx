import { useEffect, useState } from 'react'
import { Tip } from './Tip'

// Shapes served by GET /api/lab. Every number is read from a saved benchmark file.
interface Source {
  file: string
  timestamp_utc: string
  revision: string
  dirty: boolean
}
interface CapRow {
  cap: number | null
  games: number
  branching_mean: number
  branching_max: number
  action_share: Record<'Move' | 'BuildFactory' | 'Manufacture', number>
  max_factories_mean: number
  results: Record<string, number>
}
interface TransitionRow {
  metric: string
  label: string
  before_ms: number
  after_ms: number
}
interface BudgetRow {
  ply: number
  budget_s: number
  legal_actions: number
  weather: string
  completed_depth: number
  nodes: number
  chance_outcomes: number
  fallback: boolean
}
interface Match {
  source: Source
  era: string
  experiment: string
  agents: [string, string]
  games: number
  seeds: number[]
  record: { wins: number; losses: number; draws: number }
  reasons: Record<string, number>
  latency_mean_s: [number, number]
  depth_mean: [number | null, number | null]
  depth_by_colour: Record<string, { white: number | null; black: number | null }>
  budget: { time_s: number | null; max_nodes: number | null }
  round_limit: number
  research: number
}
interface CoalRow {
  source: Source
  stage: 'screen' | 'held-out'
  variant: string
  agents: [string, string]
  games: number
  seeds: [number, number]
  reasons: Record<string, number>
  risk_share: number
  frozen_kings: number
  warned_freezes: number
  coal_min_median: number
  coal_min_p10: number
  coal_deposits_mean: number
  round_limit: number
}

interface EngineSide {
  latency_mean_s: number | null
  latency_p95_of_game_p95_s: number | null
  latency_max_s: number | null
  depth_mean: number | null
}

interface EngineRun {
  source: Source
  experiment: string
  question: string
  first: string
  second: string
  games: number
  pairs: number
  seeds: [number, number]
  budget_s: number | null
  max_nodes: number | null
  round_limit: number
  wins: number
  losses: number
  draws: number
  score_rate: number
  score_ci95: [number, number]
  reasons: Record<string, number>
  agents: Record<string, EngineSide>
}

interface DepthRow {
  preset: string
  name: string
  time_budget_s: number
  positions: number
  depth_mean: number
  depth_min: number
  depth_max: number
  nodes_mean: number
  latency_max_s: number
}

interface WinterRow {
  source: Source
  variant: string
  ruleset: string
  agents: string[]
  stage: 'screen' | 'held-out'
  games: number
  distinct_games: number
  player_games: number
  seeds: number[]
  round_limit: number
  endings: Record<string, number>
  checkmate_share: number
  round_limit_share: number
  frozen_share: number
  exposed_player_share: number
  critical_player_share: number
  cold_episodes: number
  cold_recoveries: number
  cold_episodes_frozen: number
  movement_coal: number
  heating_coal: number
  production_coal: number
  fuel_constrained_decision_share: number | null
  reconciliation_failures: number
  targets: Record<string, boolean | null>
}

interface LabData {
  coal: { rows: CoalRow[] }
  winter: { rows: WinterRow[] }
  engine: { runs: EngineRun[]; difficulty_depth: { source: Source; weather_positions: Source; rows: DepthRow[] } }
  factory_cap: { source: Source; era: string; seeds: number; round_limit: number; rows: CapRow[] }
  transitions: { sources: Source[]; era: string; samples: { random_plies: number; greedy_decisions: number }; rows: TransitionRow[] }
  search_budget: {
    source: Source
    era: string
    config: { root_width: number; inner_width: number; max_depth: number; weather_model: string }
    rows: BudgetRow[]
  }
  matches: Match[]
  ablation_file: string
  evidence: string[]
}

const evidenceUrl = (file: string) => `/api/lab/evidence/${encodeURIComponent(file)}`
const fmt = (n: number, digits = 1) => n.toFixed(digits)
const capName = (cap: number | null) => (cap === null ? 'Unlimited' : `${cap} per player`)
const AGENT: Record<string, string> = {
  boreas: 'Boreas',
  'boreas-persist': 'Boreas, weather assumed to persist',
  greedy: 'Greedy',
  random: 'Random',
}
// Milestone 6 engine names (current rules).
const ENGINE: Record<string, string> = {
  boreas: 'Improved Boreas',
  'boreas-base': 'Previous Boreas',
  'boreas-persist': 'Improved, weather assumed to hold',
  'boreas-hybrid1': 'Improved, 1 weather change modelled',
  'boreas-hybrid2': 'Improved, 2 weather changes modelled',
  'boreas-persist@1': 'Commander (1 s)',
  'boreas-persist@0.5': 'Recruit (0.5 s)',
  greedy: 'Greedy',
  'greedy-winter': 'Greedy (winter evaluation)',
  random: 'Random',
}
const ECONOMY: Record<string, string> = {
  'm7-legacy': 'Milestone 6 rules: free moves, king freezes at once',
  'm7-cold': 'Less coal, dearer heating, cold exposure; free moves',
  'm7-candidate': 'Same, plus coal to move (current rules)',
  'm7-cheap-move': 'Same, moves one coal cheaper',
  'm7-start-35': 'Current rules with 35 starting coal',
}
const VARIANT: Record<string, string> = {
  baseline: 'Milestone 6 rules',
  'start-coal-15': 'Start with 15 coal',
  'passive-coal-1': '1 passive coal a turn',
  'blizzard-king-4': 'King burns 4 in a blizzard',
  'coal-yield-3': 'Coal deposits yield 3',
  'lean-coal': '1 passive coal and deposits yield 2',
}
const pct = (x: number) => `${Math.round(x * 100)}%`
const endings = (reasons: Record<string, number>) =>
  Object.entries(reasons)
    .map(([k, n]) => `${n} ${REASONS[k] ?? k.toLowerCase()}`)
    .join(', ')
const REASONS: Record<string, string> = { CHECKMATE: 'checkmate', ROUND_LIMIT: 'round limit', KING_FROZEN: 'frozen king', STALEMATE: 'stalemate' }

function Evidence({ sources, note }: { sources: Source[]; note?: string }) {
  return (
    <p className="evidence">
      Raw evidence:{' '}
      {sources.map((s, i) => (
        <span key={s.file}>
          {i > 0 && ', '}
          <a href={evidenceUrl(s.file)} target="_blank" rel="noreferrer">
            {s.file}
          </a>
        </span>
      ))}
      . Revision {sources[0].revision}
      {sources.some((s) => s.dirty) ? ' with uncommitted changes' : ''}. {note}
    </p>
  )
}

function Era({ era }: { era: string }) {
  return (
    <span className={`era era-${era === 'technology-enabled' ? 'tech' : 'pre'}`}>
      {era === 'technology-enabled' ? 'With technologies' : 'Before technologies'}
    </span>
  )
}

/** A horizontal bar with its value printed beside it; the scale is shared within one chart. */
function Bar({ value, max, label, tone = 'a', tip }: { value: number; max: number; label: string; tone?: string; tip: string }) {
  return (
    <Tip text={tip}>
      <span className="bar-track">
        {/* Every bar shares one scale: the track minus room for the value label. */}
        <span className={`bar bar-${tone}`} style={{ width: `max(2px, calc((100% - 4.5rem) * ${value / max}))` }} />
        <span className="bar-value">{label}</span>
      </span>
    </Tip>
  )
}

function FactoryCap({ d }: { d: LabData['factory_cap'] }) {
  const max = Math.max(...d.rows.map((r) => r.branching_mean))
  const shares: [keyof CapRow['action_share'], string, string][] = [
    ['Move', 'Piece moves', 'a'],
    ['BuildFactory', 'Factory builds', 'b'],
    ['Manufacture', 'Production orders', 'c'],
  ]
  return (
    <section className="lab-section">
      <header>
        <h2>How the factory limit shapes the search space</h2>
        <Era era={d.era} />
      </header>
      <p className="lab-lede">
        Mean number of legal actions per position, by how many factories each player may own. The same{' '}
        {d.seeds} seeded games of uniformly random play ({d.round_limit}-round limit) were replayed under each limit.
      </p>
      <div className="lab-chart" role="table" aria-label="Mean branching by factory limit">
        {d.rows.map((r) => (
          <div className="lab-row" role="row" key={String(r.cap)}>
            <span className="lab-key" role="rowheader">
              {capName(r.cap)}
            </span>
            <span role="cell">
              <Bar
                value={r.branching_mean}
                max={max}
                label={fmt(r.branching_mean)}
                tip={`${capName(r.cap)}: mean ${fmt(r.branching_mean)} legal actions, largest ${r.branching_max}, over ${r.games} games.`}
              />
            </span>
            <span className="lab-aside" role="cell">
              largest {r.branching_max}
            </span>
          </div>
        ))}
      </div>
      <h3>What the random player chose</h3>
      <ul className="lab-legend" aria-label="Legend">
        {shares.map(([, name, tone]) => (
          <li key={name}>
            <span className={`lab-swatch bar-${tone}`} /> {name}
          </li>
        ))}
      </ul>
      <div className="lab-chart" role="table" aria-label="Share of chosen actions by factory limit">
        {d.rows.map((r) => (
          <div className="lab-row" role="row" key={String(r.cap)}>
            <span className="lab-key" role="rowheader">
              {capName(r.cap)}
            </span>
            <span className="stack" role="cell">
              {shares.map(([key, name, tone]) => (
                <Tip key={key} text={`${name}: ${fmt(r.action_share[key] * 100)}% of chosen actions.`}>
                  <span className={`stack-part bar-${tone}`} style={{ width: `${r.action_share[key] * 100}%` }}>
                    {r.action_share[key] >= 0.12 ? `${Math.round(r.action_share[key] * 100)}%` : ''}
                  </span>
                </Tip>
              ))}
            </span>
            <span className="lab-aside" role="cell">
              {fmt(r.max_factories_mean)} factories
            </span>
          </div>
        ))}
      </div>
      <p className="lab-note">
        The game uses a limit of two. Limiting factories mainly removes repeated construction choices; the opening
        position still offers 58 of them, so the largest positions barely shrink. Every game here reached the round
        limit: random play says nothing about balance or strong play.
      </p>
      <Evidence sources={[d.source]} note="Experiment E1 in EXPERIMENTS.md." />
    </section>
  )
}

function Transitions({ d }: { d: LabData['transitions'] }) {
  return (
    <section className="lab-section">
      <header>
        <h2>Making the simulation cheaper</h2>
        <Era era={d.era} />
      </header>
      <p className="lab-lede">
        Time per operation before and after three changes: a conservative pre-filter of possible attackers for king
        safety, an existence check that stops at the first legal action when testing for checkmate and stalemate, and a
        trusted transition path for actions the engine already generated as legal.
      </p>
      <ul className="lab-legend" aria-label="Legend">
        <li>
          <span className="lab-swatch bar-base" /> Before
        </li>
        <li>
          <span className="lab-swatch bar-a" /> After
        </li>
      </ul>
      <div className="lab-pairs">
        {d.rows.map((r) => {
          const max = Math.max(r.before_ms, r.after_ms)
          return (
            <div className="lab-pair" key={r.metric}>
              <h3>
                {r.label} <span className="speedup">{fmt(r.before_ms / r.after_ms)}× faster</span>
              </h3>
              <Bar value={r.before_ms} max={max} tone="base" label={`${fmt(r.before_ms)} ms`} tip={`Before: ${fmt(r.before_ms, 2)} ms`} />
              <Bar value={r.after_ms} max={max} label={`${fmt(r.after_ms)} ms`} tip={`After: ${fmt(r.after_ms, 2)} ms`} />
            </div>
          )
        })}
      </div>
      <p className="lab-note">
        {d.samples.random_plies} plies of seeded random games through the validated rules, and the first{' '}
        {d.samples.greedy_decisions} decisions of the greedy agent. Each panel has its own scale. One run per label on a
        laptop, with no repeated timing; equivalence of the faster paths is checked by the test suite.
      </p>
      <Evidence sources={d.sources} note="Experiment E2." />
    </section>
  )
}

function SearchBudget({ d }: { d: LabData['search_budget'] }) {
  const budgets = [...new Set(d.rows.map((r) => r.budget_s))].sort((a, b) => a - b)
  const plies = [...new Set(d.rows.map((r) => r.ply))].sort((a, b) => a - b)
  const cell = (ply: number, budget: number) => d.rows.find((r) => r.ply === ply && r.budget_s === budget)!
  const maxDepth = Math.max(...d.rows.map((r) => r.completed_depth))
  return (
    <section className="lab-section">
      <header>
        <h2>How deep Boreas sees in the time it is given</h2>
        <Era era={d.era} />
      </header>
      <p className="lab-lede">
        Completed search depth, in actions ahead, for five positions from one seeded game. Brighter cells search deeper;
        the smaller figure is the number of positions examined.
      </p>
      <div className="table-scroll">
      <table className="heat">
        <thead>
          <tr>
            <th scope="col">Position</th>
            {budgets.map((b) => (
              <th scope="col" key={b}>
                {b} s
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {plies.map((p) => {
            const first = cell(p, budgets[0])
            return (
              <tr key={p}>
                <th scope="row">
                  Ply {p}
                  <small>
                    {first.legal_actions} actions, {first.weather.toLowerCase()}
                  </small>
                </th>
                {budgets.map((b) => {
                  const r = cell(p, b)
                  return (
                    <td key={b} className={`heat-${Math.min(4, Math.max(1, r.completed_depth - (maxDepth - 4)))}`}>
                      <strong>{r.completed_depth}</strong>
                      <small>{r.nodes.toLocaleString()} positions</small>
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
      </div>
      <p className="lab-note">
        Selective search: {d.config.root_width} candidate actions at the root and {d.config.inner_width} below, with
        every weather outcome weighed after each round. Depth is limited by those widths and by Python transition cost.
        Wall-clock search is not exactly reproducible, and this is one run per cell.
      </p>
      <Evidence sources={[d.source]} note="Experiment E3." />
    </section>
  )
}

function Matches({ matches }: { matches: Match[] }) {
  return (
    <section className="lab-section">
      <header>
        <h2>Agents against each other</h2>
      </header>
      <p className="lab-lede">
        Small smoke matches: each seed is played twice with colours swapped, and the weather is drawn from the seed.
        These show that every agent finishes games with legal actions; they are far too few to rank strength.
      </p>
      <div className="table-scroll">
        <table className="lab-table">
          <thead>
            <tr>
              <th scope="col">Match</th>
              <th scope="col">Rules</th>
              <th scope="col">Games</th>
              <th scope="col">Round limit</th>
              <th scope="col">First agent W–L–D</th>
              <th scope="col">Endings</th>
              <th scope="col">Boreas budget</th>
              <th scope="col">Research actions</th>
              <th scope="col">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {matches.map((m) => {
              const boreas = m.agents.some((a) => a.startsWith('boreas'))
              return (
                <tr key={m.source.file}>
                  <th scope="row">
                    {AGENT[m.agents[0]] ?? m.agents[0]} v {AGENT[m.agents[1]] ?? m.agents[1]}
                  </th>
                  <td>
                    <Era era={m.era} />
                  </td>
                  <td>{m.games}</td>
                  <td>{m.round_limit}</td>
                  <td>
                    {m.record.wins}–{m.record.losses}–{m.record.draws}
                  </td>
                  <td>
                    {Object.entries(m.reasons)
                      .map(([k, n]) => `${n} ${REASONS[k] ?? k.toLowerCase()}`)
                      .join(', ')}
                  </td>
                  <td>
                    {!boreas
                      ? 'No search'
                      : m.budget.max_nodes !== null
                        ? `${m.budget.max_nodes} positions`
                        : `${m.budget.time_s} s`}
                  </td>
                  <td>{m.era === 'technology-enabled' ? m.research : 'Not in rules'}</td>
                  <td>
                    <a href={evidenceUrl(m.source.file)} target="_blank" rel="noreferrer">
                      JSON
                    </a>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="lab-note">
        Round limits are below the game's 100 to keep runs short. The technology-enabled
        Boreas match uses a fixed number of positions per move, so it is reproducible but not comparable with the timed
        runs. No confidence intervals: at most six games per match.
      </p>
      <p className="evidence">
        Experiments E4 and E5. An earlier run whose results file failed to save is kept as{' '}
        <a href={evidenceUrl('match-smoke-unsaved-json-20261219.log')} target="_blank" rel="noreferrer">
          its console log
        </a>
        .
      </p>
    </section>
  )
}

function Fidelity({ matches, file }: { matches: Match[]; file: string }) {
  const ablation = matches.find((m) => m.source.file === file)
  if (!ablation) return null
  const rows: [string, string, number | null][] = []
  for (const [agent, depth] of Object.entries(ablation.depth_by_colour))
    for (const colour of ['white', 'black'] as const) rows.push([agent, colour, depth[colour]])
  const max = Math.max(...rows.map((r) => r[2] ?? 0))
  const { wins, losses, draws } = ablation.record
  return (
    <section className="lab-section">
      <header>
        <h2>Modelling the weather costs depth</h2>
        <Era era={ablation.era} />
      </header>
      <p className="lab-lede">
        Boreas weighs every possible weather change after each round. A copy that assumes today's weather persists
        builds a narrower tree and reaches deeper in the same {ablation.budget.time_s} s. Mean completed depth by
        side:
      </p>
      <ul className="lab-legend" aria-label="Legend">
        <li>
          <span className="lab-swatch bar-a" /> Weather-aware Boreas
        </li>
        <li>
          <span className="lab-swatch bar-b" /> Weather assumed to persist
        </li>
      </ul>
      <div className="lab-chart" role="table" aria-label="Mean search depth by model and side">
        {rows.map(([agent, colour, depth]) => (
          <div className="lab-row" role="row" key={agent + colour}>
            <span className="lab-key" role="rowheader">
              {agent === 'boreas' ? 'Weather-aware' : 'Persistent'}, as {colour}
            </span>
            <span role="cell">
              {depth !== null && (
                <Bar
                  value={depth}
                  max={max}
                  tone={agent === 'boreas' ? 'a' : 'b'}
                  label={fmt(depth, 2)}
                  tip={`${AGENT[agent]} as ${colour}: mean depth ${fmt(depth, 2)} actions.`}
                />
              )}
            </span>
          </div>
        ))}
      </div>
      <p className="lab-note">
        Over {ablation.games} games the weather-aware search scored {wins}–{losses}–{draws} against the persistent one.
        As Black, a weather branch sits directly below the root, so the aware search loses the most depth there. This is
        a search-efficiency effect under a fixed time budget in a tiny sample. It does not show that modelling weather
        is useless, and it cannot be separated from colour effects. The game keeps the weather-aware model.
      </p>
      <Evidence sources={[ablation.source]} note="Experiment E4." />
    </section>
  )
}

function CoalStudy({ rows }: { rows: CoalRow[] }) {
  return (
    <section className="lab-section">
      <header>
        <h2>Is coal a real constraint?</h2>
      </header>
      <p className="lab-lede">
        Each rule variant was played by fixed agents, both colours from each seed. "At risk" counts the share of
        player-games with at least one decision where the king could freeze next turn in some possible weather. A
        warned freeze is one preceded by at least two decisions at risk.
      </p>
      <div className="table-scroll">
        <table className="lab-table">
          <thead>
            <tr>
              <th scope="col">Rules</th>
              <th scope="col">Players</th>
              <th scope="col">Seeds</th>
              <th scope="col">Games</th>
              <th scope="col">At risk</th>
              <th scope="col">Frozen kings (warned)</th>
              <th scope="col">Lowest coal, median</th>
              <th scope="col">Endings</th>
              <th scope="col">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.source.file}>
                <th scope="row">{VARIANT[r.variant] ?? r.variant}</th>
                <td>
                  {ENGINE[r.agents[0]] ?? r.agents[0]} v {ENGINE[r.agents[1]] ?? r.agents[1]}
                </td>
                <td>
                  {r.stage === 'held-out' ? 'Held out ' : ''}
                  {r.seeds[0]}–{r.seeds[1]}
                </td>
                <td>{r.games}</td>
                <td>{pct(r.risk_share)}</td>
                <td>
                  {r.frozen_kings} ({r.warned_freezes})
                </td>
                <td>{r.coal_min_median}</td>
                <td>{endings(r.reasons)}</td>
                <td>
                  <a href={evidenceUrl(r.source.file)} target="_blank" rel="noreferrer">
                    JSON
                  </a>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="lab-note">
        Rules of milestone 6, before the winter economy. No single change put any king at risk: under those rules coal piles up, and the lowest reserve in a typical
        game is the starting stock or more. Cutting two coal sources at once did create freezes, but almost none were
        warned, and more games ran to the round limit. So the rules were not changed. The variant that cuts two sources
        was added after the screen and is exploratory. Experiment E7.
      </p>
    </section>
  )
}

const TARGETS: [string, string][] = [
  ['exposure_at_least_20pct_player_games', 'cold in at least 20% of player-games'],
  ['frozen_at_most_20pct_games', 'frozen kings in at most 20% of games'],
  ['round_limit_rise_at_most_10pp', 'round-limit draws up by at most 10 points'],
  ['checkmate_fall_at_most_15pp', 'checkmates down by at most 15 points'],
]

const WINTER_NOTE =
  'No configuration met every target on the screen, so by the rule fixed in advance none was adopted, and the default ' +
  'stayed the specified candidate; it was then kept by product decision. On the screen the candidate froze kings in 25% of greedy ' +
  'games (limit 20%); cheaper moves and free moves left too few kings cold; 35 starting coal still froze 15% and cut ' +
  'cold spells below 20%. On held-out seeds with Boreas the candidate met every target: 19% frozen, all of them the ' +
  "greedy side, and Boreas never froze. Random players freeze often under every winter rule set because they ignore coal. " +
  'Samples are small (16–20 distinct games per row). Experiment E11.'

function WinterStudy({ rows }: { rows: WinterRow[] }) {
  return (
    <section className="lab-section">
      <header>
        <h2>The winter economy</h2>
      </header>
      <p className="lab-lede">
        Five rule sets, each played by the same agents from the same seeds. "Cold" counts player-games in which a king
        went unheated at least once; "recovered" counts cold spells that ended warm again. In self-play the colour-swapped
        game repeats the first, so the distinct game count is shown. Greedy and Boreas games stop at 60 rounds, random
        games run the full 100.
      </p>
      <div className="table-scroll">
        <table className="lab-table">
          <thead>
            <tr>
              <th scope="col">Rules</th>
              <th scope="col">Players</th>
              <th scope="col">Seeds</th>
              <th scope="col">Distinct games</th>
              <th scope="col">Checkmate</th>
              <th scope="col">Round limit</th>
              <th scope="col">Frozen</th>
              <th scope="col">Cold</th>
              <th scope="col">Recovered</th>
              <th scope="col">Coal per player: moves, heating, factories</th>
              <th scope="col">Targets met</th>
              <th scope="col">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const judged = TARGETS.filter(([k]) => r.targets[k] !== undefined && r.targets[k] !== null)
              const met = judged.filter(([k]) => r.targets[k]).length
              const missed = judged.filter(([k]) => !r.targets[k]).map(([, label]) => label)
              return (
                <tr key={r.source.file}>
                  <th scope="row">{ECONOMY[r.variant] ?? r.variant}</th>
                  <td>
                    {ENGINE[r.agents[0]] ?? r.agents[0]} v {ENGINE[r.agents[1]] ?? r.agents[1]}
                  </td>
                  <td>
                    {r.stage === 'held-out' ? 'Held out ' : ''}
                    {r.seeds[0]}–{r.seeds[1]}
                  </td>
                  <td>{r.distinct_games}</td>
                  <td>{pct(r.checkmate_share)}</td>
                  <td>{pct(r.round_limit_share)}</td>
                  <td>{pct(r.frozen_share)}</td>
                  <td>{pct(r.exposed_player_share)}</td>
                  <td>
                    {r.cold_episodes ? `${r.cold_recoveries} of ${r.cold_episodes}` : 'none'}
                  </td>
                  <td>
                    {fmt(r.movement_coal, 0)}, {fmt(r.heating_coal, 0)}, {fmt(r.production_coal, 0)}
                  </td>
                  <td title={missed.length ? `Missed: ${missed.join('; ')}` : 'All met'}>
                    {r.variant === 'm7-legacy' ? 'reference' : `${met} of ${judged.length}`}
                  </td>
                  <td>
                    <a href={evidenceUrl(r.source.file)} target="_blank" rel="noreferrer">
                      JSON
                    </a>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="lab-note">{WINTER_NOTE}</p>
    </section>
  )
}

function EngineStudy({ d }: { d: LabData['engine'] }) {
  const depth = d.difficulty_depth
  const maxDepth = depth ? Math.max(...depth.rows.map((r) => r.depth_max)) : 1
  return (
    <section className="lab-section">
      <header>
        <h2>Strengthening Boreas</h2>
      </header>
      <p className="lab-lede">
        The improved engine adds threat, mobility and coal-runway terms to its evaluation and never prunes captures,
        checks or rescues of attacked pieces. "Every outcome" means the search branches on each possible weather change.
        All four difficulties use the improved engine with the weather assumed to hold, the strongest model at equal
        time below. Each pair of seeds is played with colours swapped. Scores count a win as 1 and a draw as ½; the range
        is a bootstrap over seeds and is wide at this sample size.
      </p>
      <div className="table-scroll">
        <table className="lab-table">
          <thead>
            <tr>
              <th scope="col">Comparison</th>
              <th scope="col">Budget</th>
              <th scope="col">Games</th>
              <th scope="col">W–L–D</th>
              <th scope="col">Score of the first engine</th>
              <th scope="col">Mean depth</th>
              <th scope="col">Slowest move</th>
              <th scope="col">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {d.runs.map((r) => {
              const a = r.agents[r.first]
              const b = r.agents[r.second]
              return (
                <tr key={r.source.file}>
                  <th scope="row">
                    {ENGINE[r.first] ?? r.first} v {ENGINE[r.second] ?? r.second}
                    <span className="lab-sub">{r.question}</span>
                  </th>
                  <td>
                    {r.max_nodes !== null
                      ? `${r.max_nodes} positions`
                      : r.budget_s !== null
                        ? `${r.budget_s} s`
                        : 'Each its own'}
                  </td>
                  <td>{r.games}</td>
                  <td>
                    {r.wins}–{r.losses}–{r.draws}
                  </td>
                  <td>
                    <Bar
                      value={r.score_rate}
                      max={1}
                      label={`${fmt(r.score_rate, 2)} (${fmt(r.score_ci95[0], 2)}–${fmt(r.score_ci95[1], 2)})`}
                      tip={`Bootstrap range over ${r.pairs} seeds: ${fmt(r.score_ci95[0], 2)} to ${fmt(r.score_ci95[1], 2)}`}
                    />
                  </td>
                  <td>
                    {fmt(a.depth_mean ?? 0)} v {fmt(b.depth_mean ?? 0)}
                  </td>
                  <td>
                    {fmt(a.latency_max_s ?? 0, 2)} s v {fmt(b.latency_max_s ?? 0, 2)} s
                  </td>
                  <td>
                    <a href={evidenceUrl(r.source.file)} target="_blank" rel="noreferrer">
                      JSON
                    </a>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {depth && (
        <>
          <h3>How far each difficulty looks</h3>
          <div className="table-scroll">
            <table className="lab-table">
              <thead>
                <tr>
                  <th scope="col">Difficulty</th>
                  <th scope="col">Thinking time</th>
                  <th scope="col">Actions ahead, mean (range)</th>
                  <th scope="col">Positions searched, mean</th>
                  <th scope="col">Slowest move</th>
                </tr>
              </thead>
              <tbody>
                {depth.rows.map((r) => (
                  <tr key={r.preset}>
                    <th scope="row">{r.name}</th>
                    <td>{r.time_budget_s} s</td>
                    <td>
                      <Bar
                        value={r.depth_mean}
                        max={maxDepth}
                        label={`${fmt(r.depth_mean)} (${r.depth_min}–${r.depth_max})`}
                        tip={`Over ${r.positions} fixed positions`}
                      />
                    </td>
                    <td>{Math.round(r.nodes_mean).toLocaleString()}</td>
                    <td>{fmt(r.latency_max_s, 2)} s</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Evidence
            sources={[depth.source, depth.weather_positions]}
            note="Experiment E10: one search per position in a single process, on 10 positions from seeded games. General and Marshal were not played against each other within the benchmark time cap, so their order rests on depth, not on games."
          />
        </>
      )}
      <p className="lab-note">
        Experiments E8 to E10. Engine weights were set by hand before these runs, not tuned on these seeds.
      </p>
    </section>
  )
}

export function Lab() {
  const [data, setData] = useState<LabData | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    fetch('/api/lab')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`The server answered ${r.status}.`))))
      .then(setData)
      .catch((e: Error) => setError(`Could not load the measurements. ${e.message}`))
  }, [])
  return (
    <main className="lab">
      <div className="lab-inner">
        <header className="lab-head">
          <h1>Engine laboratory</h1>
          <p>
            What was measured while building Boreas and the rules it plays. Every figure is read from a saved benchmark
            file at the moment you open this page. Runs marked "Before technologies" used the rules as they were before
            research was added; they are kept as historical evidence and were not rerun.
          </p>
        </header>
        {error && <p className="error" role="alert">{error}</p>}
        {!data && !error && <p>Loading measurements…</p>}
        {data && (
          <>
            <EngineStudy d={data.engine} />
            <WinterStudy rows={data.winter.rows} />
            <CoalStudy rows={data.coal.rows} />
            <FactoryCap d={data.factory_cap} />
            <Transitions d={data.transitions} />
            <SearchBudget d={data.search_budget} />
            <Fidelity matches={data.matches} file={data.ablation_file} />
            <Matches matches={data.matches} />
          </>
        )}
      </div>
    </main>
  )
}
