# Architecture Decision Records

## 1. Backend language and framework

Date: 2026-09-28

Status: Superseded by [7] for storage, where sqlite3 became SQL Server through pymssql. Python, Flask, plain SQL and waitress still hold. The Jinja pages became the static UI and the session cookie became a signed token, both described in the README.

Context: I have one week to build this and then explain it at a closed-book check with no notes. It has to run as one process with no outside database, yet still show live prices and check alerts in the background.

Decision: Python 3 with Flask, the built-in sqlite3 module with plain SQL, Jinja templates and waitress as the server. Background work runs as daemon threads that only app.py starts: one alert poller and one server-side WebSocket to Finnhub, which the pages read through a session-protected JSON endpoint polled every second.

Alternatives considered: FastAPI was rejected because nothing here needs async, Django because it is far too big for two small domains and SQLAlchemy so every query stays SQL I can read out. Server-sent events were rejected because each open stream would hold one of waitress's few worker threads. Letting the browser connect to Finnhub directly was rejected because the API key would end up in the page.

Consequences: There is less framework to explain, but I write the SQL and form handling by hand so the tests have to catch more mistakes. The threads add concurrency, which is why every repository call opens its own short-lived connection.

## 2. Keeping the watchlist and alerts domains separate

Date: 2026-09-29

Status: Decided (revised 2026-10-03). This entry was first committed on 2026-09-30 and its displayed date was later edited in commit ab1ef81.

Context: The brief wants two domains that could each become their own service later, with a seam I can point to. Alerts needs to know whether a ticker is watched and what it costs, which could easily tie it to the watchlist code.

Decision: Alerts depends only on the WatchlistReader and PriceSource interfaces in app/ports.py, and create_app is the only module that plugs in the real classes, scoped to the signed-in account. A test parses every import under app/ and fails if any module crosses these boundaries.

Alternatives considered: Importing WatchlistService straight into alerts, or a foreign key from alert_rules to watchlist_items. Both were rejected because splitting alerts into its own service would then mean rewriting it.

Consequences: Alerts can move to its own service by swapping WatchlistReader for an HTTP client. The cost is no joins across domains, and rules for a removed ticker stay in the table as dormant rows.

## 3. Trigger history as its own snapshot table

Date: 2026-09-30

Status: Decided (revised 2026-10-03)

Context: A user needs to see which alerts fired, at what price and when, even after deleting the rule. The schema also has to keep each domain's data apart and keep each investor's data private.

Decision: Watchlist owns watchlist_items and alerts owns alert_rules plus alert_events, each with an owner_id and the ticker stored as plain text. When a rule fires, alert_events copies its ticker, condition, threshold and the observed price, and rule_id becomes NULL if the rule is deleted later.

Alternatives considered: Storing the last fire time and price on the alert_rules row. Rejected because it only keeps one firing and loses it when the rule is deleted. A foreign key from alert_rules.ticker to watchlist_items was already rejected in ADR-2.

Consequences: History survives rule deletion and can be listed without a join, at the cost of some duplicated values. A random rule_token on each rule stops a stale evaluation from firing a new rule that reused a deleted rule's ID.

## 4. Testing approach

Date: 2026-10-01

Status: Superseded by [9], which runs the tests against a real SQL Server instead of SQLite.

Context: The brief asks for 70% coverage on core logic, not on routing, and I only have a week. The riskiest code is how a rule fires, what happens when a price is missing and what happens when two checks run at once.

Decision: Coverage measures the app package except the Flask route files and create_app, and the tests use fake PriceSource and WatchlistReader classes so they run offline. On top of the unit tests, one end-to-end test drives a watchlist entry to a fired alert and a contract test starts python app.py and waits for /health.

Alternatives considered: Measuring every file including the routes. Rejected because route handlers are thin glue, so the number would reward tests that check nothing important.

Consequences: 240 tests reach 100% coverage of 868 statements in about 12 seconds without touching the network. The fakes would not notice if Finnhub changed its response format, so I checked the real API by hand.

## 5. Scope boundaries and account access

Date: 2026-10-01

Status: Decided (revised 2026-10-03, replacing my first choice of no login)

Context: The intended users are retail investors with separate private workspaces on one small instance. The brief makes authentication a choice I have to justify, and every extra feature is code I must secure and explain.

Decision: I added username and password accounts as supporting access control around the two domains. I deliberately did not build email or push notifications, password recovery or trading.

Alternatives considered: My first version had one shared workspace with no login, which I rejected once it was clear investors could read and change each other's notes. An email or push delivery service was rejected because it adds an outside runtime dependency beyond the price API.

Consequences: Fired alerts are only visible inside the app, and a forgotten password cannot be recovered. HTTPS and network access controls are still needed before any public use.

