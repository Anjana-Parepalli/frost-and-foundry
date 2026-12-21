# Frost & Foundry — Cloud Design

Companion to [ARCHITECTURE.md](ARCHITECTURE.md). Code: `cloud/` (codec, store, service, archive, handlers), templates `cloud/template.yaml` (backend) and `cloud/edge.yaml` (CloudFront), scripts `cloud/build.sh` and `cloud/deploy.sh`. Tests: `tests/test_cloud_service.py`.

## 1. Logical search interface

`api.controller.choose_ai_action(state, preset) -> (action, statistics)`:
- **Inputs:** an immutable state and a server-owned difficulty.
- **Independence:** it knows nothing of HTTP or storage.
- **Validation:** `apply_ai_action` checks the returned action against `legal_actions` before committing.
- **Shared:** the local server and both AI functions call these same two functions, so the search could later move to its own service without touching rules or storage.

## 2. Codec (`cloud/codec.py`, version 1)

- **Format:** explicit JSON with no pickle. `GameState` cannot be pickled anyway (E12).
- **Session document:**
  - codec version, id, seed, created time, revision, seats
  - ruleset id and fingerprint, engine version
  - start and current states
  - full weather-RNG state, last engine statistics, resignation, ply count
- **States** encode every field:
  - board: a compact piece code with the double-step flag
  - non-default map tiles
  - inventories, weather, side to move, completed rounds
  - factories with orders, result, technologies, cold exposure
- **Weather RNG:** the full Mersenne Twister state (625 words) is stored as packed base64 (3.4 KB), not seed plus draw count. That is exact by construction and does not depend on how many draws a weather sample consumes.
- **Rulesets:** looked up by id in `RULESETS` and verified against the stored fingerprint, the same sha256 the records carry. A mismatch, an unknown ruleset, or history that disagrees with the ply count refuses to load. Existing games therefore keep their original rules; a rules change must get a new ruleset id.
- **Tested:** round trip of a 60-ply game, including the snapshot, the next weather draws and every state field. Refusals on a changed fingerprint, unknown ruleset, short history and wrong config.

## 3. Data model (one DynamoDB table)

| Item | Key | Attributes |
| --- | --- | --- |
| Session state | `pk=G#<id>`, `sk=S` | `doc` (gzip JSON session document), `rev`, `token` (SHA-256 of the session key), `mode`, `status` (active/over), `archive` (none/pending/archived), `updated`, `last_req`, `next_ai_at`, `ai_owner`/`ai_until` (engine claim), `expiring`, `gsi1pk`/`gsi1sk` |
| History entry | `pk=G#<id>`, `sk=H#<ply:06d>` | `entry` (gzip JSON: action, notation, events, engine statistics, request id). Append-only. |
| Lease slot | `pk=SLOT#interactive|spectator`, `sk=<n>` | `owner`, `until`, `game` |
| Abuse counter | `pk=RATE#create#<ip>`, `sk=<hour>` | `n`, `ttl` (DynamoDB TTL; counters only) |

**Background-work index** `gsi1`: sparse, keys only, partition `gsi1pk` ∈ {`active`, `archive`, `expiring`} and sort `gsi1sk` = last activity. Finished, archived games leave the index.

**Item sizes** (from E12):
- state item: about 2–6 KB compressed, far below the 400 KB limit;
- history entry: under 1 KB.

A move writes the state item and one history item and never rewrites history, so the E12 write amplification (16.8 MB per 200-ply game when history is rewritten) does not occur.

## 4. Commit protocol

- **Human action or resign:** load (consistent) → controller (validates; the RNG is used only on success) → `TransactWriteItems`:
  - `Put` the state, with `rev = :expected AND attribute_not_exists(expiring)`;
  - `Put` each new history item, with `attribute_not_exists(pk)`.
  - A resignation has no history item, so it is a single conditional `PutItem`.
- **Idempotency:** each mutation carries a `request_id` (the client generates one per request and reuses it on its single automatic retry after a network failure). It is stored as `last_req` and in the history entry. A request whose revision is behind, with the same `request_id` as the last commit, returns the current snapshot.
- **Rejected requests write nothing:** illegal, stale, out-of-turn, wrong-mode, paced and busy requests change no revision, resources or RNG state (tested).

## 5. Admission (fixed lease slots)

- **Claim:**
  1. For each slot in random order, run `UpdateItem SET owner, until, game` with `attribute_not_exists(owner) OR until < :now`. The first success wins.
  2. Then claim the game with `UpdateItem SET ai_owner, ai_until` on `rev = :r AND (no live claim) AND next_ai_at <= :now`.
- **Lease:** the search budget plus 20 s, which exceeds the 15 s function timeout. A lease can expire only if its holder is dead, and it is then recoverable.
- **Fencing:** the commit transaction includes:
  - `ai_owner = :me` on the state item;
  - an `Update` that removes the slot owner, with `owner = :me`.

  If the lease was lost, the whole commit fails, so late results are rejected.
