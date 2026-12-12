# Hackathon submission pack

AGENT STACK 48. Submissions close 13 December 2026 at 17:00 CET (16:00 UTC, 9:00 PM in Pakistan).

Track: **Specialized AI Agents**, and the special track **Human+Tech Week** (areas: Flourishing Cities &
Communities; Human+AI Collaboration & Trust).

## Form fields

**Title** (5 to 50 characters)

> TENDEROS: agents for public procurement

**Short description** (50 to 255 characters)

> Eight specialised agents read real public tenders, trace every requirement to its page, check a bidder's evidence, draft the bid and help authorities evaluate. Code decides gates and scores; people approve.

**Long description** (600 to 2000 characters)

> Public tenders are won and lost on paperwork. A bidding document runs to ninety pages, the mandatory conditions are scattered through it, and one expired certificate or missed form gets a bid rejected. On the other side of the table, procurement officers must check every claim in every bid and defend each mark they award.
>
> TENDEROS puts eight specialised agents on that work, for both sides of the tender. It reads live notices from Pakistan's PPRA portal, the World Bank and the EU's TED. The Tender Analysis agent turns a bidding document into a register of requirements, each one cited to its page, and code then verifies that the quoted words are really there. The Compliance agent maps a supplier's certificates, contracts and financials to each requirement. The Bid Preparation agent drafts the response only from that evidence, and a Red Team agent challenges every statement. For authorities, bids stay sealed until the deadline, then the Bid Evaluation agent assesses them against one frozen rubric.
>
> The agents never decide. Eligibility gates, weighted scores and price arithmetic are computed by code from the published rules. Publishing, opening bids, unclear eligibility, scores and the final report each need a named person. When a tender is amended, TENDEROS versions it, shows exactly what changed, and re-checks only the bids and evaluations the change touches.
>
> Everything runs on self-hosted open models, so documents never leave the operator's infrastructure. Workflows are built on LangGraph with checkpoints, and every action lands in an append-only audit trail. Other agents can use it too: a read-only MCP server exposes public tenders and their cited requirements.
>
> It is for suppliers who bid for public contracts and for the authorities who run them: public institutions get a faster, fairer and fully explainable evaluation, and every consequential decision stays with a named person.

**Categories and technologies**: AI agents, multi-agent systems, LangGraph, FastAPI, React, PostgreSQL, pgvector, vLLM, Qwen, Vercel (Built on Vercel), MCP server, Wellknown, document understanding, retrieval, reranking.

**GitHub repository**: https://github.com/Qasimali20/TenderOS

**Demo application platform**: Vercel

**Demo application URL**: https://tender-os-henna.vercel.app/

## Human+Tech Week: how TENDEROS meets the challenge requirements

| Requirement | TENDEROS |
|---|---|
| A clearly defined human or institutional need | Public bodies must evaluate bids fairly and defend every mark; suppliers lose tenders on paperwork rather than merit. |
| A functional agent | Eight agents running live on real public tender documents; try it at the demo URL. |
| Preserves or enhances human agency | Agents prepare and check; they never decide. Publishing, opening bids, unclear eligibility, scores, amendments and the final report each need a named person, recorded in an append-only audit trail. |
| A tangible improvement over existing approaches | A 91-page bidding document becomes a cited requirements register in about 90 seconds; scores are reproducible from the published rubric; an amendment re-checks only what it changes instead of restarting the work. |
| A realistic pathway to adoption | It reads the standard bidding-document format already used for Pakistan's federal tenders, and runs entirely on the operator's own infrastructure with open models, so documents never leave the institution. |

## Technical architecture

```
React + TypeScript UI ── /api ──> FastAPI
                                    ├─ Security core: sessions, roles, tenant scoping, sealed bids, audit trail
                                    ├─ Document pipeline: validation → private storage → text / OCR → page-aware chunks → embeddings
                                    ├─ Agent workflows (LangGraph, PostgreSQL checkpoints, human gates)
                                    │     Tender Discovery · Opportunity Intelligence · Tender Analysis · Compliance
                                    │     Bid Preparation · Bid Evaluation · Red Team / Integrity · Audit and Decision
                                    ├─ Deterministic services: citation check, rule engine, eligibility gates, scoring, price arithmetic,
                                    │     amendment diff and impact graph
                                    └─ PostgreSQL + pgvector (system of record) · self-hosted open models on vLLM (chat, vision, OCR, embeddings, reranker)
```

- **How an agent run works.** Each workflow is a LangGraph graph whose state is checkpointed in PostgreSQL, so an
  interrupted run resumes. Model output must validate against a schema before it is stored. Every step records
  its model, duration and evidence, and a run stops at a human gate where a decision is needed.
- **Models read; code decides.** Models extract requirements, read evidence and draft text. Code verifies that
  each quoted passage is on the cited page, applies date, legal-entity and threshold rules, computes gates,
  scores and price corrections, and builds the amendment change set.
