# Hackathon submission pack

AGENT STACK 48, lablab.ai. Submissions close 13 December 2026, 15:00 UTC.
Track: **Specialized AI Agents**.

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
> Everything runs on self-hosted open models, so tender and bid documents never leave the operator's infrastructure. Workflows are built on LangGraph with checkpoints: a run interrupted by a restart resumes by itself. Every action lands in an append-only audit trail.
>
> It is for suppliers who bid for public contracts and for the authorities who run them.

**Categories and technologies**: AI agents, multi-agent systems, LangGraph, FastAPI, React, PostgreSQL, pgvector, vLLM, Qwen, document understanding, retrieval, reranking.

**GitHub repository**: https://github.com/Qasimali20/TenderOS

**Demo application platform**: Vercel

**Demo application URL**: https://tender-os-henna.vercel.app/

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

## Video (under five minutes)

Record at 1920 by 1080. Load the sample scenario first (`README.md`, "Sample scenario"). Sample sign-ins use
the password `sample-tenderos-2026`.

| Time | Screen | Say |
| --- | --- | --- |
| 0:00 | Landing page | Tenders are lost on paperwork. TENDEROS puts specialised agents on both sides of a tender. |
| 0:20 | Sign in as `admin`. Market Intelligence | These are live notices from PPRA, the World Bank and TED. Click a source, a type, a week: everything cross-filters. |
| 0:50 | Sign in as `admin@margalla-sample.test`. Tender Workbench on the sample tender | The agent read a real 91-page PPRA bidding document. Click a requirement: the source page opens with the sentence highlighted. Code verified the citation. |
| 1:30 | Bid Studio | Each requirement is checked against this company's documents. The status is decided by rules, with the reason. Open the draft: every statement cites evidence, and the Red Team agent flags what is unsupported. |
| 2:15 | Sign in as `evaluator@sample-authority.test`. Evaluation Room | Bids were sealed until the deadline. Now three bidders are compared against one frozen rubric. Open a score: the fact counted, the band applied, the evidence. Note the arithmetic correction on the third bidder. |
| 3:05 | Sign in as `officer@sample-authority.test`. Workbench, Amendments, upload `docs/sample/corrigendum-1-sample.pdf` | The warranty changes from one year to three. The agent proposes the change with its citation; the rule changes from 1 to 3. Approve it. |
| 3:45 | Same screen after approval, then a supplier's Bid Studio | Version 2 exists, version 1 is preserved. Only the affected checks were re-run. The supplier sees the status before and after. The evaluation is marked stale. |
| 4:20 | Agent Control Center, then Audit & Approvals | Every agent task, its model, its duration, where it stopped for a person. Every action in an append-only audit trail. |
| 4:45 | Landing page | Agents prepare and check. People decide. |

## Slides

`docs/slides.pdf`, built from `docs/slides.html`.

Sources for the market figures on the slides:

- World Bank, "How large is public procurement?": about $11 trillion a year, 12% of world GDP (2018 data).
  https://blogs.worldbank.org/developmenttalk/how-large-public-procurement
- OECD, Government at a Glance 2025, "Size of public procurement": 12.7% of GDP across the OECD in 2023.
  https://www.oecd.org/en/publications/2025/06/government-at-a-glance-2025_70e14c6c/full-report/size-of-public-procurement_6979cd47.html
- Pakistan, 15 to 20% of GDP: the range cited by the regulator and attributed to the World Bank; see PIDE,
  "Pakistan's Public Procurement Regime". https://pide.org.pk/research/pakistans-public-procurement-regime/