- **Release:** failure paths release only their own claims, with conditional removes. TTL is never used for leases.
- **Pools:** `interactive` (versus) has 2 slots and `spectator` has 1, read from configuration. The interactive and spectator routes use their own pools. Human gameplay never searches.
- **Spectator pacing:** a commit sets `next_ai_at = completion + 5 s`, and an earlier request gets 429 with `Retry-After`.
- **Mode routing:** the route's mode is checked against the stored mode, so a client cannot run a versus game through the spectator pool or the reverse.
- **Abuse limits:**
  - 30 new games per viewer address per hour, using the CloudFront-supplied `CloudFront-Viewer-Address`, which only CloudFront-signed requests can carry;
  - API Gateway route throttles.
- **Not a guarantee:** these are best-effort bounds, not a guarantee of regional capacity isolation. Rejected invocations still occupy Lambda concurrency briefly.
- **Since milestone 10B:** each function also has reserved concurrency (gameplay 20, interactive 8, spectator 3, sweep 2). This isolates the workloads at the Lambda layer: one function cannot starve another's executions. A request beyond a function's reservation gets a bare 503 from API Gateway and never runs. API Gateway and DynamoDB are still shared.

## 6. Archive

- **Terminal commit:** the same transaction sets `archive = pending` and indexes the game under `archive`.
- **Write:** `try_archive` writes `games/v1/<id>.json` with `If-None-Match: *`. The JSON is the canonical record: sorted keys, deterministic bytes, record version 3, including the now-revealed seed.
- **Mark archived:** only after the write succeeds, `set_archived` runs, conditioned on `rev` and `archive = pending`.
- **Retries:** a retry that hits 412 compares bytes with the existing object; a mismatch is logged and left pending for investigation.
- **Recovery:** the sweep picks up games pending for more than 60 s.
- **Retention:**
  - The state and history of finished games stay in DynamoDB, so records keep downloading. Archived records are never expired.
  - The archive bucket and table are retained if their stacks are deleted.
  - Bucket versioning keeps any overwritten or deleted record recoverable.

## 7. Abandoned sessions (7 days of inactivity)

The sweep queries `gsi1` for `active` games whose last activity is older than 7 days. For each game it:
1. marks it `expiring`, conditioned on the revision being unchanged, the game active and no archive. A concurrent move makes this fail, and the game is kept;
2. deletes its history items in batches;
3. deletes the state item.

**Why it is safe:**
- **Commits during deletion:** commits require `attribute_not_exists(expiring)`, so a player returning mid-deletion cannot recreate a partial game, and loads return 410.
- **Crash recovery:** a crash leaves the game indexed as `expiring`, and the next run finishes it.
- **Scope:** finished games and pending archives are never selected. DynamoDB TTL is not used for sessions; correctness does not depend on TTL timing.

## 8. Operations

- **Deploy and update:** `cloud/deploy.sh`, which builds, deploys the backend with SAM, deploys the edge stack, uploads the site, and invalidates `index.html`.
- **Roll back:** redeploy the previous commit with the same script. Stored games carry their own ruleset id, so compatible releases read them. For a template rollback, CloudFormation also keeps the previous Lambda versions' configuration in stack history.
- **Stop engine spend at once:** `sam deploy … --parameter-overrides InteractiveSlots=1 SpectatorSlots=0`. The interactive minimum is 1; to stop it entirely, remove the AI routes' integrations, or set the functions' reserved concurrency to 0, which is allowed at any quota.
- **Reserved concurrency (milestone 10B):**
  - **Remove the reservations,** keeping the code and every other parameter:

    ```
    aws cloudformation update-stack --region ap-south-1 --stack-name frost-foundry --use-previous-template \
      --capabilities CAPABILITY_IAM CAPABILITY_AUTO_EXPAND --parameters ParameterKey=ReservedConcurrency,ParameterValue=Disabled \
      ParameterKey=Release,UsePreviousValue=true ParameterKey=InteractiveSlots,UsePreviousValue=true \
      ParameterKey=SpectatorSlots,UsePreviousValue=true ParameterKey=SpectatorPauseSeconds,UsePreviousValue=true \
      ParameterKey=CreatesPerHour,UsePreviousValue=true ParameterKey=LogRetentionDays,UsePreviousValue=true \
      ParameterKey=BudgetEmail,UsePreviousValue=true ParameterKey=BudgetUsd,UsePreviousValue=true \
      ParameterKey=GameplayReserved,UsePreviousValue=true ParameterKey=InteractiveAiReserved,UsePreviousValue=true \
      ParameterKey=SpectatorAiReserved,UsePreviousValue=true ParameterKey=SweepReserved,UsePreviousValue=true
    ```

    The same command with `ParameterValue=Enabled`, or with a new `SpectatorAiReserved=…`, re-enables or resizes them.
  - **Through the normal workflow:** `EXTRA_PARAMS="ReservedConcurrency=Disabled" cloud/deploy.sh backend`. This rebuilds the code from the checkout.
  - **Emergency, outside CloudFormation (drifts the stack):** `aws lambda delete-function-concurrency --function-name <name>`. Run the stack update above afterwards.
  - **Verify:** `aws lambda get-function-concurrency --function-name <name>` and `aws lambda get-account-settings --query AccountLimit`.