- **Integrations.** Public tender sources (PPRA, World Bank, TED) through a common connector interface; any
  OpenAI-compatible model endpoint; DOCX and XLSX export of bids and evaluation reports.
- **Agent-ready tool.** `POST /api/mcp` is a read-only Model Context Protocol server (Streamable HTTP, no
  sign-in) with seven tools: `search_tenders`, `get_tender`, `list_requirements`, `get_evaluation_rubric`,
  `list_amendments`, `check_bid_readiness` and `find_external_tender_sources`. Any MCP client can connect to
  `https://tender-os-henna.vercel.app/api/mcp`; the server is advertised at `/.well-known/ai-catalog.json` for
  discovery indexes. It returns only public data, makes no model calls and stores nothing.
- **Wellknown.** The MCP server is listed in the Wellknown index (`tenderos-public-procurement-data`), which
  observes its liveness and tool surface. TENDEROS also queries the index: Tender Discovery and the
  `find_external_tender_sources` tool show other live tender-data tools for places TENDEROS has no connector
  for, with what each publisher declares kept apart from what the index observed, and the page shows
  TENDEROS's own record as the index sees it. A person decides whether to use any external tool.
- **Intended use.** A supplier prepares an evidence-backed bid; a procuring authority analyses a tender,
  opens sealed bids, evaluates them against one approved rubric and handles amendments with a full audit trail.

## How to try it

Open https://tender-os-henna.vercel.app/ and choose **Sign in**. A labelled sample scenario is loaded: one sample
authority, a tender built from the real PPRA bidding document P198009, and three sample bidders. Every sample
record has "(sample)" in its name. All sample accounts use the password `sample-tenderos-2026`.

| Sign in as | Email | What to look at |
|---|---|---|
| Procurement officer | `officer@sample-authority.test` | Tender Workbench: requirements with page citations, the rubric, the Amendments tab and version history |
| Evaluator | `evaluator@sample-authority.test` | Evaluation Room: eligibility gates, criterion scores, price corrections, integrity findings |
| Approver | `approver@sample-authority.test` | Evaluation Room and Audit: the human approval gates |
| Supplier (strong experience, one expired certificate) | `admin@margalla-sample.test` | Bid Studio: compliance matrix, draft bid, findings, before/after the amendment |
| Supplier (strong certificates, few references) | `admin@indus-sample.test` | Bid Studio |
| Supplier (strong finances, incomplete evidence) | `admin@chenab-sample.test` | Bid Studio |

A five-minute path:

1. Sign in as the procurement officer and open the tender in the Workbench. Click a requirement to jump to its
   source page.
2. Open the Amendments tab. The tender is at version 2: a warranty change from one to three years has been
   approved and propagated, and version 1 is still there in the history.
3. Sign in as the Margalla supplier and open Bid Studio to see that supplier's own before-and-after statuses.
   Sign in as another supplier to confirm that nothing of Margalla's is visible.
4. Sign in as the evaluator and open the Evaluation Room: the evaluation is marked stale by the amendment.
5. Open Agent Control to replay any workflow run, and Audit for the record of who approved what.

Notes for judges: you can also register your own organisation from the landing page. Inference runs live on
self-hosted open models, so a new workflow takes one to two minutes. File uploads through the public site are
limited to about 4.5 MB.

## Video (4 minutes)

`docs/tenderos-demo.mp4` (1920 by 1080, 40 MB; kept out of the repository). It follows the order the
guidelines recommend:

| Time | Part |
| --- | --- |
| 0:00 | The problem, for suppliers and for authorities |
| 0:16 | Eight agents, each with one job; models read, code decides, people approve |
| 0:31 | Product demo on the live system: public notices, a real 91-page bidding document turned into a cited register, compliance by rules, the evidence-only draft and Red Team review, sealed bids and the frozen rubric, the amendment from one year to three, version 2 with version 1 preserved, agent records |
| 2:33 | Also a tool for other agents: the MCP server, its Wellknown listing, and other live tender sources found through the index |
| 2:53 | Market size, where we start and how it earns |
| 3:18 | How it compares with existing tools |
| 3:33 | Running today on real data |
| 3:47 | What comes next |

## Cover image

`docs/cover.png` (1920 by 1080, 16:9).

## Slides

`docs/slides.pdf`, built from `docs/slides.html`.

Sources for the market figures on the slides:

- World Bank, "How large is public procurement?": about $11 trillion a year, 12% of world GDP (2018 data).
  https://blogs.worldbank.org/developmenttalk/how-large-public-procurement
- OECD, Government at a Glance 2025, "Size of public procurement": 12.7% of GDP across the OECD in 2023.
  https://www.oecd.org/en/publications/2025/06/government-at-a-glance-2025_70e14c6c/full-report/size-of-public-procurement_6979cd47.html
- Pakistan, 15 to 20% of GDP: the range cited by the regulator and attributed to the World Bank; see PIDE,
  "Pakistan's Public Procurement Regime". https://pide.org.pk/research/pakistans-public-procurement-regime/
