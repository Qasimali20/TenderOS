# Hackathon submission pack

AGENT STACK 48. Submissions close 13 December 2026 at 17:00 CET (16:00 UTC, 9:00 PM in Pakistan).

Tracks: **Specialized AI Agents**, **Tools and Toolkit for AI Agents** (the MCP server and its Wellknown listing), and the special track **Human+Tech Week** (areas: Flourishing Cities &
Communities; Human+AI Collaboration & Trust).

## Form fields

**Title** (5 to 50 characters)

> TENDEROS: agents for public procurement

**Short description** (50 to 255 characters)

> AI agents for both sides of a public tender. They trace every requirement to its page, check a bidder's evidence, draft the bid and help authorities score it. Code decides gates and scores; people approve. Try it in one click.

**Long description** (600 to 2000 characters)

> Public tenders are lost on paperwork, not price. A bidding document runs to ninety pages, and one expired certificate or missed form gets a bid rejected. Across the table, procurement officers must check every claim in every bid and defend each mark they award.
>
> TENDEROS puts eight specialised agents on that work, for suppliers and for procuring authorities. It reads live notices from Pakistan's PPRA portal, the World Bank and the EU's TED. The Tender Analysis agent turns a real 91-page bidding document into 52 requirements in about 90 seconds, each cited to its page, and code verifies the quoted words are really there (98% on the sample). The Compliance agent maps a supplier's certificates, contracts and financials to each requirement. The Bid Preparation agent drafts the response only from that evidence, and a Red Team agent challenges every statement. For authorities, bids stay sealed until the deadline, then the Bid Evaluation agent assesses them against one frozen rubric.
>
> The agents never decide. Eligibility gates, scores and price arithmetic are computed by code from the published rules, and publishing, opening bids, scores and the final report each need a named person. When a tender is amended, TENDEROS versions it, shows exactly what changed and re-checks only what the change touches. In the sample, raising the warranty from one year to three makes the top-scoring, lowest-priced bid fail the mandatory gate.
>
> Everything runs on self-hosted open models, so documents never leave the operator's infrastructure. Workflows run on LangGraph with checkpoints, and every action lands in an append-only audit trail. Other agents can use it too: a read-only MCP server, listed and verified in the Wellknown index, exposes public tenders and their cited requirements.
>
> Try it without an account: one click on the landing page opens a private copy of a sample tender with three bidders, and a guide walks you through the amendment.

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

Open https://tender-os-henna.vercel.app/ and press **Try the demo**. No sign-up and no password.

You get a **private copy** of a sample scenario: one procuring authority, a tender built from the real PPRA
bidding document P198009 (91 pages), and three sample bidders whose bids have been opened and evaluated.
Nothing you do affects any other visitor, so approve, amend and re-evaluate freely. Sample organisations carry
"(sample)" in their names; the bidding document is real and public.

Pick a role to start (you can switch at any time from the **Demo guide** in the bottom-right corner):

| Role | Where you land | What to look at |
|---|---|---|
| Procurement officer | Tender Workbench | Click a requirement: its source page opens with the sentence highlighted. Then the Amendments tab |
| Bid evaluator | Evaluation Room | Eligibility gates, marks per criterion with the fact and band behind each, price corrections, integrity findings |
| Supplier (bidder) | Bid Studio | Compliance matrix decided by rules, the evidence-only draft, Red Team findings |

The five-minute path, which the Demo guide walks through:

1. **Read the tender** as the officer. Every requirement is cited to its page.
2. **See a bidder's side**: switch to Supplier and open Bid Studio.
3. **Compare the bids**: switch to Evaluator and open the Evaluation Room.
4. **Change the tender**: as the officer, open Amendments and press **Load the sample amendment**. Agents analyse
   it live (about half a minute) and propose the exact change with its citation. Approve it: version 2 is
   created, version 1 is preserved, and only the affected checks are re-run.
5. **See what the change did**: the supplier sees each status before and after; the evaluation is marked stale.

Notes for judges: inference runs live on self-hosted open models, so a workflow takes from half a minute to
two minutes. You can also register your own organisation from the landing page. Other agents can connect to
the MCP server at `https://tender-os-henna.vercel.app/api/mcp` without signing in.

## Video (4 minutes 25 seconds)

`docs/tenderos-demo.mp4` (1920 by 1080, 48 MB; kept out of the repository). It follows the order the
guidelines recommend:

| Time | Part |
| --- | --- |
| 0:00 | The problem, for suppliers and for authorities |
| 0:16 | Eight agents, each with one job; models read, code decides, people approve |
| 0:31 | Product demo on the live system: public notices, a real 91-page bidding document turned into a cited register, compliance by rules, the evidence-only draft and Red Team review, sealed bids and the frozen rubric, the amendment from one year to three, version 2 with version 1 preserved, agent records |
| 2:17 | The evaluation run again on version 2: the bid with full marks and the lowest price now fails the mandatory gate, and the bidder that already offered three years still stands |
| 2:38 | Try it yourself: one click on the landing page opens a private copy of the tender, with a guide |
| 2:57 | Also a tool for other agents: the MCP server, its Wellknown listing, and other live tender sources found through the index |
| 3:18 | Market size, where we start and how it earns |
| 3:43 | How it compares with existing tools |
| 3:58 | Running today on real data |
| 4:12 | What comes next |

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
