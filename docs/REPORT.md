# Stock watchlist and price alerts: split, shipped and operated

Assignment 2 report | Issam Arida (iaiarida.ieu2024) | 30 November 2026

| | |
|---|---|
| Live URL | **https://iaiaridaieu2024ui.z1.web.core.windows.net** |
| Repository | https://github.com/issamarida/devops-a2-issamarida |
| Graded commit | the one tagged `submission` on `main`. CD deploys every merge to `main`, and `GET /health` on each service reports the commit it runs as `version` |

## Requirements and evidence

| Brief | What was built | Evidence |
|---|---|---|
| §1a, §2 | Two Flask services, one container and one SQL Server database each, a static UI | Figures 1 and 2. CI runs `docker compose up --build` on every push |
| §3 | One server-side call across the seam, 3 s timeout, designed failure | Section 1, section 5, Figure 8 and the 503 answers |
| §3 | `/health` with status, db and version. One log line per request | Section 4 log lines. CI checks both `/health` answers |
| §4 | Numbered SQL migrations, run once at startup. 002 changes a table with data | Section 4: CD run, startup log, data before and after, Figure 6 |
| §5 | CI gates. CD only after CI passes on the same commit | Section 6: one successful CD run, two failed runs and their fixes |
| §7 | Container Apps 0 to 1 replicas, serverless SQL free offer, static website, GHCR | Figure 3, section 3 |
| §8a | `system.yaml` and two `openapi.yaml` | Validated in CI. The tests compare every API answer with `openapi.yaml` |

## 1. The split

The Assignment 1 monolith already had a seam (Figure 1). Alerts reached the watchlist only through two interfaces in `app/ports.py`, `WatchlistReader` and `PriceSource`, and an architecture test stopped either domain importing the other (ADR-2). The split cut along that line, so ADR-2 held and the seam did not move (ADR-6).

![Before](diagrams/before-monolith.png)

Figure 1. Before: Assignment 1, one process and one SQLite file. Alerts called the watchlist in process, through the ports.

![After](diagrams/after-services.png)

Figure 2. After, as deployed: two Container Apps, each with its own Azure SQL database and contained user. The thick arrow is the only call across the seam.

**What crosses the seam.** One request, `GET /internal/snapshot?tickers=...`, returns the watched tickers and their prices together. In the alerts service, `RemoteWatchlist` wraps that answer and still implements the two interfaces, so `AlertService` did not change. Listing rules, creating one and each background check make one request, never one per rule. Alerts finds the watchlist through `WATCHLIST_URL`, and every call has a 3 second timeout.

**Identity.** Accounts stayed with the watchlist. Sign in returns a JWT signed with `TOKEN_SECRET`. Alerts checks the signature itself and never calls the watchlist to learn who the user is. `/internal/snapshot` accepts only a one-minute token with the `snapshot` scope, which alerts signs, so a user token cannot read it.

**Integrity lost at the seam.** `alert_rules.ticker` is plain text with no foreign key to the other database. The code compensates (ADR-7): a rule is saved only after the watchlist confirms the ticker, every check asks again, and a rule whose ticker was removed turns `dormant` instead of being deleted.

## 2. Decisions and their cost

| Decision | Why | What it costs | ADR |
|---|---|---|---|
| One snapshot call per check, not one per rule | Calls stay constant as rules grow | The answer lists every account's tickers, sent only to alerts | 6 |
| Refuse to create or fire a rule when the watchlist is down | A stale price could fire a rule wrongly | No new rules during an outage | 6 |
| Alerts checks the JWT itself | No call across the seam to identify a user | Both services hold `TOKEN_SECRET`. A token lives until it expires (1 h) | README |
| Own migration runner at startup, forward-only | CI never touches Azure SQL. A lock and a checksum guard each file | The service user may change its schema. Recovery is a restore | 7 |
| Scale everything to zero | Nothing is billed while idle | A cold start takes up to a minute. The UI says so and retries | 8 |
| Stub watchlist for the cross-seam test | Fast and repeatable. It can be stopped, slowed or broken | CI never fires a rule through the real pair | 9 |
| No gateway | The allowance has two Container Apps. A gateway adds a third cold start | CORS lives in each service and the UI knows two addresses | 10 |

## 3. Deployment

