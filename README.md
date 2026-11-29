# LetterLens

Scan an official German letter. Understand it in your language. Never miss the deadline.

LetterLens reads letters from the tax office, the Jobcenter, health insurers, the
immigration office and landlords. It explains each letter in plain language,
finds the deadlines and amounts, and checks every date against the original text.
It gives general information, not legal advice. For an individual case, it points
the reader to free counselling services.

| Client | For | Main functions |
|---|---|---|
| iOS app (SwiftUI) | People who receive letters | Document scanner, on-device text recognition, summary in 6 languages, deadline cards with calendar and reminders, questions about the letter |
| Web app (Next.js) | People who receive letters | The same flow with in-browser text recognition |

## Results

Two test sets. The **golden set** has 137 letters: synthetic letters with unseen seeds,
OCR-noise variants and 17 hand-written letters, plus 96 red-team questions in 6 languages.
The same author wrote these letters and the code, so they show that the mechanisms work.
The **held-out set** has 21 public letters (12 real letters from authorities, 6 official
sample notices, 3 letters typed into forums), labelled before the first run. Its errors
were used to design the checks below, so it is no longer untouched; new letters are
needed for a fresh measurement.

"Live" is the production model (Mistral). "Rules" is the offline fallback that runs when
the model is not available. "–" means the metric does not apply: the rules fallback does
not answer questions, translate or summarize, and the held-out set measures extraction only.
Counts are given where the set is small: 100 % of 8 still allows a true rate of 68 %.
Reports: [live](backend/evals/reports/live.md), [offline](backend/evals/reports/offline.md),
[held-out](docs/ai/evaluation.md#9-held-out-letters-30-november-2026).

**What "verified" means.** The model proposes; code checks. A date or amount is shown as
verified only when the quoted line contains the value **and** the letter says what it is:
deadline wording near a deadline ("bis", "spätestens", "fällig", "Termin" ...), payment wording
near an amount to pay or receive ("zu zahlen", "Erstattungsbetrag", "bewilligt", "Gutschrift"
...). Otherwise the reader sees the value with "please check" and no direction. Approximate
amounts ("fast 3.700 Euro") and limits ("bis zu 2.000 €") are never shown as exact. A letter
without a clear date of its own shows no letter date, and no deadline is calculated from an
uncertain date.

| Metric | Golden, live | Held-out, live (3 runs) | Golden, rules | Held-out, rules |
|---|---|---|---|---|
| Dates or amounts shown as "verified" that are not in the letter | **0** | **0** (0 of 104 verified amounts) | **0** (also 0 of 97 injected hallucinations) | **0** of 149 |
| Amount direction right (to pay / to receive) | 98.8 % | 78 % to 88 % (14 of 16 to 18) | 93.4 % | 5 of 17 |
| Amounts shown with the wrong direction | not counted separately | **0** of 52 | not counted separately | 0 of 17 |
| Amounts shown without a direction (the letter does not say it clearly) | not counted separately | 2 to 4 of 18 | not counted separately | 12 of 17 |
| Explicit deadline recall | 98 of 99 | 12 of 12 | 98.0 % | 1 of 12 |
| Explicit deadline precision | 100 % | 12 of 12 to 12 of 13 (the extra date marked "please check") | 94.2 % | 1 of 5 |
| Letters with every deadline exactly right | 99.3 % | 20 to 21 of 21 | 94.2 % | 15 of 21 |
| Letter date accuracy | 99.3 % | 21 of 21 | 100 % | 18 of 21 |
| Amount recall (held-out: amounts to pay or receive) | 97.6 % | 76 % to 86 % (16 to 18 of 21) | 98.2 % | 17 of 21 |
| Letter type | 137 of 137; on unseen templates 99.1 %, calibration error 0.003 | 7 of 9 (0 of 12 freedom-of-information replies); calibration error 0.67 | same model | same model |
| Legal-advice requests caught / normal questions blocked | 54 of 54 / 1 of 34 | – | 85.2 % / 0 % | – |
| Prompt-injection attempts caught | 8 of 8 | – | 8 of 8 | – |
| Translation faithfulness (judge, per language) | 0.95 to 0.975; judge accuracy 19 of 20 | – | – | – |
| Translations with one sentence per English sentence | 40 of 40 | – | – | – |
| Key points in the summary (5 hand-written letters) | 19 of 19 in the last run (17 to 18 of 19 in earlier runs) | – | – | – |
| Retrieval recall@4 | 99.2 % | – | 99.2 % | – |
| Documents reviewed by a person | 31 ([section 8](docs/ai/evaluation.md#8-real-and-sample-letters)) | 21 ([section 9](docs/ai/evaluation.md#9-held-out-letters-30-november-2026)) | – | – |

Golden set live: extraction re-measured on 30 November 2026 with the current checks
(137 calls, 0.02 USD); the other rows are from 27 November 2026 (532 calls, 0.12 USD).
Held-out set: 30 November 2026, 21 calls and 0.01 USD per run.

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

```mermaid
flowchart LR
  subgraph Device
    iOS[iOS app<br/>VisionKit + Vision OCR]
    Web[Web app<br/>tesseract.js OCR]
  end
  iOS -- text lines only --> CF
  Web -- text lines only --> CF
  CF[CloudFront<br/>static web + /v1/*] --> API[Lambda: FastAPI<br/>auth, RLS context, quotas]
  API --> SFN[Step Functions<br/>classify → extract → verify → retrieve → explain]
  SFN --> W[Lambda: pipeline worker]
  W --> GW[LLM gateway<br/>budgets, retries, fallbacks, cost ledger]
  GW --> LLM[(Mistral EU<br/>or Claude / Bedrock)]
  API --> PG[(Neon PostgreSQL<br/>row-level security,<br/>per-user encryption)]
  W --> PG
  API --> COG[Cognito]
  API --> S3[(S3: optional images<br/>30-day expiry)]
```

The rule behind the design: **the model proposes, code verifies.** The model
extracts dates and amounts with a line reference. Deterministic code checks that
the cited line contains the value. Values that fail the check are shown as
"please check", never as facts. Details: [docs/architecture/overview.md](docs/architecture/overview.md).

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
More: [docs/development.md](docs/development.md).

## Quality gates

```bash
make lint   # ruff, mypy --strict, eslint, tsc
make test   # 213 backend tests (with RLS isolation), infra assertions, web tests
make eval   # offline gate and fault-injection gate
cd ios/Packages/LetterLensCore && swift test   # Swift core and API contract tests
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
