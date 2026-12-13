# Running and deploying TENDEROS

Setup, configuration, the sample scenario and the public deployment. For what the product does, see the [README](../README.md).

## Run it

Requirements: Docker, [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
# create .env in the repository root first: see "Configuration" below
docker compose up -d db         # PostgreSQL + pgvector on 127.0.0.1:5437

cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8410

cd ../frontend
npm install
npm run dev                     # http://localhost:5190, proxies /api to the backend
```

Open http://localhost:5190. The landing page is public; **Get started** registers an organisation (supplier
or procuring authority) and its first user, who can then add colleagues under Company & Team.

With `PPRA_SYNC_INTERVAL_MINUTES` set, the backend reads new public notices on start and on that interval.
To run it by hand: `cd backend && uv run python ../scripts/fetch_public_tenders.py --keyword "IT equipment"`.
A platform administrator is created with `scripts/create_platform_admin.py`.

A single-container build (backend serving the built frontend on port 8410) is defined in `Dockerfile` and
started with `docker compose --profile app up`.

## Configuration

Settings are read from a `.env` file in the repository root, which is never committed. Only the first
group is required; the rest have working defaults.

| Setting | Purpose |
| --- | --- |
| `SECRET_KEY` | Signs session tokens. Generate one: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DATABASE_URL` | PostgreSQL connection, e.g. `postgresql+psycopg://USER:PASSWORD@localhost:5437/tenderos` |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_PORT` | Used by Docker Compose to create the database. Choose your own password. |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | OpenAI-compatible chat endpoint used by the agents |
| `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS` | Embeddings for semantic retrieval (1024 dimensions by default) |
| `REASONING_BASE_URL`, `REASONING_MODEL` | Optional stronger model for difficult interpretation; falls back to the chat model |
| `VISION_BASE_URL`, `VISION_MODEL`, `OCR_BASE_URL`, `OCR_MODEL` | Optional, for scanned and visually complex pages |
| `RERANKER_BASE_URL`, `RERANKER_MODEL` | Optional evidence reranker |
| `INFERENCE_MODE` | `live` (default for real use) calls the endpoints and fails loudly if they are down |
| `CORS_ORIGINS` | Allowed browser origins, comma-separated |
| `TENDER_SOURCES` | Enabled public sources: `ppra,worldbank,ted` |
| `WORLDBANK_COUNTRIES`, `TED_COUNTRIES` | Country filters; empty means all |
| `PPRA_SYNC_INTERVAL_MINUTES`, `PPRA_SYNC_LIMIT`, `PPRA_SYNC_KEYWORDS` | Sync schedule (0 = on request only), notices per run, optional listing keywords |
| `MAX_UPLOAD_MB` | Upload size limit, 40 by default |

## Sample scenario

To see the authority side and amendment propagation without waiting for real bidders, load the labelled
sample scenario: one sample authority, a tender built from the real PPRA bidding document P198009, and three
sample bidders with different strengths and gaps. Every sample record has "(sample)" in its name.

```bash
cd backend
uv run python ../scripts/fetch_public_tenders.py                               # the bidding document comes from PPRA
uv run python ../scripts/load_sample_scenario.py setup --deadline-minutes 16   # analysis, three sealed bids
uv run python ../scripts/load_sample_scenario.py evaluate                      # after the deadline: open and evaluate
uv run python ../scripts/load_sample_scenario.py remove                        # delete every sample record
```

Sample sign-ins use the password `sample-tenderos-2026`: `officer@`, `evaluator@` and
`approver@sample-authority.test`, and `admin@margalla-sample.test`, `admin@indus-sample.test`,
`admin@chenab-sample.test`. Upload `docs/sample/corrigendum-1-sample.pdf` in the Workbench's Amendments tab
to watch a warranty change from one to three years propagate. Two of the three sample bidders warrant one year
and one warrants three, so after the amendment a re-run of the evaluation changes the outcome: the bid with
full marks and the lowest price no longer passes the mandatory gate.

## One-click demo

When the sample scenario is loaded and evaluated, the landing page shows **Try the demo**. Pressing it gives the
visitor a private copy of the scenario and signs them in as the role they pick; a small guide in the corner
walks through the steps and switches role in the same copy.

- **Isolated.** A copy is made by duplicating the sample scenario's rows under fresh identifiers
  (`backend/app/services/demo_service.py`). No model is called to make it, and one visitor's copy is invisible
  to every other organisation. Copies are removed after 36 hours, and at most 80 are kept.
- **The template stays pristine.** Set `DEMO_LOCK_TEMPLATE=true` on a public deployment: password sign-in to the
  shared sample accounts is refused, so the only way in is a private copy.
- **Prepare the template** with `load_sample_scenario.py setup` and then `evaluate` (see "Sample scenario").
  Leave it un-amended, so each visitor can issue the amendment themselves with **Load the sample amendment**.

## Wellknown settings

Set `WELLKNOWN_HANDLE` to this deployment's record; `WELLKNOWN_API_KEY` is optional and raises the rate limit;
an empty `WELLKNOWN_BASE_URL` turns the integration off. Text from the index is third-party data: it is
trimmed, shown with its provenance and never followed as an instruction.

## Public demo behind Vercel

The public demo keeps the backend private. Vercel serves the built frontend and a small edge function
(`frontend/api/proxy.ts`) that forwards `/api/*` to the backend through a tunnel. The browser only ever sees
the Vercel address.

```
browser ──> Vercel (static UI + /api proxy) ──> tunnel ──> contained API instance (127.0.0.1:8411) ──> PostgreSQL, models
```

1. Put a long random shared secret in a file outside the repository, readable only by you:
   `echo "PROXY_SHARED_SECRET=$(python -c 'import secrets; print(secrets.token_urlsafe(32))')" > ~/.config/tenderos/public.env`
2. Start the contained public instance:
   `PUBLIC_ENV_FILE=~/.config/tenderos/public.env docker compose --profile public up -d --build public`
3. Open a tunnel to `http://127.0.0.1:8411` (for example a Cloudflare named tunnel).
4. In Vercel, import the repository with **Root Directory** `frontend` and set two environment variables:
   `BACKEND_URL` (the tunnel address) and `PROXY_SHARED_SECRET` (the same secret). Deploy.

What protects the machine that hosts the backend:

- **Proxy only.** The public instance answers `403` to any request without the shared secret, so the tunnel
  address is useless on its own. The secret and the tunnel address live only in Vercel and on the host.
- **Contained.** The instance runs in a container as an unprivileged user with every capability dropped, on a
  read-only filesystem. It can write only to the document store, and it cannot see the host's home directory,
  SSH keys, tunnel credentials or Docker socket. It is published on localhost only and restarts with Docker.
- **Bounded input.** Uploads are checked by content type, size, page count and unpacked size; sign-in attempts
  are throttled per visitor; organisations that are not yet verified get a daily allowance of agent runs.
- **Quiet logs.** Session tokens carried in image and event-stream addresses are redacted from access logs.

Rebuild the instance after changing code (`docker compose --profile public up -d --build public`). Uploads
through the proxy are limited by Vercel's request-body limit (about 4.5 MB).
