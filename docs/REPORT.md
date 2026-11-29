# Stock watchlist and price alerts: split, shipped and operated

Assignment 2 report | Issam Arida (iaiarida.ieu2024) | 29 November 2026

| | |
|---|---|
| Live URL | **https://iaiaridaieu2024ui.z1.web.core.windows.net** |
| Repository | https://github.com/issamarida/devops-a2-issamarida |
| Graded commit | the one tagged `submission` on `main` |

## 1. The split

The Assignment 1 monolith already had a seam. Alerts reached the watchlist only through two interfaces in `app/ports.py`, `WatchlistReader` and `PriceSource`, and an architecture test stopped either domain from importing the other (ADR-2). The split cut along that line, so ADR-2 held and the seam did not move (ADR-6).

![Before](diagrams/before-monolith.png)

Figure 1. Before: Assignment 1, one process and one SQLite file. The alerts domain called the watchlist in process, through the ports.

![After](diagrams/after-services.png)

Figure 2. After: two services, each in its own container with its own database and login. The thick arrow is the only call across the seam.

**What crosses the seam.** One request, `GET /internal/snapshot?tickers=...`, returns the watched tickers and their prices together. `RemoteWatchlist` in the alerts service wraps that answer and still implements the two interfaces, so `AlertService` did not change. Listing rules, creating one and every background check each make one request, never one per rule. Alerts finds the watchlist through `WATCHLIST_URL`, and every call has a 3 second timeout.

**Identity.** Accounts stayed with the watchlist. Sign in returns a JWT signed with `TOKEN_SECRET`. Alerts checks the signature itself and never calls the watchlist to learn who you are. `/internal/snapshot` accepts only a one-minute token with the `snapshot` scope, which alerts signs, so a user token cannot read it.

**Integrity lost at the seam.** `alert_rules.ticker` is plain text with no foreign key to the other database. The code compensates (ADR-7): a rule is saved only after the watchlist confirms the ticker, every check asks again, and a rule whose ticker was removed turns `dormant` instead of being deleted.

## 2. Deployment

![Deployment](diagrams/deployment.png)

Figure 3. From a merge to Azure. Every box in the resource group is a real resource with its real name. There are nine resources in all, counting the SQL server's `master` database.

The one-time setup in `infra/setup.sh` made the resource group, the storage account, the SQL server with its two databases, the contained users and the identity. After that only the pipeline changes Azure. `cd.yml` runs `ci.yml` again on the merged commit and pushes both images to GHCR tagged with the commit SHA. It then signs in as `iaiarida-ieu2024-github` through OpenID Connect, so no Azure password is stored anywhere, and deploys `infra/main.bicep` with the new tags. It writes `config.js` with both service URLs, uploads `ui/` to `$web`, and fails unless both `/health` answers report this exact commit within eight minutes. Secrets come from GitHub Actions secrets and reach the apps as Container Apps secrets.

Everything is billed per use. Both apps run 0 to 1 replicas on the Consumption plan. Both databases are serverless on the free offer and pause after 60 minutes. The storage account bills per GB and request, and GHCR is free (ADR-8).

## 3. Data and migrations

![Watchlist schema](diagrams/schema-watchlist.png)

Figure 4a. The watchlist database, from `services/watchlist/migrations/001_init.sql`.

![Alerts schema](diagrams/schema-alerts.png)

Figure 4b. The alerts database, from `001_init.sql` and `002_add_fired_at.sql`. `alert_events.rule_id` is the only foreign key, and it stays inside one database.

Each service applies its numbered SQL files at startup, in order, each once. A file and its row in `schema_migrations` commit in one transaction. A stored checksum stops the start if an applied file was edited, and `sp_getapplock` keeps two copies from running the same file. A bad migration is never edited: it is fixed by a new file, and damaged rows come back from a point-in-time restore (ADR-7).

**Migration 002 on Azure.** `002_add_fired_at.sql` adds `alert_rules.fired_at` to a table that already held rules. It fills the column for every fired rule from that rule's row in `alert_events`, and leaves waiting rules NULL.

