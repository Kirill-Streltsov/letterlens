# API reference

The full contract is `contracts/openapi.json`. Locally, the interactive
documentation is at <http://localhost:8000/docs>. All routes start with `/v1`
and need `Authorization: Bearer <Cognito access token>`.

## Routes

| Method and path | Purpose |
|---|---|
| `GET /me`, `PATCH /me`, `DELETE /me`, `GET /me/export` | Profile, plan and usage; delete the account (crypto-shredding); export all data |
| `GET /languages` | Output languages and their status |
| `POST /letters` | Submit OCR lines. Header `Idempotency-Key` recommended. Returns 202. |
| `GET /letters`, `GET /letters/{id}?lang=` | List; letter with lines, facts and explanation |
| `POST /letters/{id}/explanations` | Explain in another language (asynchronous) |
| `PATCH /letters/{id}`, `DELETE /letters/{id}` | Retention period; delete |
| `POST /letters/{id}/images` | Pre-signed S3 uploads, with consent |
| `POST /letters/{id}/questions` | Question about the letter, with the legal-advice guardrail |
| `POST /invites/redeem` | Join an employer with an invite code (Plus paid by the employer) |
| `POST /billing/checkout`, `POST /billing/stripe/webhook` | Stripe |
| `POST /billing/appstore/transactions`, `POST /billing/appstore/notifications` | App Store |
| `GET /admin/costs`, `GET /admin/letters/{id}/cost` | Cost ledger |

