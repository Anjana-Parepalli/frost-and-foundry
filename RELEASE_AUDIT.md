# Release audit: Frost & Foundry (milestone 10A)

Audit date: 2026-12-20, 19:39–19:55 IST, about 4 hours before the submission deadline (midnight IST). Audited release: `main` at `f96fab4`, deployed at https://dq5zk8dlcb0yl.cloudfront.net (ap-south-1). Severity scale: **P0** submission blocker or serious security or legal issue; **P1** fix before public release; **P2** non-blocking improvement; **P3** post-hackathon technical debt.

## 1. Executive summary

**Verdict: ready for submission, with no P0 findings.**

- **Secrets:** none found in the repository, its full Git history, the deployed artifacts, logs or result files. No credential needs rotation.
- **Licensing:** one compliance gap (P1-1): the deployed JavaScript bundle omitted React's MIT licence notice. It is fixed in the repository; the fix reaches the live site once the site is redeployed.
- **AI disclosure:** now in the README (P1-2). It must also go into the submission writeup.
- **Licence:** by owner decision, the project has no open-source licence; it is all rights reserved (P2-1, closed). The hackathon rules don't require one.
- **Repository visibility:** the repository was made public at the owner's explicit request shortly before this audit. Because the audit found no secrets, nothing sensitive was exposed.

## 2. Method and scope

