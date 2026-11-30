# ADR-0002: Free-tier platform and its trade-offs

Status: accepted · Date: 2026-11-16

## Context

The platform must cost 0 EUR per month at pilot volume. The reference platform
(Fargate, Aurora Serverless v2, WAF, KMS customer keys, Secrets Manager, NAT
gateway) costs a few hundred euros per month before model usage.

## Decision

| Reference choice | Free choice | What we give up |
|---|---|---|
| Fargate + ALB | Lambda function URL behind CloudFront | Long-lived connections; cold starts |
| API Gateway | Function URL + secret origin header set by CloudFront | Usage plans, request validation at the edge |
| Aurora Serverless v2 | Neon PostgreSQL free plan (Frankfurt) | AWS-native backups and IAM auth; 1 GB storage |
| AWS WAF | Rate limits and quotas in the API (PostgreSQL counters) | Edge filtering of bad traffic |
| KMS customer-managed keys | Application envelope encryption, KEK in SSM SecureString | Hardware-backed key, key-use audit in CloudTrail |
| Secrets Manager | SSM Parameter Store standard parameters | Automatic rotation |
| CloudWatch custom dashboards | Cost ledger table + `/v1/admin/costs`, 10 EMF metrics | Dashboards |
| NAT gateway, VPC | Lambda outside a VPC | Private networking to the database (TLS is used) |

Every paid feature has an upgrade path that does not change the application code
(environment settings or one CDK construct).

## Consequences

- The monthly cost is 0 EUR until the free limits (see [cost.md](../../operations/cost.md)).
- Neon is a sub-processor outside AWS. Data stays in Frankfurt. The privacy policy names it.
- Without WAF, a large attack can use the free Lambda and CloudFront quotas. The API rejects unauthenticated requests early, and the budget alarm reports the cost.
- Without WAF, sign-up has no per-IP limit. A free Cognito pre-sign-up trigger (`letterlens.signup`, added 2026-11-30) refuses throwaway mailboxes and limits new accounts per hour for the whole pool (`LETTERLENS_SIGNUPS_PER_HOUR`, default 20), and the gateway allows at most a quarter of the monthly model budget per day. During a sign-up flood, real people wait too. WAF on the user pool (about 6 USD per month) would block per IP instead.
- The API can be capped at a number of parallel instances (`apiReservedConcurrency` in `cdk.json`). AWS requires 10 unreserved instances, so the cap needs an account limit above the new-account default of 10 (runbook).
- cdk-nag findings for these choices are suppressed with the reasons in `infra/app.py`.