## 6. Splitting the monolith into two services

Date: 2026-11-17

Status: Decided

Context: Assignment 2 gives each domain its own service and its own database, so the seam from ADR-2 becomes a network call that can be slow or fail. Alerts still needs to know which tickers are watched and what they cost, and it must keep serving its own data when the watchlist service is stopped.

Decision: ADR-2 held, so the seam stays where it was: the watchlist service keeps the tracked assets and the Finnhub price adapters, the alerts service keeps its rules, history and poller, and alerts calls watchlist on the server side with one HTTP request that returns the watched tickers and their prices behind the same WatchlistReader and PriceSource interfaces. Every call has a timeout read from an environment variable, and when watchlist does not answer, rules are listed with an unknown status, a new rule is refused with a clear error and the poller skips that check.

Alternatives considered: Giving alerts its own Finnhub client was rejected because one API key has one rate limit and watchlist already knows which tickers to stream. Joining the two services in the browser was rejected for this flow because the poller runs with no browser, one request per rule was rejected as too chatty over a network, and checking rules against the last known prices while watchlist is down was rejected because a stale price could fire a rule wrongly.

Consequences: Watchlist never calls alerts, so it keeps working when alerts is stopped and the dashboard's alert summary now comes from the UI calling alerts itself. The cost is that rules cannot be created or checked while watchlist is down, and the timeout and failure paths are new code the tests have to cover.

## 7. One database per service and versioned migrations

Date: 2026-11-23

Status: Decided

Context: Assignment 1 kept both domains in one SQLite file and created the tables on first boot. Assignment 2 gives each service its own SQL Server database and login, and a database that holds data has to be changed in place. Assignment 1 was never deployed and its SQLite file was a git-ignored local file, so there were no rows to carry over, only a schema to port.

Decision: Each table moved with the service that owns it, and each schema is now a list of numbered SQL files that my own runner applies in order at startup: one transaction per file together with its row in schema_migrations, a stored checksum that stops the start if an applied file was edited, and a lock so two copies of a service cannot run the same file. The databases can no longer guarantee that a rule's ticker is watched or that its owner exists, so the code does it (a rule is created only after the watchlist confirms the ticker over HTTP, every check asks again, a rule whose ticker is gone turns dormant, and the owner ID only comes from a signed token), and migrations are forward-only: a file that fails changes nothing and is fixed before it is ever recorded, a wrong one is corrected by a new file, and damaged rows come back from an Azure point-in-time restore into a new database.

Alternatives considered: Alembic was rejected because it brings SQLAlchemy into services that use plain SQL (ADR-1), and its generated scripts are harder for me to explain line by line than a SQL file and a runner of about a hundred lines. pyodbc was rejected because it needs Microsoft's ODBC driver installed in the image, while pymssql brings its own. Running migrations from the pipeline was rejected because CI must never connect to Azure SQL and the brief asks for them at startup. Down-migrations were rejected because a rollback script that never runs in production gives false comfort.

Consequences: The service login needs the right to change its own schema, and a change the running old version cannot live with, such as dropping a column, has to wait one release because old and new code overlap during a deploy. Running the tests against a real SQL Server showed three differences from SQLite that a fake would have hidden (text is compared without case, an ID is never reused, and a CHAR column made the sign-in rate limiter deadlock because the driver sends Unicode), which is why every text column is NVARCHAR or NCHAR.

## 8. Serverless hosting on Azure

Date: 2026-11-26

Status: Decided

Context: The brief asks for the system on Azure with nothing that costs money while it is idle, inside a student credit of 100 USD, and allows two Container Apps, two serverless SQL databases on one server, one storage account and one managed identity. The app has a few users who visit now and then, so most of the day nothing runs, and the first request after a quiet spell finds a stopped container and possibly a paused database.

Decision: Both services run as Container Apps on the Consumption plan with 0 to 1 replicas at the smallest size, billed per second only while a replica runs, each database is serverless on the free offer (0.5 to 1 vCore, paused after 60 minutes, free within its monthly allowance), the UI is a storage static website billed per GB and request, and the images are in GHCR for free, with the Container Apps in Bicep redeployed by the pipeline and the server, databases and storage made once by `infra/setup.sh` because they hold data or need the SQL admin password. Scale to zero is handled at both ends: each service retries its first connection with growing waits for up to about four minutes while a paused database resumes and only then opens its port, the UI shows "starting up" and retries reads while Azure answers 503, the CD health check waits up to eight minutes, and the migrations at startup stay safe because there is at most one replica and the `sp_getapplock` lock also covers the moment a deploy runs the old and new revision side by side.

