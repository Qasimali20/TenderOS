# TENDEROS

**AI agents for both sides of public procurement.** Suppliers find tenders and prepare bids they can
defend. Procuring authorities evaluate those bids against a frozen rubric. Every requirement is traced to
the page it came from, and every outcome is computed by code that can be audited.

**[Try the live demo](https://tender-os-henna.vercel.app/)** · no sign-up, you get a private copy of a sample tender

![TENDEROS](docs/cover.png)

Built for the AGENT STACK 48 – AI Agents & Tools Hackathon on lablab.ai.

## The problem

Public tenders are won and lost on paperwork. A bidding document can run past 90 pages, and a supplier
who misses one mandatory clause is disqualified however good the offer is. On the other side, evaluation
committees compare bids by hand, and when an amendment is issued mid-process someone has to work out which
requirements changed and which bids are affected.

## The rule behind the design: models read, code decides

Language models extract requirements, read evidence and draft text. They never decide an outcome.
Mandatory gates, technical marks, price corrections and rankings are computed by deterministic code, so the
same bid always gets the same result. People approve every consequential step, and nothing is awarded
automatically.

## What it does

### For suppliers

| | |
|---|---|
| **Tender Discovery** | Live public notices from PPRA (Pakistan), the World Bank and TED (EU), matched to the company's profile |
| **Tender Workbench** | The bidding document becomes a register of requirements, each with its page, its quoted sentence and a rule code can check |
| **Compliance matrix** | Each requirement checked against the documents the company actually holds |
| **Bid Studio** | A draft bid written only from that evidence, with gaps shown as gaps |
| **Red Team** | A separate agent attacks the draft and lists what an evaluator would flag |
| **Market Intelligence** | Who is buying what, and when tenders close |

![Tender Workbench: source page, extracted requirements and the rule code checks](docs/slides/workbench.png)

### For procuring authorities

| | |
|---|---|
| **Publish** | Upload a tender, review and approve its requirements and evaluation rubric |
| **Sealed bids** | Only the count of bids is visible until the recorded opening step |
| **Evaluation Room** | Every opened bid scored against one frozen rubric: mandatory gates, technical marks, arithmetic corrections to prices, integrity findings, ranking |
| **Amendments** | A change creates a new version of the tender and re-checks every affected bid |
| **Agent Control Center** | Every agent run, step by step |
| **Audit & Approvals** | Every action by agents and people, and the gates where a person signs off |

![Evaluation Room: three bids against one rubric](docs/slides/evaluation.png)

## The scenario in the demo

The demo is built from a real 91-page public bidding document for IT equipment. The agents turned it into
52 requirements, 42 of them mandatory, and code confirmed 51 of the 52 quoted sentences on the page they cite.

Three sample bidders have lodged bids. In the first evaluation one bid has full marks and the lowest price.
Then the authority issues an amendment raising the warranty requirement from one year to three. No bid is
edited and no model is asked for an opinion: the tender gets a new version, every bid is re-checked, the
evaluation is marked stale, and when it is run again the bid that was in front no longer passes the
mandatory gate.

In the demo you can do this yourself, switching between the procurement officer, the evaluator and a
bidder. A guide in the corner walks through the steps.

## How it works

```
 public notices ─┐
 uploaded tender ─┼─> agents read, match, draft, critique ─> code gates, scores, ranks ─> a person approves
 company evidence ─┘            (LangGraph)                      (deterministic)             (audit trail)
```

Eight agents run as LangGraph workflows that can pause at a human approval gate and resume later:

| Agent | Job |
|---|---|
| Tender analysis | Turns a bidding document into cited requirements and a rubric |
| Opportunity | Matches open tenders to a supplier's profile |
| Compliance | Checks requirements against the supplier's evidence |
| Bid preparation | Drafts the bid from that evidence |
| Red Team | Critiques the draft before it is lodged |
| Bid evaluation | Reads opened bids for the evaluator; code does the scoring |
| Amendment | Proposes a cited change set and works out what it affects |
| Audit decision | Summarises the record for the person approving |

## For other AI agents: the MCP server

TENDEROS is also a tool other agents can call. It runs a Model Context Protocol server that is read-only,
needs no sign-in, and is limited to data that is already public.

```bash
claude mcp add --transport http tenderos https://tender-os-henna.vercel.app/api/mcp
```

| Tool | What an agent gets |
|---|---|
| `search_tenders` | Live public tender notices by keyword, source and deadline |
| `get_tender` | Buyer, deadline, source link and versions of one tender |
| `list_requirements` | Each requirement with its page, quoted text, whether the citation was verified, and its rule |
| `get_evaluation_rubric` | Published criteria, marks and scoring bands |
| `list_amendments` | What each approved amendment changed, before and after |
| `check_bid_readiness` | Rule-level screening of facts an agent declares about a company's documents |
| `find_external_tender_sources` | Other live tender-data tools, found through the [Wellknown](https://wellknown.network) index |

The server is listed on Wellknown, which independently records whether it is live and whether its tools
have changed. Bids, evidence, evaluations and audit data are not reachable through it.

## Built with

| | |
|---|---|
| **Agents** | LangGraph with PostgreSQL checkpoints; a Pydantic schema for every model output |
| **Models** | Open models served locally, no external AI API: Qwen for reasoning, vision, embeddings and reranking, PaddleOCR for scanned pages. Any OpenAI-compatible endpoint works. |
| **Backend** | Python, FastAPI, SQLAlchemy 2, Alembic |
| **Data** | PostgreSQL 17 with pgvector |
| **Frontend** | React 18, TypeScript, Vite, Tailwind, TanStack Query, Recharts |
| **Hosting** | Vercel for the interface, Docker for the backend |

## Trust boundaries

Enforced in the API, not just in the interface:

- A supplier cannot read another supplier's documents, evidence or bid.
- The authority sees only the count of sealed bids until the recorded opening step.
- Suppliers cannot see evaluation data or change a tender or rubric.
- An approved tender version and rubric cannot be edited. Changes go through an approved amendment.
- The audit table rejects updates and deletes at the database level.
- Each demo visitor's workspace is private to them and is removed after 36 hours.

## Run it locally

Requirements: Docker, [uv](https://docs.astral.sh/uv/), Node 20+, and an OpenAI-compatible model endpoint.

```bash
docker compose up -d db

cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8410

cd ../frontend
npm install
npm run dev          # http://localhost:5190
```

Settings, the sample scenario and deployment are covered in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

```bash
cd backend && uv run pytest                           # isolated test database, no model endpoints needed
cd frontend && npm run typecheck && npm run build
```

## Known limits

- Extraction and matching quality has not been measured against an annotated ground-truth set, so no accuracy figures are claimed beyond the citation check above.
- Uploads are checked for type and size. There is no malware scanner.
- TENDEROS never submits to an external portal. Bids for public notices are exported and submitted by the supplier.
- There is no email delivery yet, so no self-service password reset.
- Organisation verification is a manual review by a platform administrator.

## More

- [Slides](docs/slides.pdf)
- [Product brief](docs/PRODUCT_SPEC.md)
- [Setup and deployment](docs/DEPLOYMENT.md)