To have data worth keeping, I fired a rule through the live app first, while Azure still ran commit `c695455` with only 001. The account `smoketest` then held one asset, rule 1 (waiting since 26 November), rule 17 (fired at 20:40:32) and its event 6. The merge of pull request 13 started [CD run 46188031032](https://github.com/issamarida/devops-a2-issamarida/actions/runs/46188031032), which deployed image `alerts:cb9ef12…`. The new revision logged:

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

![Migration before](evidence/migration-before-alerts-page.png) ![Migration after](evidence/migration-after-alerts-page.png)

Figure 4c. The live alerts page before (left) and after (right) the deploy. The same two rules and the same event remain, and the fired rule now shows when it fired, a value 002 filled in from the existing history.

I repeated it locally with the same two images from GHCR on a fresh database: the old image fired a rule through its real code, against a stand-in for `/internal/snapshot` with a fixed price because this network blocks Finnhub, then the new image logged `Applied migration 002_add_fired_at.sql`, the fired rule got its event's time, the waiting one kept NULL, and a restart logged `No new migration to apply`. `test_migrations.py` checks the same in CI on every push.

## 4. Cold starts and partial failure

**Cold start.** On 28 November both databases had been paused for two days, and neither app had a replica. The first `GET /health` on the watchlist got Container Apps' own 503 `App port is not ready` after 31 seconds. The log shows `The database did not answer (try 1 ...)`, then try 2, then `The database answered after 3 tries`. Health answered 200 after 55 seconds. The alerts page, opened while the alerts app was still asleep, showed its starting-up notice (Figure 5).

![Starting up](evidence/coldstart-alerts-starting-up.png)

Figure 5. The live alerts page during the cold start: a notice, then the rules load by themselves.

The same run exposed a gap. Seven seconds after the alerts database first answered, a request met error 40613, "not currently available", and `GET /alerts` answered 500. For 20 seconds the page showed an error instead of the notice. Now a connection that cannot be opened answers 503 with `"retry": true`, and the page keeps retrying with its notice (commit 402f479).

**Partial failure.** With `docker compose stop watchlist`, the alerts service keeps serving its own data. Rules and history load, open rules show `unknown` with a notice, and creating a rule or running a check is refused with a clear 503 message (Figure 6). No rule fires on a price nobody could confirm. With alerts stopped, the dashboard works and only the alert counts go blank with a notice.

![Watchlist down](evidence/watchlist-down-alerts-page.png)

Figure 6. Local system with the watchlist stopped: the alerts page degrades instead of failing.

## 5. Pipeline evidence

CI runs on every push and pull request. It lints both services and tests them with coverage against a real SQL Server container, failing below 70% (both are at 100% of the measured modules). It validates `system.yaml`, both OpenAPI documents and the Bicep file, tests the UI script, and builds both images with `docker compose up --build` before checking health, logins, CORS and non-root users (ADR-9). The cross-seam test replaces the watchlist with a real HTTP stub on localhost.

- **Successful CD run on `main`:** [run 46188031032](https://github.com/issamarida/devops-a2-issamarida/actions/runs/46188031032) on 28 November, which deployed migration 002. The first deploy was [run 45881877630](https://github.com/issamarida/devops-a2-issamarida/actions/runs/45881877630) on 26 November.
- **Failed run, fixed:** [run 45401657234](https://github.com/issamarida/devops-a2-issamarida/actions/runs/45401657234) on 24 November failed in the new UI test job. The command `node --test ui-tests` passed a folder, and Node 24 on the runner loaded it as a single file ("test at ui-tests:1:1 … test failed"). Commit `e46c01c` passes the pattern `"ui-tests/*.test.mjs"` instead, and the job has passed since.
- **A second one, on 28 November:** [run 46187833803](https://github.com/issamarida/devops-a2-issamarida/actions/runs/46187833803) refused both OpenAPI documents. An unquoted description inside a YAML flow mapping held a comma, which YAML read as the start of a new key. The local tests had passed because they only read the field's type. Commit `e58fc7b` quotes it. The pull request only merged once CI was green, so nothing reached Azure.

## 6. README and AI disclosure

The README covers running the whole system with `docker compose up --build`, running a single service without Docker, running the tests and coverage, how a deploy works, how to repeat the initial Azure setup step by step, and the live URL. It also shows the cold-start timeline and the log commands.

The README opens with a table that answers the Assignment 1 feedback. An asset's name and note can now be edited (`PATCH /watchlist/<ticker>`), which the feedback found missing, and five steps show a rule firing on the live URL, where a Finnhub key is configured, so firing no longer depends on the reader having a key.

I acknowledge the use of Claude Code (Claude Fable 5.2 and Claude Opus 5.5) to plan and generate most of the code, tests, Dockerfiles, compose file, workflows, Bicep, setup script, documentation, diagrams and this report, and to check the work against the brief. The prompts included splitting the monolith along the ADR-2 seam, moving both services to SQL Server with versioned migrations, writing the Dockerfiles and the pipeline, making the UI static, doing the initial Azure setup and adding migration 002. I reviewed the output before it was committed. Each session is logged in `AI_USAGE.md` with the commits it produced. The explanations in its last column were also drafted by Claude Code and are labelled that way.