Alternatives considered: Keeping one replica always on was rejected because it bills around the clock for an app that is idle most of the day, and the Container Apps ingress CORS setting was rejected because it refuses the preflight of JSON requests. A Log Analytics workspace, which `az containerapp env create` adds by default, was left out because it is outside the allowance and bills per GB, so logs are streamed with `az containerapp logs show` and not kept. Running the background alert check as a Container Apps job was rejected because the brief allows two Container Apps and no job runner.

Consequences: The first visit after a quiet hour can take a minute or more, logs older than the running replica are lost, and the background alert check only runs while the alerts container is awake, so a rule can fire late when nobody has the app open. At 100 times the traffic I would set a minimum of one replica and allow several (the migration lock already lets them start together), move the poller out of the web process into one scheduled job, take the databases off the free offer with a longer pause delay or provisioned compute, and keep the logs in a workspace.

## 9. Pipeline and testing

Date: 2026-11-28

Status: Decided

Context: The brief asks CI to gate every push on lint, tests, coverage of at least 70% per service and image builds, CD to deploy only a commit that passed CI, and at least one test across the seam, while CI may never connect to Azure SQL. Most of what can go wrong here sits between parts (SQL Server's dialect, the HTTP call to the watchlist with its timeout, the CORS header, the logins, the Dockerfiles), so tests against fakes of those parts would pass while the real system failed.

Decision: CI runs four jobs on every push and pull request (ruff and pytest with a coverage gate per service against a real SQL Server container as the service's own login, validation of `system.yaml`, both OpenAPI documents and the Bicep file, Node tests of `ui/api.js`, and `docker compose up --build` followed by checks of `/health`, the logins, CORS and the non-root users), and CD on `main` calls that same file before it pushes any image, so nothing reaches Azure unless CI passed on that exact commit. The cross-seam test replaces the watchlist service with `StubWatchlist`, a real HTTP server on localhost that checks the service token as the real one does and can be stopped, slowed past the 3 second timeout or made to answer nonsense, while every API test also checks each answer against the service's `openapi.yaml`.

Alternatives considered: Running the cross-seam test against the compose stack was rejected because the real watchlist would ask Finnhub for prices, so the test would need the internet and an API key and would fail whenever the market data did, and because a stopped or slow container is hard to set up for one test and to undo for the next. SQLite or a mocked driver for the unit tests was rejected because the SQL Server container found three differences that SQLite hid (ADR-7). A separate deploy workflow triggered by a finished CI run was rejected because a reusable CI file called from CD ties both to the same commit without matching run IDs.

Consequences: The stub can drift from the real `/internal/snapshot`, so the alerts tests check that the endpoint exists in the watchlist's OpenAPI document and CI starts the real pair in compose, though no test fires a rule through the real watchlist with a real price. What is deliberately not tested is Finnhub itself, the pages in a real browser (a headless browser script drove them on 24 and 26 November, outside CI), the Azure deployment before it happens and a database resuming from pause, which only showed on Azure, where a cold start on 28 November found a 40613 error that no local test had produced.

## 10. No gateway in front of the two services

Date: 2026-11-28

Status: Decided

Context: The browser calls two services on two Azure addresses, so both services handle CORS, `config.js` holds two URLs, the UI copes with two cold starts, and each service checks the sign-in token itself. A gateway, one public address that forwards `/watchlist/*` and `/alerts/*` to the right service, would make the UI same-origin and give one place for rate limits and token checks, and the brief names it in §1c as a third container it does not allow.

Decision: I did not build a gateway: the browser talks to both services directly, CORS in each service's code allows only the static website's origin, and each service keeps its own token check and its own limits. I would build one when there are more than two or three services or other clients such as a mobile app that need one stable address, when the same rule (rate limits, API keys, request size, auth) has to hold for every endpoint and copying it into each service starts to drift, or when traffic is steady enough that a gateway with a fixed monthly price costs little next to what it saves.

Alternatives considered: A third Container App running nginx as a reverse proxy was rejected because the allowance is two Container Apps and because, scaled to zero like the others, it would put a third cold start in front of the two the UI already waits for. Azure Front Door was rejected because its Standard tier has a fixed monthly base fee and API Management because even its Consumption tier is a resource outside the §7 allowance. Azure Static Web Apps with linked backends was rejected because the brief asks for a Storage static website.

Consequences: Every request that carries the token or a JSON body is cross-origin and not "simple", so the browser can send a preflight `OPTIONS` before it (the live log from 28 November shows one before most reads), CORS has to be tested on both services (CI and CD both check that the UI's origin is allowed and another is not), and moving a service to a new address means a new `config.js`, which CD writes on every deploy. Without a gateway there is also no extra hop and no single point of failure in front of the services, and adding one later changes only the URLs in `config.js` and the CORS origins, because each service already validates its own tokens and input.