- **Git history:** every blob reachable from all refs was extracted (19 commits, 392 file versions, one branch `main`, local tag `release-9a-stable`).
  - **Tools:** `detect-secrets` 1.5.0 (gitleaks and trufflehog weren't available) plus targeted searches.
  - **Searched for:** AWS access key patterns (`AKIA`/`ASIA`), secret-key and session-token names, GitHub tokens, private keys, email addresses, account-ID-bearing ARNs, the actual AWS account ID, and the actual CloudFront origin secret (compared in memory, never printed). Also game session keys, invitation tokens, `#join=` links and JSON credential fields in benchmark results.
- **Local files:** tracked, untracked and ignored files were reviewed (`git status --ignored`).
- **Licensing:**
  - Provenance was checked against the source: pieces, CSS, favicon, fonts and sound.
  - npm licences came from `package-lock.json` and the installed package metadata.
  - Python licences came from installed distribution metadata.
- **Vulnerabilities:** `npm audit` for the frontend, and `pip-audit` 2.10.1 on the pinned local environment (`pip freeze`).
- **Application security:**
  - Read `cloud/service.py`, `cloud/handlers.py`, `cloud/template.yaml` and `cloud/edge.yaml`, and the existing cloud test suites.
  - Sampled 20 minutes of CloudWatch logs (Gameplay function and API access logs), printing only field names.
  - Ran a scripted game against the public API.
- **Documentation:**
  - The README, cloud documents and relative links were checked.
  - The official rules were re-read on wemakedevs.org (Winter Hacks page, its rules page, and the shared tour rulebook).

## 3. Security findings

No P0 or P1 security findings.

| Check | Result |
|---|---|
| AWS credentials, session tokens, GitHub tokens, private keys | None in any historical file version |
| AWS account ID, account-bearing ARNs | None |
| CloudFront origin secret | Not in repository or history (exact-value search) |
| Session keys and invitation tokens in results, docs or logs | None. Benchmark results hold only game IDs, which grant no access without the session key. |
| `detect-secrets` hits | 88 "hex high entropy" hits, all Git commit hashes in result metadata (86), a test game ID and a revision field. False positives. |
| `.env` or local auth files | None tracked. `.gitignore` now also excludes `.env`, `.env.*`, `*.pem` and `.aws/`. |
| Large binaries | None tracked. The largest file is a 0.9 MB benchmark JSON. No image, audio or font files apart from `favicon.svg`. |
| Commit dates | All between 2026-12-19 15:39 and 2026-12-20 18:44 IST, inside the event (opened 17 Dec 08:00 IST) |

**Application review.** Each item is verified by code reading, the named tests or a live check:

- **Session keys:**
  - Created with `secrets.token_urlsafe(32)`, stored only as SHA-256 digests and compared with `hmac.compare_digest`.
  - Responses never include keys (`test_credentials_are_required_and_never_leave_the_server`).
  - Live: no key or a wrong key gave 401 on the game, record, record.txt and positions routes.
- **Online seats:** only the side to move may act; the acting colour comes from whichever key matched, never from the request body (`test_seats_alternate_and_only_the_side_to_move_may_act`).
- **Invitations:**
  - Single use, valid for 24 hours, redeemed with one conditional write.
  - Concurrent redemptions have exactly one winner (`test_invitation_is_single_use_expires_and_rejects_wrong_games`, `test_concurrent_redemptions_have_exactly_one_winner`).
  - The invitation travels in the URL fragment, which isn't sent to servers.
  - The 9B map preview checks the invitation digest, writes nothing and returns only the map and the free seat.
- **Weather seed:**
  - Hidden until the game ends, in snapshots and records.
  - Live: `seed` was null during play and revealed after resigning.
  - The random-number state is stored server-side only.
- **Stale, duplicate and concurrent actions:**
  - Revision checks and request-ID idempotence (`test_duplicate_request_after_a_lost_response_is_answered_once`, `test_concurrent_commit_on_the_same_revision_loses`).
  - Live: a stale revision returned 409.
- **Input validation:**
  - Actions must be legal in the authoritative state.
  - Custom maps are validated by the server (`core/maps.parse_custom`). Live: four malformed maps returned 422, checked at the 9B deploy.
  - Lab evidence is an allowlist. Live: a path-traversal attempt returned 404.
- **Throttling and admission:**
  - API stage limit of 20 requests per second (burst 40), with tighter per-route limits (for example 2 per second, burst 10, on a costly route).
  - A per-address creation limit, and bounded engine admission pools with leases (DESIGN §4).
- **Storage:** both S3 buckets block all public access and are encrypted. The site bucket is reachable only through CloudFront Origin Access Control, and the archive refuses non-TLS access.
- **IAM:** each function gets only the DynamoDB actions it needs on the one table, plus `s3:PutObject` and `s3:GetObject` on `games/*` in the archive. There are no wildcard actions on other resources.
- **Logs:** they contain the route, status, latency, request ID, release and occasionally a game ID and size. No keys, invitations or request bodies. The two lines my credential-pattern search flagged were AWS runtime version hashes.
- **CORS:** none configured, and none needed: the site and API share one origin through CloudFront.

**Lower-priority security findings:**

- **P2-2: no Content-Security-Policy header.** CloudFront uses the managed SecurityHeaders policy (HSTS, nosniff, frame options, referrer policy) without a CSP. Session keys live in `localStorage`, so a cross-site scripting bug could read them. No raw-HTML sinks exist (`dangerouslySetInnerHTML`, `innerHTML` and `eval` are all absent), and React escapes all text. Theoretical; leave for after the hackathon.
- **P2-3: origin-verification secret design.**
  - The value is the UUID segment of the backend stack ID, passed to CloudFront as a `NoEcho` parameter. The repository and docs disclose how it is derived, but not the value, which is visible only to principals who can read the AWS account.
  - The API Gateway endpoint ID isn't published, and direct calls without the header are rejected (`test_handlers_require_the_cloudfront_origin_header_and_compress`).
  - Rotating it requires replacing the stack, so changing it to a generated secret is post-hackathon work. No rotation is needed now.
- **P3-1:** four historical benchmark files contain absolute local paths that include the owner's macOS username (`/Users/<user>/Desktop/...`). Low sensitivity, and the same name is already public through the GitHub account. Rewriting history isn't justified.
- **P3-2:** creating a game isn't idempotent: a lost response leaves an orphan game that expires after 7 days (known, DESIGN).

## 4. Licensing and attribution findings

Full provenance: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

- **Original assets (verified in source):**
  - Chess pieces are hand-written SVG paths in `frontend/src/pieces.tsx`.
  - Textures are SVG `feTurbulence` data URIs in CSS, and the favicon is a 3-shape SVG.
  - Sound is synthesized with Web Audio oscillators and a `Math.random()` noise buffer; there are no audio files.
  - Fonts are system font stacks only, with nothing bundled or downloaded.
  - The Hearts of Iron IV influence is limited to the idea of a prerequisite graph. No text, names, art, audio or branding from it appear anywhere in the repository.
- **P1-1 (fixed in the repository; needs a site redeploy):** the production bundle includes React, React DOM and Scheduler (MIT, © Meta Platforms) but the minified output dropped their licence notices, which MIT requires in copies.
  - Fix: `frontend/public/THIRD_PARTY_NOTICES.txt` contains their exact LICENSE texts and is copied into the site root at build time.
  - Owner action: redeploy the site.
- **Other dependencies:** the Python packages and npm build tools aren't redistributed (licences summarized in the notices). The 12 MPL-2.0 packages are lightningcss build binaries, which don't reach the output. No copyleft code ships.
- **P2-1: no project licence.** The hackathon rules don't require one (only credit and a usable licence for third-party material). Options for the owner:
  - **MIT:** anyone may reuse with attribution. Simplest; common for hackathon entries.
  - **Apache-2.0:** like MIT, plus an explicit patent grant and notice requirements.
  - **No licence:** others may view and fork on GitHub but not legally reuse the code. That's the current state, and the README now says so.
  - **Owner decision (2026-12-20): no licence, all rights reserved.** The README says so.
- **AI-generated material:** a large share of the code and documentation was produced with AI assistance. No claim is made here about its copyright status. The disclosure (P1-2) is what the rules require.

## 5. Dependency findings

- **`npm audit`:** 0 vulnerabilities across 92 packages.
- **`pip-audit`:** no known vulnerabilities in the 29 pinned packages of the local environment (FastAPI 0.168.3, Uvicorn 0.58.0, Starlette 1.11.1, Pydantic 2.14.4, boto3 1.40.76 and others). The deployed Lambda functions use only the standard library and the runtime's boto3.
- **P3-3:** `requirements.txt` uses minimum versions (`>=`) rather than pins, so a future install may differ from the tested environment. The frontend is pinned by `package-lock.json`. Nothing was upgraded.

## 6. Documentation corrections made

- **README:**
  - New "AI tools used" section: ChatGPT and Claude Code (Claude Opus 5.5), with the owner's role. The tool list was confirmed by the owner.
  - New "Licence and credits" section.
  - `THIRD_PARTY_NOTICES.md` and this audit added to the repository guide.
  - The fixed-map line now describes The Foundry as the default and marks procedural generation as a design note, not implemented.
  - "Remaining priorities" is marked as a historical list with today's status.
  - Earlier in the 9B release: the repository guide, the current milestone status, four game modes, maps, the technology tree, FFN-3 and the live URL. The live URL returns 200 and all relative links resolve.
- **`THIRD_PARTY_NOTICES.md` and `frontend/public/THIRD_PARTY_NOTICES.txt`:** new.
- **`.gitignore`:** now excludes credential and environment files.
- **`DEVELOPMENT.md`:** audit outcome recorded.
- **`EXPERIMENTS.md` (unchanged):** each experiment is labelled with its milestone and ruleset. Historical results (E0–E14) are preserved as recorded, including negative and corrected findings (the E7 sample-size correction, E11 and E15 adopting nothing). E15 is the only experiment under the current ruleset.
- **Cloud documents:** the deployed architecture (CloudFront, two private S3 buckets, HTTP API, four Lambda functions, DynamoDB) matches the stack resources. 9B added no infrastructure.
- **Claims:** no unsupported production-readiness, strength or scalability claims were found. The cloud documents explicitly call their bounds "best-effort, not a guarantee". The README still mixes the original specification (normative "must" and "should" wording) with current status; the status sections now say what is implemented (P2-4, accepted).

## 7. Final verification results

| Area | How verified | Result |
|---|---|---|
| Automated tests | `pytest`, full suite, after the audit edits | 367 passed, 1 library warning |
| Frontend | `tsc -b`, `oxlint`, `vite build` | 0 lint problems; build passes; notices file in `dist/` |
| Deployed code matches `main` | Live frontend bundle equal to a fresh build of `f96fab4`; Lambda package contents and lab data identical to `main` (checked 18:50 IST); no runtime code changed since | Match |
| Live: create, map, ruleset, hidden seed | Scripted public-API game on The Goldfields | Correct |
| Live: factory construction, manufacturing, deployment | Same game: factory a3 (deploying to b3), pawn ordered, `[P@b3]` deployed | Correct |
| Live: technology purchase | Same game: research accepted, `T:` token in record | Correct |
| Live: game record downloads | Text record (with `[Map "The Goldfields"]`) and JSON record (`frost-and-foundry/game-record`) | 200 |
| Live: access control, stale actions | No or wrong key gave 401; stale revision gave 409 | Correct |
| Live: Engine lab and evidence | `/api/lab` (49 evidence files), one evidence file 200, traversal 404 | Correct |
| Live: versus Boreas, local multiplayer with custom map, refresh recovery, spectator mode, online two-browser game with map preview and technology purchase | Playwright on the public URL at the 9B deploy (18:20–18:28 IST), same release as audited | Passed; not re-run in this audit |
| Weather and resource mechanics | Automated tests (winter, economy, winter-economy suites); live records show coal burn and weather events | Passed |
| Stored games | All 48 live sessions decoded with the 9B code (read-only scan) | Passed |
| Git state | `main` = `origin/main` at `f96fab4` before the audit edits; only branch `main`; rollback tag `release-9a-stable` (local only) preserved | Clean |

No load tests were run. The audit's live traffic was one scripted game and a few reads, so the AWS cost was negligible.

## 8. Remaining limitations

These are all already disclosed in `DEVELOPMENT.md` and `EXPERIMENTS.md`.

- **Boreas:** it researches rarely (E15), and its strength claims are relative to the built-in baselines only.
- **Economy:** no scarcity configuration met its pre-registered targets.
- **Online play:** it polls every few seconds, and an opponent who leaves can only be claimed against after 2 minutes.
- **Mobile layout:** the new 9B panels weren't verified on phones.
- **Address:** the public address is a CloudFront-generated name. A custom domain wasn't possible on the free-plan account.
- **Local server:** it runs without auto-reload, so restart it after pulling.

## 9. Actions requiring owner approval

1. **Commit and push the audit changes** (approved 2026-12-20) (P1-1 fix, README disclosure, notices, `.gitignore`, this report, `DEVELOPMENT.md`). Do this before midnight IST: commits after the deadline could look like post-deadline work.
2. **Redeploy the site** (approved 2026-12-20) (`cloud/deploy.sh site`) so `/THIRD_PARTY_NOTICES.txt` is served alongside the bundle (P1-1). It changes static files only, with no backend or infrastructure change.
3. **Copy the AI-tool disclosure into the submission writeup**, which the rules require (P1-2).
4. ~~Choose a project licence~~: decided, none (all rights reserved).
5. **Optional:** push a release tag for the submitted commit, such as `submission-2026-12-20`. `release-9a-stable` is currently local only.

## 10. Public-release checklist

- [x] No secrets in tree, history, logs, results or deployed artifacts; no rotation needed
- [x] `.gitignore` covers environments, credentials, build output and local tooling
- [x] Clear description, live link and repository guide in the README; all four modes documented
- [x] Maps and technology tree documented as deployed
- [x] Architecture and system design documents match the deployed stacks
- [x] Experimental evidence accessible (`benchmarks/results/`, `benchmarks/README.md`, Engine lab); negative findings preserved
- [x] Third-party provenance and notices (`THIRD_PARTY_NOTICES.md`)
- [x] AI-tool disclosure in the README (confirmed by the owner)
- [x] No large binaries or private files tracked
- [x] Commit history within the event dates
- [x] Tests, lint and build pass
- [x] Repository public (owner-approved before this audit)
- [x] Audit changes committed, pushed and merged (PR #6, `4011b06`)
- [x] Site redeployed; `/THIRD_PARTY_NOTICES.txt` is served and identical to the build
- [ ] AI-tool list in the writeup (owner)
- [x] Project licence: owner decided none (all rights reserved), stated in the README
