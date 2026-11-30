# Cost model

Target: 0 EUR per month for hosting during the pilot, plus prepaid model credit
(10 EUR lasts about 1,000 letters). The table shows the free limits and the volume
at which each service starts to cost money. A model provider with a free tier and
no card (for example Groq, US processing) is a configuration change
(`LETTERLENS_LLM_PROVIDER=openai_compat`, `LETTERLENS_LLM_BASE_URL`); see ADR-0003.

## Free limits (checked 19 November 2026)

| Service | Free limit | LetterLens use per letter | Free capacity |
|---|---|---|---|
| Step Functions Standard | 4,000 state transitions per month (always free) | about 9 transitions | about **400 letters per month**; this is the first limit |
| Lambda | 1 M requests and 400,000 GB-seconds per month (always free) | about 12 invocations, 15 GB-s | far above 400 letters |
| CloudFront | 1 TB and 10 M requests per month (always free) | a few requests | far above |
| Cognito Lite | free up to the free-tier MAU limit | — | pilot scale |
| S3 | very small storage (only consented images) | 0 to 3 MB | cents at most |
| SSM Parameter Store | standard parameters free | — | — |
| CloudWatch | 5 GB logs, 10 custom metrics, 10 alarms | small JSON lines; 10 metrics; 6 alarms | inside |
| Neon free plan | 1 GB storage, 100 compute hours per month, scale to zero | a few KB per letter | about 100,000 letters of storage |
| Mistral API | prepaid credit, minimum 10 EUR (no free API tier without credit since 2026) | 2 to 4 model calls, about 0.007 to 0.012 USD | about 1,000 letters per 10 EUR |

AWS free-plan accounts created after 15 July 2025 also get credits for the first
months. The design does not depend on them.

## Unit economics at scale (list prices)

The cost ledger records the list price of each call, also on free tiers.

Mistral list prices, checked 30 November 2026 (`backend/src/letterlens/llm/pricing.py`):
`mistral-small-latest` (Small 4, `mistral-small-2603`) 0.15 / 0.60 USD and
`mistral-medium-latest` (Medium 3.5, `mistral-medium-2604`) 1.50 / 7.50 USD per million
input / output tokens. Until 30 November the table had 0.10 / 0.30 and 0.40 / 2.00; the
aliases had moved to newer models, so the ledger showed about a quarter of the real cost.

Tokens per letter, measured on 30 November 2026 with the live model (three letters):

| Call | Model | Input / output tokens | Cost |
|---|---|---|---|
| extraction | `mistral-small` | about 830 / 370 | about 0.0003 USD |
| English explanation | `mistral-medium` | about 1,940 / 460 | about 0.0064 USD |
| translation into the reader's language | `mistral-medium` | about 590 / 520 | about 0.0048 USD |

A letter in English costs about 0.007 USD; a letter in another language about 0.012 USD.
Each question adds a guard call (`mistral-small`) and an answer (`mistral-medium`). With
Claude Opus 5.5 ($4 / $20 per million tokens) the same tokens cost about 0.04 USD per letter.

Development and evaluation cost more than readers do. A full live evaluation (532 calls)
costs about 0.40 USD; the extraction suite alone (137 calls, `mistral-small`) about 0.05 USD.
The Mistral console showed 6,650 requests and 4.07 EUR for 27 to 30 November 2026, almost all
of them evaluation runs.

| Volume | AWS + Neon | Model (Mistral list price) |
|---|---|---|
| 300 letters per month | 0 EUR | about 4 USD |
| 3,000 letters per month | about 1 EUR (27,000 transitions, of which 23,000 over the free limit, at 0.025 USD per 1,000) | about 36 USD |
| 30,000 letters per month | about 15 EUR, plus Neon Launch plan | about 360 USD |

Switch to Step Functions Express workflows above about 2,000 letters per month
(priced per request and duration, not per transition).

## Controls

- AWS Budget: e-mail at 50 % and 100 % of 1 USD actual spend and at 100 % forecast.
- Gateway: monthly model budget (`monthlyLlmBudgetUsd`) and daily tokens per user.
- Alarm `LlmSpendDaily`.
- Quotas: 3 letters per month on the free plan.
