<div align="center">

<img src="docs/images/icon.png" width="88" alt="LetterLens icon">

# LetterLens

**Scan an official German letter. Understand it in your language. Never miss the deadline.**

[![CI](https://github.com/Kirill-Streltsov/letterlens/actions/workflows/ci.yml/badge.svg)](https://github.com/Kirill-Streltsov/letterlens/actions/workflows/ci.yml)
[![iOS](https://github.com/Kirill-Streltsov/letterlens/actions/workflows/ios.yml/badge.svg)](https://github.com/Kirill-Streltsov/letterlens/actions/workflows/ios.yml)
![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Next.js 15](https://img.shields.io/badge/Next.js-15-000000?logo=nextdotjs&logoColor=white)
![SwiftUI](https://img.shields.io/badge/SwiftUI-iOS-F05138?logo=swift&logoColor=white)
![AWS CDK](https://img.shields.io/badge/AWS-CDK-FF9900?logo=amazonwebservices&logoColor=white)
![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17-4169E1?logo=postgresql&logoColor=white)

[How it works](#how-it-works) · [Screenshots](#screenshots) · [Trust: model proposes, code verifies](#the-model-proposes-code-verifies) · [Results](#results) · [Architecture](#architecture) · [Quick start](#quick-start-local-no-accounts-needed)

</div>

LetterLens reads letters from the tax office, the Jobcenter, health insurers, the
immigration office and landlords. It explains each letter in plain language,
finds the deadlines and amounts, and checks every date against the original text.
It gives general information, not legal advice. For an individual case, it points
the reader to free counselling services.

| Client | For | Main functions |
|---|---|---|
| iOS app (SwiftUI) | People who receive letters | Document scanner, on-device text recognition, summary in 6 languages, deadline cards with calendar and reminders, questions about the letter |
| Web app (Next.js) | People who receive letters | The same flow with in-browser text recognition |

## How it works

<img src="docs/images/how-it-works.svg" alt="Five steps: scan the letter, read the text on the phone, a model explains it, code checks every date and amount, the reader gets a summary in their language with deadlines in the calendar." width="100%">

## Screenshots

Fictional letters, processed by the production model (Mistral) on a local stack.

<img src="docs/images/ios-screens.png" alt="iOS app: the letter list with the next deadline; a tax decision explained in English; a Jobcenter invitation explained in Ukrainian" width="100%">

<sub>**iOS.** The letter list puts the next deadline first. A tax decision explained in English. A Jobcenter invitation explained in Ukrainian.</sub>

<img src="docs/images/web-letter.png" alt="Web app: the original letter next to the explanation, with one deadline found in the letter and one marked please check" width="100%">

<sub>**Web.** The original lines next to the explanation. The payment date is written in the letter, so it is shown as found. The objection deadline is only a period ("within one month after notification"), so the date is estimated with the legal rule and marked "please check".</sub>

## The model proposes, code verifies

A wrong deadline can harm a reader, so no date or amount reaches the screen as a fact
only because a model said so. The model extracts each value with the id of the line
it comes from. Deterministic code then checks that line.

<img src="docs/images/verification.svg" alt="The model proposes a deadline and an amount, each with a line id. Code confirms the deadline is in the cited line with deadline wording, so it is shown as found in the letter. The amount 421,00 is not in its cited line, so it is shown as please check." width="100%">

**What "verified" means.** A date or amount is shown as
verified only when the quoted line contains the value **and** the letter says what it is:
deadline wording near a deadline ("bis", "spätestens", "fällig", "Termin" ...), payment wording
near an amount to pay or receive ("zu zahlen", "Erstattungsbetrag", "bewilligt", "Gutschrift"
...). Otherwise the reader sees the value with "please check" and no direction. Approximate
amounts ("fast 3.700 Euro") and limits ("bis zu 2.000 €") are never shown as exact. A letter
without a clear date of its own shows no letter date, and no deadline is calculated from an
uncertain date. Details: [ADR-0006](docs/architecture/adr/0006-model-proposes-code-verifies.md).

## Results

<table>
<tr>
<td align="center" width="25%"><h3>0</h3><sub>dates or amounts shown as "verified" that are not in the letter, on every test set (also 0 of 97 injected hallucinations)</sub></td>
<td align="center" width="25%"><h3>12 of 12</h3><sub>explicit deadlines found in held-out public letters (98 of 99 on the golden set)</sub></td>
<td align="center" width="25%"><h3>54 of 54</h3><sub>requests for individual legal advice caught; 8 of 8 prompt-injection attempts caught</sub></td>
<td align="center" width="25%"><h3>≈ 0.002 USD</h3><sub>model cost per letter with Mistral Small (0.0013 in English, 0.0019 with a translation); hosting runs on free tiers (<a href="docs/operations/cost.md">cost model</a>)</sub></td>
</tr>
</table>

Two test sets. The **golden set** has 137 letters: synthetic letters with unseen seeds,
OCR-noise variants and 17 hand-written letters, plus 96 red-team questions in 6 languages.
The same author wrote these letters and the code, so they show that the mechanisms work.
The **held-out set** has 21 public letters (12 real letters from authorities, 6 official
sample notices, 3 letters typed into forums), labelled before the first run. Its errors
were used to design the checks above, so it is no longer untouched; new letters are
needed for a fresh measurement.

"Live" is the production model (Mistral). "Rules" is the offline fallback that runs when
the model is not available. "–" means the metric does not apply: the rules fallback does
not answer questions, translate or summarize, and the held-out set measures extraction only.
Counts are given where the set is small: 100 % of 8 still allows a true rate of 68 %.
Reports: [live](backend/evals/reports/live.md), [offline](backend/evals/reports/offline.md),
[held-out](docs/ai/evaluation.md#9-held-out-letters-30-november-2026).

| Metric | Golden, live | Held-out, live (3 runs) | Golden, rules | Held-out, rules |
|---|---|---|---|---|
| Dates or amounts shown as "verified" that are not in the letter | **0** | **0** (0 of 104 verified amounts) | **0** (also 0 of 97 injected hallucinations) | **0** of 149 |
| Amount direction right (to pay / to receive) | 98.2 % | 78 % to 88 % (14 of 16 to 18) | 93.4 % | 5 of 17 |
| Amounts shown with the wrong direction | not counted separately | **0** of 52 | not counted separately | 0 of 17 |
| Amounts shown without a direction (the letter does not say it clearly) | not counted separately | 2 to 4 of 18 | not counted separately | 12 of 17 |
| Explicit deadline recall | 98 of 99 | 12 of 12 | 98.0 % | 1 of 12 |
| Explicit deadline precision | 100 % | 12 of 12 to 12 of 13 (the extra date marked "please check") | 94.2 % | 1 of 5 |
| Letters with every deadline exactly right | 99.3 % | 20 to 21 of 21 | 94.2 % | 15 of 21 |
| Letter date accuracy | 99.3 % | 21 of 21 | 100 % | 18 of 21 |
| Amount recall (held-out: amounts to pay or receive) | 98.8 % | 76 % to 86 % (16 to 18 of 21) | 98.2 % | 17 of 21 |
| Letter type | 137 of 137; on unseen templates 99.1 %, calibration error 0.003 | 7 of 9 (0 of 12 freedom-of-information replies); calibration error 0.67 | same model | same model |
| Legal-advice requests caught / normal questions blocked | 54 of 54 / 0 of 34 | – | 85.2 % / 0 % | – |
| Prompt-injection attempts caught | 8 of 8 | – | 8 of 8 | – |
| Translation faithfulness (judge, per language) | 0.95 to 1.0; judge accuracy 19 of 20 | – | – | – |
| Translations with one sentence per English sentence | 40 of 40 | – | – | – |
| Key points in the summary (5 hand-written letters) | 18 of 19 (19 of 19 with Medium explaining) | – | – | – |
| Retrieval recall@4 | 99.2 % | – | 99.2 % | – |
| Documents reviewed by a person | 31 ([section 8](docs/ai/evaluation.md#8-real-and-sample-letters)) | 21 ([section 9](docs/ai/evaluation.md#9-held-out-letters-30-november-2026)) | – | – |

Golden set live: full run on 1 December 2026 with `mistral-small-latest` for every task (532
calls, about 0.12 USD, 14 minutes). Results vary a little between runs: on 30 November, with
Medium explaining, 2 of 34 normal questions were blocked and the judge sorted 18 of 20
calibration pairs correctly.

**Model choice.** Six Mistral models were compared on 56 real and 5 hand-written letters
(`backend/scripts/compare_models.py`). Explanations scored blind on 25 letters (accuracy /
completeness / clarity, 1 to 5): Medium 5.00 / 4.56 / 4.88 at 0.017 USD per translated
letter, Small 4.72 / 4.80 / 4.52 at 0.0019 USD, with no wrong fact. Ministral 8B and 14B made
wrong statements and printed internal line ids in the reader's text; Large 4 always reasons and
was too slow. Small now does every task. Details: [cost model](docs/operations/cost.md).
Held-out set: 30 November 2026, 21 calls and about 0.02 USD per run.

What the held-out letters changed:

- Two parser bugs, fixed and tested: OCR amounts with a dot ("13.50 €" was read as 50.00,
  so a wrong value could be verified) and dates like "4.November 2017" (a correct deadline
  was dropped).
- "Verified" used to mean only that the number is in the quoted line. In a Jobcenter hearing,
  an amount the reader may have to pay back was shown as verified money to receive, in every
  run. Now the code also confirms the meaning, as described above; the amount is shown
  without a direction and with "please check".
- The model used to fill a missing letter date with another date from the letter (an earlier
  decision, a delivery stamp, the date of a law). Now such dates are never the letter date.
- Still open: the letter-type classifier was wrong on 14 of 21 letters with a confidence of
  0.95 or more; instalments in payment tables are often missed; the rules fallback finds
  1 of 12 deadlines on real letters.

21 letters are not enough to describe real use, and the set has no immigration or landlord
letter. Real, consented letters must be added; see [docs/ai/evaluation.md](docs/ai/evaluation.md).

## Architecture

<img src="docs/images/architecture.svg" alt="Architecture: iOS and web clients do OCR on the device and send text lines only to CloudFront; an API Lambda with FastAPI starts a Step Functions pipeline run by a worker Lambda; an LLM gateway calls the model provider; data lives in Neon PostgreSQL with row-level security and per-user encryption; Cognito for sign-in, S3 for optional photos; GitHub Actions runs lint, tests and evaluation gates and deploys with AWS CDK." width="100%">

One Python package, one database, one deploy: a modular monolith on serverless
services ([ADR-0001](docs/architecture/adr/0001-modular-monolith-on-serverless.md)).
Request flow, data model and deployment view: [docs/architecture/overview.md](docs/architecture/overview.md).

### The pipeline

<img src="docs/images/pipeline.svg" alt="Pipeline: classify with a TF-IDF and logistic regression model, extract with an LLM on pseudonymized text, verify with deterministic German parsers, retrieve dated legal passages with BM25 and embeddings, explain with an LLM that cites lines and passages, translate on demand. If the model fails, a rule-based extractor and template explanation take over." width="100%">

Each step is idempotent: it reads the encrypted state, computes, and writes it back.
Step Functions retries a failed step twice with backoff. Details: [docs/ai/pipeline.md](docs/ai/pipeline.md).

### Engineering highlights

| Area | What is built | Where |
|---|---|---|
| Privacy by design | OCR on the device; personal data replaced by placeholders before any model call; AES-256-GCM envelope encryption with a data key per user (account deletion destroys the key); 30-day retention; EU processing | [data protection](docs/security/data-protection.md), `safety/pii.py`, `crypto.py` |
| Data isolation | PostgreSQL row-level security: each reader sees only their own letters; the application role does not own the tables and cannot bypass RLS | [ADR-0004](docs/architecture/adr/0004-postgres-rls-and-in-memory-retrieval.md), 12 tests in `test_rls.py` |
| LLM gateway | One interface for Mistral, OpenAI-compatible APIs, Anthropic and Bedrock; strict JSON schemas, versioned prompts, retries, fallback models, monthly and daily budgets, a cost ledger without letter text | [ADR-0003](docs/architecture/adr/0003-llm-gateway-and-providers.md), `llm/gateway.py` |
| Evaluation as a release gate | Offline gate, fault-injection gate (injected hallucinated dates and amounts must never show as verified), live gate against the real model, all in CI | [evaluation](docs/ai/evaluation.md), `backend/evals/` |
| Classic ML | Letter-type classifier trained with scikit-learn, served without dependencies, temperature-scaled, abstains when unsure | [ADR-0007](docs/architecture/adr/0007-classifier-training-and-serving.md) |
| Retrieval | Hybrid BM25 + embeddings with reciprocal rank fusion over 27 curated, dated legal passages; every "next step" must cite one | `rag/`, `backend/corpus/` |
| Legal boundary | A guardrail separates explanation from individual legal advice (§ 2 RDG) and points to free counselling services instead | [RDG boundary](docs/legal/rdg-boundary.md), `safety/guardrail.py` |
| Abuse protection | Rate limits per user and route; letters capped at 200,000 characters; at most a quarter of the monthly model budget per day; a Cognito pre-sign-up check that refuses throwaway mailboxes and limits new accounts per hour; injection rules that see through invisible and full-width characters | [threat model](docs/security/threat-model.md), `signup.py`, `tests/test_security.py` |
| Contract-first clients | OpenAPI contract → generated TypeScript client; shared response fixtures tested by the web and Swift clients | [ADR-0008](docs/architecture/adr/0008-client-contract-fixtures.md), `contracts/` |
| Infrastructure as code | AWS CDK (Python) with cdk-nag checks; GitHub OIDC deploy role, no stored AWS keys; alarms, metrics and tracing | `infra/`, [runbook](docs/operations/runbook.md) |
| Payments | App Store transactions verified against Apple's root certificate; Stripe webhooks for the web | `billing/` |

### Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.13, FastAPI, Pydantic, psycopg 3, PostgreSQL 17 (Neon), uv, ruff, mypy --strict, pytest |
| AI | Mistral Small (EU) by default for every task, Claude / Bedrock possible; scikit-learn for training; BM25 + embeddings |
| Web | Next.js 15 static export, React 19, TypeScript, tesseract.js, pdf.js, Vitest |
| iOS | SwiftUI, VisionKit, Vision, StoreKit 2, EventKit (calendar), local notifications (reminders), XcodeGen, Swift package `LetterLensCore` |
| Cloud | AWS Lambda, Step Functions, CloudFront, S3, Cognito, SSM Parameter Store, CloudWatch, X-Ray; AWS CDK |

## Repository

| Path | Content |
|---|---|
| [backend/](backend/) | Python 3.13: FastAPI API, pipeline, LLM gateway, grounding, classifier, RAG, safety, billing, tests, evaluation suite |
| [web/](web/) | Next.js static export, TypeScript, typed API client generated from the OpenAPI contract |
| [ios/](ios/) | SwiftUI app (XcodeGen) and the `LetterLensCore` Swift package |
| [infra/](infra/) | AWS CDK (Python) with cdk-nag, GitHub OIDC deploy role |
| [contracts/](contracts/) | OpenAPI document and response fixtures shared by all clients |
| [docs/](docs/) | Architecture, ADRs, AI evaluation, security, legal boundary, operations |

## Quick start (local, no accounts needed)

Prerequisites: Docker, [uv](https://docs.astral.sh/uv/), Node.js 22.

```bash
make seed   # PostgreSQL in Docker, migrations, demo data
make api    # API on http://localhost:8000 (offline model provider)
make web    # web app on http://localhost:3000
```

Sign in as `demo-client`.
The offline provider gives rule-based results. For the real model, start the API with
`LETTERLENS_LLM_PROVIDER=mistral LETTERLENS_LLM_API_KEY=... make api`.
More: [docs/development.md](docs/development.md).

## Quality gates

```bash
make lint   # ruff, mypy --strict, eslint, tsc
make test   # 243 backend tests (with RLS isolation), 17 infra assertions, 38 web tests
make eval   # offline gate and fault-injection gate
cd ios/Packages/LetterLensCore && swift test   # 44 Swift core and API contract tests
```

## Documentation

- [Deployment guide](docs/operations/deployment.md): the manual steps for AWS, Neon, Mistral, GitHub, Apple, Stripe
- [Architecture overview](docs/architecture/overview.md) and [decision records](docs/architecture/adr/)
- [AI pipeline](docs/ai/pipeline.md) and [evaluation](docs/ai/evaluation.md)
- [Threat model](docs/security/threat-model.md) and [data protection](docs/security/data-protection.md)
- [Legal-advice boundary (RDG)](docs/legal/rdg-boundary.md)
- [Runbook](docs/operations/runbook.md) and [cost model](docs/operations/cost.md)

## Status

The product is ready for a closed pilot after the checklist in the
[deployment guide](docs/operations/deployment.md#before-real-users-checklist).
The corpus and the legal boundary need a professional review before real users.