- **Spend monitoring:** set `BudgetEmail` to get alerts; also check the Billing console and the Free-plan credit balance (`aws freetier get-account-plan-state`).
- **Teardown keeping archives:**
  1. Empty the site bucket, then delete the edge stack.
  2. Delete the backend stack. The table and archive bucket are retained by policy; the table also has deletion protection.
  3. Optionally delete the `aws-sam-cli-managed-default` artifact stack.
- **Restore access after teardown:** redeploy both stacks. A fresh backend stack creates a new table, so to resume old sessions, point `TABLE` at the retained table. Archived records remain in the retained bucket.


## 9. Online duels (milestone 9A)

**Data.** The state item gains optional attributes:
- `host_seat`: the host's colour
- `guest_digest`: the guest's key digest
- `invite_digest` and `invite_exp`: the single-use invitation, valid for 24 h
- `seats_v`: the seat version

The host's key is the existing `token` digest. Items without these attributes are single-key games, as before.

**Join.** One `UpdateItem` sets `guest_digest` and increments `seats_v`, conditioned on: `invite_digest = :i AND invite_exp > :now AND attribute_not_exists(guest_digest) AND #s = :active AND attribute_not_exists(expiring)`. When the condition fails, the service rereads the item and reports why:
- `invite_used`: someone else already joined
- `invite_expired`
- `game_over`
- `unavailable`: the game is expiring
- success, if the stored guest digest equals this request's own key (a retry after a lost response)

**Commits.** Every commit adds `AND (attribute_not_exists(seats_v) OR seats_v = :sv)`, using the value loaded with the state. A commit prepared before a join is therefore stale instead of overwriting the guest's seat.

**Authorization.** The requester's seat is whichever digest matches: the host's, or the guest's (who gets the other colour). Actions pass that seat to the controller, which refuses `not_your_turn`; a resignation always resigns the requester's own side. Online games never use the engine routes.

**Status route.** It reads the state item (one strongly consistent `GetItem`, no history query) and returns `{revision, over, joined, seats_v}`. It doesn't write, so polling never extends a game past the 7-day expiry.

**Polling cost (estimate, list prices from `cloud_prices-m8b-20261220T101905Z.json`, not measured).** One poll costs about $3.0e-6:
- CloudFront request: 1.2e-6
- HTTP API request: 1.05e-6
- Lambda request: 0.2e-6
- about 20 ms at 1 GB arm64: 0.27e-6
- 2 strongly consistent read units: 0.29e-6

With both tabs visible, a game makes about 0.47 polls per second: 1/2.7 s from the waiting side plus 1/10.2 s from the side to move. Hidden tabs poll less.

| Concurrent online games | Polls/s | Estimated $/hour | Lambda concurrency (about 50 ms each) |
|---|---|---|---|
| 2 | 0.9 | 0.010 | < 0.1 |
| 10 | 4.7 | 0.05 | about 0.25 |
| 20 | 9.4 | 0.10 | about 0.5 |

All of this sits within the status route throttle (30 rps) and the account quota of 10 (now 1,000, with gameplay reserved at 20 since milestone 10B). The engine pools are unaffected.

**Abandonment.** Each seat's poll writes `seen_<colour>`, at most every 15 s, with a separate `UpdateItem` that doesn't touch `rev` or `updated`. The opponent counts as idle from the later of their last poll and the last commit. After 120 s idle on their turn, the waiting seat may send `claim_abandonment` on the actions route, and the commit records `abandoned` with result reason `abandonment`. The presence writes cost about $0.7e-6 per seat every 15 s, which is small next to the polling cost above.

**Rollback.** Redeploy `d4bfdea` with `cloud/deploy.sh backend` and `site`. Older code ignores the extra attributes, but online games created meanwhile would no longer open correctly.


## 10. Maps and technology tree (milestone 9B)

No infrastructure change.
- **Maps:** a game's map is its `board_map`, already stored in the session document (`start` and `state` tiles). Custom deposits are validated in `core.maps.parse_custom` before a game is created (ranks 3–6, known squares and resources, no duplicates, at most 32 entries). An invalid map returns 422 `malformed`, and nothing is stored.
- **Invitation preview:** `POST /join` with `preview: true` reads the state item, checks the invitation digest, and decodes only the stored start position. It returns the map and the free seat, writes nothing, and uses the existing join throttle and per-address limit.
- **Rulesets:** new games use `tech-tree-1`. The codec registry also holds `winter-economy-1` and `legacy-m6` with unchanged fingerprints, so games stored before the redeploy keep loading under their own rules, and records and archives say which rules applied.
