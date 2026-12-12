# TENDEROS

Evidence-driven procurement platform with two workspaces on one tender lifecycle: suppliers discover
tenders and prepare bids, procurement authorities evaluate them against a frozen rubric. Eight agents on
LangGraph do the reading, matching, drafting and critique. Eligibility gates, scoring and price arithmetic
are computed by code. People approve every consequential step, and nothing is awarded automatically.

The signature scenario: an authority issues an amendment to a published tender. TENDEROS proposes a cited
change set, a person approves it, a new immutable tender version is created, and only the affected
compliance checks and evaluation steps are re-run. Earlier versions and results stay viewable.

## Data

- **Tender notices** are read from three public sources and stored with source address, retrieval time and
  checksum: Pakistan's PPRA EPMS portal (notice page and bidding documents), the World Bank procurement
  notices API (Pakistan projects by default) and the EU's TED search API. Sources and country filters are
  set with `TENDER_SOURCES`, `WORLDBANK_COUNTRIES` and `TED_COUNTRIES`. The sync runs on a schedule and on request.
- **Everything else is entered by its users**: organisations register, suppliers upload their own
  evidence and type their own prices, authorities upload their own tenders. Nothing is seeded or simulated.
- **Model outputs** come from the configured model endpoints (`INFERENCE_MODE=live`). If they are down,
  workflows fail with an error; nothing is invented in their place.

## Stack

- Backend: FastAPI, SQLAlchemy 2, Alembic, LangGraph with PostgreSQL checkpoints, Pydantic schemas for every model output
- Frontend: React 18, TypeScript, Vite, Tailwind, TanStack Query, Recharts
- Data: PostgreSQL 17 with pgvector. Documents on a private filesystem path, never a public directory
- Models: any OpenAI-compatible endpoints (chat, vision, OCR, embeddings), configured in `.env`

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

## How it is used

**Suppliers**: complete the company profile and upload evidence (Company & Team), match open tenders
(Tender Discovery), analyse a public notice into a requirements register (Tender Workbench), then assess
eligibility, draft, enter prices and export the bid package (Bid Studio). Bids for public notices are
submitted on the source portal by the supplier.

**Procuring authorities**: create a tender and upload its documents (Our Tenders), analyse, review and
approve requirements and rubric, publish, receive sealed bids, open them after the deadline, evaluate and
approve (Evaluation Room). Amendments are uploaded in the Workbench and propagate to affected bids.

**Platform administrators**: verify organisations (Organisations). An unverified organisation can work
privately but cannot publish a tender or lodge a bid with another organisation.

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

## Trust boundaries

Enforced in the API, not in the interface:

- A supplier cannot read another supplier's documents, evidence or bid (404, and the attempt is audited).
- The authority sees only the count of sealed bids until the recorded bid-opening step.
- Suppliers cannot see evaluation data or alter a tender or rubric.
- An approved tender version and rubric are immutable. Changes go through an approved amendment.
- The audit table rejects updates and deletes at the database level.

## Tests

```bash
cd backend && uv run pytest      # uses an isolated tenderos_test database and no model endpoints
cd frontend && npm run typecheck && npm run build
```

The backend suite covers accounts and team management, scoring and arithmetic, the compliance rules,
tenant isolation, bid opening, amendment versioning and impact, and prompt-injection handling.

## Known limits

- Extraction and matching quality has not been measured against an annotated ground-truth set yet, so no accuracy figures are claimed.
- Uploads are type- and size-checked. There is no malware scanner.
- TENDEROS never submits to an external portal. Bids for public notices are exported and submitted by the supplier.
- There is no email delivery yet: administrators set colleagues' initial passwords, and there is no self-service password reset.
- Organisation verification is a manual review by a platform administrator; there is no registry lookup.

The full product brief is in `docs/PRODUCT_SPEC.md`.

## One-click demo

When the sample scenario is loaded and evaluated, the landing page shows **Try the demo**. Pressing it gives the
visitor a private copy of the scenario and signs them in as the role they pick; a small guide in the corner
walks through the five steps and switches role in the same copy.

- **Isolated.** A copy is made by duplicating the sample scenario's rows under fresh identifiers
  (`backend/app/services/demo_service.py`). No model is called to make it, and one visitor's copy is invisible
  to every other organisation. Copies are removed after 36 hours, and at most 80 are kept.
- **The template stays pristine.** Set `DEMO_LOCK_TEMPLATE=true` on a public deployment: password sign-in to the
  shared sample accounts is refused, so the only way in is a private copy.
- **Prepare the template** with `load_sample_scenario.py setup` and then `evaluate` (see "Sample scenario").
  Leave it un-amended, so each visitor can issue the amendment themselves with **Load the sample amendment**.

## For other AI agents: the MCP server

TENDEROS is also a tool other agents can call. `POST /api/mcp` is a Model Context Protocol server (Streamable
HTTP, stateless, no sign-in). It is read-only and limited to data that is already public.

| Tool | What an agent gets |
|---|---|
| `search_tenders` | Live public tender notices from PPRA, the World Bank and TED, by keyword, source and deadline |
| `get_tender` | Buyer, deadline, source link and versions of one tender |
| `list_requirements` | The requirements register: each requirement with the page it was quoted from, the quoted text, whether code verified the citation, and its machine-checkable rule |
| `get_evaluation_rubric` | Published criteria, marks and scoring bands |
| `list_amendments` | What each approved amendment changed, before and after |
| `find_external_tender_sources` | Other live tender-data tools for places TENDEROS has no connector for, found through the Wellknown index |
| `check_bid_readiness` | Rule-level screening of facts an agent declares about a company's documents: missing, expired, issued to another entity, below a published threshold |

Connect any MCP client to the public endpoint:

```bash
claude mcp add --transport http tenderos https://tender-os-henna.vercel.app/api/mcp
```

### Wellknown index

[Wellknown](https://wellknown.network) is a live index of agents, MCP servers and tools that keeps what a
publisher declares apart from what the index itself observed. TENDEROS uses it three ways:

- **Listed and observed.** The MCP server is announced as `tenderos-public-procurement-data`; the index probes
  it and records its liveness and the hash of its tool definitions.
- **Wider discovery.** Tender Discovery shows other tender-data tools that are responding right now (UK, EU and
  other national feeds), with declared and observed facts in separate columns. Nothing is connected
  automatically; a person decides. The same lookup is the `find_external_tender_sources` tool.
- **Independent status.** The Discovery page shows TENDEROS's own record as the index sees it: live or not,
  tools observed, response time, and the tool-surface hash, which changes if the tools ever change.

Set `WELLKNOWN_HANDLE` to this deployment's record; `WELLKNOWN_API_KEY` is optional and raises the rate limit;
an empty `WELLKNOWN_BASE_URL` turns the integration off. Text from the index is third-party data: it is
trimmed, shown with its provenance and never followed as an instruction.

The server makes no model calls and stores nothing. Bids, evidence libraries, evaluations and audit data are
not reachable through it. It is advertised for discovery at `/.well-known/ai-catalog.json`.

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