![Deployment](diagrams/deployment.png)

Figure 3. From a merge to Azure. Every box in the resource group is a real resource with its real name.

`infra/setup.sh` ran once and made the resource group, the storage account, the SQL server with its two databases, the contained users and the identity. Since then only the pipeline changes Azure. `cd.yml` runs `ci.yml` again on the merged commit and pushes both images to GHCR, tagged with the commit SHA. It signs in as `iaiarida-ieu2024-github` through OpenID Connect, so no Azure password is stored, and deploys `infra/main.bicep` with the new tags. It writes `config.js` with both service URLs, uploads `ui/` to `$web`, and fails unless both `/health` answers report this exact commit within eight minutes. Secrets come from GitHub Actions secrets and reach the apps as Container Apps secrets.

**Cost.** Nothing runs while idle. Both apps scale between 0 and 1 replicas on the Consumption plan, whose monthly free grant is 180,000 vCPU seconds and 2 million requests. Both databases are serverless on the free offer: 100,000 vCore seconds and 32 GB each per month, with a pause after 60 minutes. The storage account bills per GB and per request, and GHCR is free (ADR-8).

## 4. Data and migrations

![Watchlist schema](diagrams/schema-watchlist.png) ![Alerts schema](diagrams/schema-alerts.png)

Figures 4 and 5. The watchlist database from `001_init.sql` (left) and the alerts database from `001_init.sql` and `002_add_fired_at.sql` (right). `alert_events.rule_id` is the only foreign key, and it stays inside one database. The migration runner creates `schema_migrations`.

Each service applies its numbered SQL files at startup, in order, each once. A file and its row in `schema_migrations` commit in one transaction. A stored checksum stops the start if an applied file was edited, and `sp_getapplock` stops two copies running the same file. A wrong migration is fixed by a new file. Damaged rows come back from a point-in-time restore, and the README gives the steps (ADR-7).

**Migration 002 on Azure.** `002_add_fired_at.sql` adds `alert_rules.fired_at` to a table that already held rules. It fills the column for every fired rule from that rule's row in `alert_events`, and leaves waiting rules NULL.

