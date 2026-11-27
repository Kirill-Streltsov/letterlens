# Threat model

Method: STRIDE per trust boundary. Each threat has a mitigation and, where possible,
an automated test. Review this document when an interface or a processor changes.

## 1. Assets

| Asset | Sensitivity |
|---|---|
| Letter text and results | Very high: tax, health, residence, debts |
| Data keys (KEK in SSM, wrapped DEKs in the database) | Critical: they protect all of the above |
| Account data (token subject, plan, display name) | Medium |
| Cost ledger and audit log | Low (no content) |

## 2. Trust boundaries

1. Device → CloudFront → API (internet)
2. API / worker → Neon PostgreSQL (internet, TLS)
3. Worker → model provider (internet, TLS)
4. Letter content → model (untrusted text inside the prompt)

## 3. Threats

| Id | Threat (STRIDE) | Mitigation | Evidence |
|---|---|---|---|
| T1 | A user reads another user's letter (I) | RLS on every table; the API sets the user per transaction; the app role cannot bypass RLS; ids are random UUIDs; foreign rows return 404 | `tests/test_rls.py`, `tests/test_api.py::test_other_users_get_404` |

## 4. Residual risks

- No WAF (ADR-0002). A large bot attack can use the free quotas. Response: the runbook alarm procedure; WAF is a one-construct upgrade.
- Names are found in the address block and in greetings, then replaced everywhere. A name that appears only elsewhere (for example a family member in the body text) is not detected. The provider is EU-based and has training turned off.
- The KEK is an SSM parameter, not a hardware key. Upgrade path: KMS customer-managed keys.
- An external penetration test has not been done. Do it before scaling beyond the pilot.