To have data worth keeping, I fired a rule through the live app first, while Azure still ran commit `c695455` with only 001. The account `smoketest` held one asset, rule 1 (waiting since 26 November), rule 17 (fired at 20:40:32) and its event 6. Merging pull request 13 started [CD run 46188031032](https://github.com/issamarida/devops-a2-issamarida/actions/runs/46188031032), which deployed `alerts:cb9ef12…`. The new revision logged:

```
2026-11-28T20:48:16 INFO:root:Alerts service cb9ef12e35ad… starting on 0.0.0.0:8002
2026-11-28T20:48:16 INFO:app.migrations:Applied migration 002_add_fired_at.sql
```

Read back through the live API before (20:41, version `c695455`) and after (20:49, version `cb9ef12`):

| Row | Before 002 | After 002 |
|---|---|---|
| watchlist item 1 | AAPL, "Smoke test of the first Azure deploy", added 2026-11-26 19:16:55 | unchanged |
| rule 1 | AAPL above 100000, active, created 2026-11-26 19:16:56, no `fired_at` column | unchanged, `fired_at` null |
| rule 17 | AAPL above 1, fired, created 2026-11-28 20:40:32, no `fired_at` column | unchanged, `fired_at` 2026-11-28 20:40:32 (backfilled) |
| event 6 | rule 17, observed 358.54, at 2026-11-28 20:40:32 | unchanged, count still 1 |

![Migration after](evidence/migration-after-alerts-page.png)

Figure 6. The live alerts page after the deploy. Both rules and the event are still there, and the fired rule shows the time 002 filled in from the existing history.

I repeated it locally on a fresh database with the old image `c695455` and the later image `ad4f32c` from GHCR. The old image fired a rule through its own code against a stand-in for `/internal/snapshot`. Then the new image logged `Applied migration 002_add_fired_at.sql`, the fired rule got its event's time, the waiting rule kept NULL, and a restart logged `No new migration to apply`. `test_migrations.py` checks the same in CI on every push.

## 5. Cold starts and partial failure

**Cold start.** On 28 November both databases had been paused for two days and neither app had a replica. The first `GET /health` on the watchlist got Container Apps' own 503 `App port is not ready` after 31 seconds. The log shows `The database did not answer (try 1 ...)`, then try 2, then `The database answered after 3 tries`. Health answered 200 after 55 seconds. The alerts page, opened while the alerts app was still asleep, showed its starting-up notice (Figure 7).

![Starting up](evidence/coldstart-alerts-starting-up.png)

Figure 7. The live alerts page during the cold start: a notice, then the rules load by themselves.

The same run exposed a gap. Seven seconds after the alerts database first answered, a request met error 40613, "not currently available", and `GET /alerts` answered 500 for 20 seconds. Since commit 402f479, a connection that cannot be opened answers 503 with `"retry": true`, and the page keeps retrying with its notice.

**Partial failure.** With `docker compose stop watchlist`, the alerts service keeps serving its own data, and each call that needs the watchlist answers within 4 seconds:

```
POST /alerts           503  "...can't be reached right now, so the rule was not saved."
POST /alerts/evaluate  503  "...so the check did not finish. Rules that were not checked stay active."
GET  /alerts           200  watchlist_available: false, statuses: fired, unknown, unknown
GET  /health           200  {"db": "ok", "status": "ok"}
```

![Watchlist down](evidence/watchlist-down-alerts-page.png)

Figure 8. The rules on the local system with the watchlist stopped: a notice, open rules shown as `unknown`, and no price.

No rule fires on a price nobody could confirm. With alerts stopped instead, the dashboard keeps working and only its two alert numbers go blank, with a notice.

## 6. Pipeline evidence

CI runs on every push and pull request. It lints both services and tests them with coverage against a real SQL Server container, and fails below 70% (both are at 100% of the measured modules). It validates `system.yaml`, both OpenAPI documents and the Bicep file, tests the UI script, and builds both images with `docker compose up --build` before checking health, logins, CORS and non-root users (ADR-9).

- **Successful CD run on `main`:** [run 46188031032](https://github.com/issamarida/devops-a2-issamarida/actions/runs/46188031032) on 28 November deployed migration 002. The first deploy was [run 45881877630](https://github.com/issamarida/devops-a2-issamarida/actions/runs/45881877630) on 26 November.
- **Failed run, fixed:** CI [run 45401657234](https://github.com/issamarida/devops-a2-issamarida/actions/runs/45401657234) on a branch, 24 November, failed in the new UI test job. `node --test ui-tests` passed a folder, and Node 24 on the runner loaded it as a single file. Commit `e46c01c` passes the pattern `"ui-tests/*.test.mjs"` instead, and its [run 45402202427](https://github.com/issamarida/devops-a2-issamarida/actions/runs/45402202427) passed.
- **A second, on 28 November:** CI [run 46187833803](https://github.com/issamarida/devops-a2-issamarida/actions/runs/46187833803) refused both OpenAPI documents. An unquoted description inside a YAML flow mapping held a comma, which YAML read as a new key. The tests had passed because they only read the field's type. Commit `e58fc7b` quotes it. The pull request merged only once CI was green, so nothing reached Azure.

## 7. Known limits

- A price missing from the cache is fetched from Finnhub with a 5 second timeout. A slow Finnhub can make one snapshot take longer than alerts' 3 seconds, and that check is skipped. Nothing fires wrongly, and the next check 15 seconds later finds the price cached.
- There is no Log Analytics workspace, so a replica's logs are kept only while it runs (ADR-8).
- CI never fires a rule through the two real services together. The stub test and the compose checks cover each half.

## 8. AI disclosure

The README covers running locally with compose, running one service, tests and coverage, deployment, the initial Azure setup step by step and the live URL. Its first table answers the Assignment 1 feedback.

I acknowledge the use of Claude Code (Claude Fable 5.2 and Claude Opus 5.5) to plan and generate most of the code, tests, Dockerfiles, compose file, workflows, Bicep, setup script, documentation, diagrams and this report, and to check the work against the brief. The prompts included splitting the monolith along the ADR-2 seam, moving both services to SQL Server with versioned migrations, writing the Dockerfiles and the pipeline, making the UI static, doing the initial Azure setup and adding migration 002. I reviewed the output before it was committed. Each session is logged in `AI_USAGE.md` with the commits it produced. The explanations in its last column were drafted by Claude Code and are labelled that way.
