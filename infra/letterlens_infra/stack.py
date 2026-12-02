"""LetterLens on AWS, sized for the always-free tier (ADR-0002).

Request path:  client -> CloudFront -> (static web: S3) | (/v1/*: Lambda function URL -> FastAPI)
Async path:    API -> Step Functions (Standard) -> worker Lambda, one invocation per pipeline step
Data:          Neon PostgreSQL (outside AWS, EU region) with RLS; S3 for optional letter images
Secrets:       SSM Parameter Store SecureString (free), loaded at cold start
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aws_cdk import (
    Aws,
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
)
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3_deployment as s3deploy
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subs
from aws_cdk import aws_ssm as ssm
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct

ROOT = Path(__file__).resolve().parents[2]
LAMBDA_DIR = ROOT / "infra" / "build" / "lambda"
WEB_DIR = ROOT / "web" / "out"
PIPELINE_STEPS = ("classify", "extract", "verify", "retrieve")


def content_security_policy(region: str) -> str:
    """The web app's CSP.

    A CSP host may have a wildcard only as its leftmost label ("https://*.example.com"). Browsers
    drop a source such as "https://cognito-idp.*.amazonaws.com" as invalid and then block the
    request, so the Cognito and S3 hosts name the region explicitly.
    """
    return (
        "default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' blob: "
        "https://cdn.jsdelivr.net; worker-src 'self' blob:; "
        f"connect-src 'self' https://*.amazoncognito.com https://cognito-idp.{region}.amazonaws.com "
        f"https://*.s3.amazonaws.com https://*.s3.{region}.amazonaws.com https://cdn.jsdelivr.net "
        "https://tessdata.projectnaptha.com; "
        "img-src 'self' data: blob: https://*.amazonaws.com; style-src 'self' 'unsafe-inline'; "
        "font-src 'self' data:; frame-ancestors 'none'"
    )


class LetterLensStack(Stack):
    def __init__(
        self, scope: Construct, construct_id: str, *, stage: str, config: dict[str, Any], **kwargs: Any
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        prod = stage == "prod"
        removal = RemovalPolicy.RETAIN if prod else RemovalPolicy.DESTROY
        ssm_prefix = f"/letterlens/{stage}/"
        origin_secret: str = config["originVerifySecret"]

        # ------------------------------------------------------------------
        # Storage
        # ------------------------------------------------------------------
        # A deterministic name lets functions and policies refer to the bucket without a
        # CloudFormation reference; that breaks the cycle bucket CORS -> CloudFront -> API -> bucket.
        letters_bucket_name = f"letterlens-{stage}-letters-{Aws.ACCOUNT_ID}-{Aws.REGION}"
        letters_bucket_arn = f"arn:aws:s3:::{letters_bucket_name}"
        letters_bucket = s3.Bucket(
            self,
            "LettersBucket",
            bucket_name=letters_bucket_name,
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            removal_policy=removal,
            auto_delete_objects=not prod,
            lifecycle_rules=[
                # Images are deleted together with their letter; this rule is the backstop.
                s3.LifecycleRule(
                    prefix="letters/", expiration=Duration.days(config["retentionBackstopDays"])
                ),
                s3.LifecycleRule(abort_incomplete_multipart_upload_after=Duration.days(1)),
            ],
        )
        web_bucket = s3.Bucket(
            self,
            "WebBucket",
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        # ------------------------------------------------------------------
        # Identity
        # ------------------------------------------------------------------
        user_pool = cognito.UserPool(
            self,
            "Users",
            user_pool_name=f"letterlens-{stage}",
            feature_plan=cognito.FeaturePlan.LITE,
            self_sign_up_enabled=True,
            sign_in_aliases=cognito.SignInAliases(email=True),
            auto_verify=cognito.AutoVerifiedAttrs(email=True),
            # NIST SP 800-63B: length, not composition rules (see cdk-nag COG1 suppression).
            password_policy=cognito.PasswordPolicy(
                min_length=10, require_symbols=False, require_uppercase=False, require_digits=True
            ),
            mfa=cognito.Mfa.OPTIONAL,
            mfa_second_factor=cognito.MfaSecondFactor(otp=True, sms=False),
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY,
            deletion_protection=prod,
            removal_policy=removal,
        )
        domain = user_pool.add_domain(
            "Domain", cognito_domain=cognito.CognitoDomainOptions(domain_prefix=config["cognitoDomainPrefix"])
        )
        cognito.CfnUserPoolGroup(
            self, "Groupplatform_admin", user_pool_id=user_pool.user_pool_id, group_name="platform_admin"
        )

        # ------------------------------------------------------------------
        # Compute
        # ------------------------------------------------------------------
        common_env = {
            "LETTERLENS_ENV": "prod" if prod else "dev",
            "LETTERLENS_AUTH_MODE": "cognito",
            "LETTERLENS_COGNITO_REGION": Aws.REGION,
            "LETTERLENS_COGNITO_USER_POOL_ID": user_pool.user_pool_id,
            "LETTERLENS_LETTERS_BUCKET": letters_bucket_name,
            "LETTERLENS_AWS_REGION": Aws.REGION,
            "LETTERLENS_SSM_PREFIX": ssm_prefix,
            "LETTERLENS_LLM_PROVIDER": config["llmProvider"],
            "LETTERLENS_LLM_MODEL_EXTRACT": config["llmModelExtract"],
            "LETTERLENS_LLM_MODEL_EXPLAIN": config["llmModelExplain"],
            "LETTERLENS_LLM_MODEL_GUARD": config["llmModelGuard"],
            "LETTERLENS_MONTHLY_LLM_BUDGET_USD": str(config["monthlyLlmBudgetUsd"]),
            "LETTERLENS_DEFAULT_RETENTION_DAYS": "30",
            # Production also accepts Sandbox transactions, for App Review and TestFlight.
            "LETTERLENS_APPSTORE_ENVIRONMENT": "Production" if prod else "Sandbox",
            "POWERTOOLS_SERVICE_NAME": "letterlens",
        }
        code = lambda_.Code.from_asset(str(LAMBDA_DIR))

        def function(
            name: str,
            handler: str,
            memory: int,
            timeout: Duration,
            env: dict[str, str],
            reserved_concurrency: int | None = None,
        ) -> lambda_.Function:
            log_group = logs.LogGroup(
                self,
                f"{name}Logs",
                retention=logs.RetentionDays.TWO_WEEKS,
                removal_policy=RemovalPolicy.DESTROY,
            )
            fn = lambda_.Function(
                self,
                name,
                runtime=lambda_.Runtime.PYTHON_3_13,
                architecture=lambda_.Architecture.ARM_64,
                handler=handler,
                code=code,
                memory_size=memory,
                timeout=timeout,
                environment={**common_env, **env},
                reserved_concurrent_executions=reserved_concurrency,
                tracing=lambda_.Tracing.ACTIVE,
                log_group=log_group,
            )
            fn.add_to_role_policy(
                iam.PolicyStatement(
                    actions=["ssm:GetParametersByPath"],
                    # GetParametersByPath is authorized against the path as requested, with the
                    # trailing slash ("parameter/letterlens/prod/"); list both spellings.
                    resources=[
                        f"arn:aws:ssm:{Aws.REGION}:{Aws.ACCOUNT_ID}:parameter{ssm_prefix.rstrip('/')}",
                        f"arn:aws:ssm:{Aws.REGION}:{Aws.ACCOUNT_ID}:parameter{ssm_prefix}",
                    ],
                )
            )
            fn.add_to_role_policy(
                iam.PolicyStatement(
                    actions=["kms:Decrypt"],
                    resources=[f"arn:aws:kms:{Aws.REGION}:{Aws.ACCOUNT_ID}:alias/aws/ssm"],
                    conditions={"StringEquals": {"kms:ViaService": f"ssm.{Aws.REGION}.amazonaws.com"}},
                )
            )
            if config["llmProvider"] == "bedrock":
                fn.add_to_role_policy(
                    iam.PolicyStatement(
                        actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                        resources=["*"],
                    )
                )
            return fn

        worker = function("Worker", "letterlens.handlers.worker", 512, Duration.seconds(120), {})
        status = function("Status", "letterlens.handlers.status", 256, Duration.seconds(30), {})
        retention = function("Retention", "letterlens.handlers.retention", 256, Duration.minutes(5), {})
        retention.add_to_role_policy(
            iam.PolicyStatement(actions=["s3:DeleteObject"], resources=[f"{letters_bucket_arn}/letters/*"])
        )
        # Cognito calls this before it creates an account: no throwaway mailboxes, and a limit on new
        # accounts per hour for the whole pool (letterlens.signup). Cognito waits at most 5 seconds.
        # The pool depends on the function, so the function must not reference the pool (its id).
        sign_up_guard = function(
            "SignUpGuard",
            "letterlens.handlers.pre_sign_up",
            # More memory is more CPU: the cold start (imports, SSM, database) must fit in 5 seconds.
            1024,
            Duration.seconds(5),
            {"LETTERLENS_COGNITO_USER_POOL_ID": ""},
        )
        user_pool.add_trigger(cognito.UserPoolOperation.PRE_SIGN_UP, sign_up_guard)

        # ------------------------------------------------------------------
        # Pipeline (Step Functions, Standard: 4,000 free state transitions per month)
        # ------------------------------------------------------------------
        def step(name: str, result_path: str | None = None) -> tasks.LambdaInvoke:
            task = tasks.LambdaInvoke(
                self,
                name.capitalize(),
                lambda_function=worker,
                payload=sfn.TaskInput.from_object(
                    {
                        "step": name,
                        "letter_id": sfn.JsonPath.string_at("$.letter_id"),
                        "language": sfn.JsonPath.string_at("$.language"),
                    }
                ),
                payload_response_only=True,
                result_path=result_path or sfn.JsonPath.DISCARD,
                retry_on_service_exceptions=True,
            )
            task.add_retry(
                errors=["States.TaskFailed", "States.Timeout"],
                max_attempts=2,
                interval=Duration.seconds(3),
                backoff_rate=2.0,
            )
            return task

        mark_failed = tasks.LambdaInvoke(
            self,
            "MarkFailed",
            lambda_function=status,
            payload=sfn.TaskInput.from_object(
                {
                    "letter_id": sfn.JsonPath.string_at("$.letter_id"),
                    "failed": True,
                    "error": sfn.JsonPath.string_at("$.error.Error"),
                }
            ),
            payload_response_only=True,
        ).next(sfn.Fail(self, "PipelineFailed"))
        mark_ready = tasks.LambdaInvoke(
            self,
            "MarkReady",
            lambda_function=status,
            payload=sfn.TaskInput.from_object(
                {
                    "letter_id": sfn.JsonPath.string_at("$.letter_id"),
                    "degraded": sfn.JsonPath.string_at("$.result.degraded"),
                }
            ),
            payload_response_only=True,
        )
        full = [step(s) for s in PIPELINE_STEPS]
        explain_task = step("explain", "$.result")
        for task in [*full, explain_task]:
            task.add_catch(mark_failed, result_path="$.error")
        chain: sfn.IChainable = full[0]
        for task in full[1:]:
            chain = chain.next(task)  # type: ignore[attr-defined]
        chain.next(explain_task)  # type: ignore[attr-defined]
        explain_task.next(mark_ready)
        definition = (
            sfn.Choice(self, "Mode")
            .when(sfn.Condition.string_equals("$.mode", "explain"), explain_task)
            .otherwise(full[0])
        )

        state_machine = sfn.StateMachine(
            self,
            "Pipeline",
            definition_body=sfn.DefinitionBody.from_chainable(definition),
            state_machine_type=sfn.StateMachineType.STANDARD,
            timeout=Duration.minutes(15),
            tracing_enabled=True,
            logs=sfn.LogOptions(
                destination=logs.LogGroup(
                    self,
                    "PipelineLogs",
                    retention=logs.RetentionDays.TWO_WEEKS,
                    removal_policy=RemovalPolicy.DESTROY,
                ),
                level=sfn.LogLevel.ERROR,
            ),
        )

        # A cap on parallel API instances, so a flood of requests cannot take every instance the
        # account allows (the pipeline and sign-up need some) or run up cost. AWS requires 10
        # unreserved instances, so it needs an account limit above 10 (docs/operations/runbook.md).
        api_reserved: int | None = config.get("apiReservedConcurrency")
        api = function(
            "Api",
            "letterlens.handlers.api",
            512,
            Duration.seconds(29),
            {
                "LETTERLENS_PIPELINE_RUNNER": "stepfunctions",
                "LETTERLENS_STATE_MACHINE_ARN": state_machine.state_machine_arn,
                "LETTERLENS_ORIGIN_VERIFY_SECRET": origin_secret,
            },
            reserved_concurrency=api_reserved,
        )
        state_machine.grant_start_execution(api)
        api.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
                resources=[f"{letters_bucket_arn}/letters/*"],
            )
        )
        # Account deletion also removes the sign-in account (email, password hash).
        api.add_to_role_policy(
            iam.PolicyStatement(actions=["cognito-idp:AdminDeleteUser"], resources=[user_pool.user_pool_arn])
        )
        api_url = api.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        events.Rule(
            self,
            "DailyRetention",
            schedule=events.Schedule.cron(hour="3", minute="15"),
            targets=[targets.LambdaFunction(retention)],
        )

        # ------------------------------------------------------------------
        # Edge: one origin for web and API, so no CORS in production
        # ------------------------------------------------------------------
        rewrite = cloudfront.Function(
            self,
            "IndexRewrite",
            runtime=cloudfront.FunctionRuntime.JS_2_0,
            code=cloudfront.FunctionCode.from_inline(
                "function handler(event) {"
                "  var r = event.request;"
                "  if (r.uri.endsWith('/')) { r.uri += 'index.html'; }"
                "  else if (!r.uri.includes('.')) { r.uri += '/index.html'; }"
                "  return r; }"
            ),
        )
        security_headers = cloudfront.ResponseHeadersPolicy(
            self,
            "SecurityHeaders",
            security_headers_behavior=cloudfront.ResponseSecurityHeadersBehavior(
                strict_transport_security=cloudfront.ResponseHeadersStrictTransportSecurity(
                    access_control_max_age=Duration.days(730), include_subdomains=True, override=True
                ),
                content_type_options=cloudfront.ResponseHeadersContentTypeOptions(override=True),
                frame_options=cloudfront.ResponseHeadersFrameOptions(
                    frame_option=cloudfront.HeadersFrameOption.DENY, override=True
                ),
                referrer_policy=cloudfront.ResponseHeadersReferrerPolicy(
                    referrer_policy=cloudfront.HeadersReferrerPolicy.NO_REFERRER, override=True
                ),
                content_security_policy=cloudfront.ResponseHeadersContentSecurityPolicy(
                    content_security_policy=content_security_policy(self.region),
                    override=True,
                ),
            ),
        )
        # Optional own domain (docs/operations/custom-domain.md). CloudFront needs the certificate in
        # us-east-1; it is requested once with the CLI and its ARN goes into cdk.json.
        domain_names: list[str] = list(config.get("domainNames") or [])
        certificate_arn: str = config.get("certificateArn") or ""
        if bool(domain_names) != bool(certificate_arn):
            raise ValueError("domainNames and certificateArn must be set together")
        distribution = cloudfront.Distribution(
            self,
            "Edge",
            comment=f"LetterLens {stage}",
            domain_names=domain_names or None,
            certificate=acm.Certificate.from_certificate_arn(self, "SiteCertificate", certificate_arn)
            if certificate_arn
            else None,
            minimum_protocol_version=cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021
            if certificate_arn
            else None,
            price_class=cloudfront.PriceClass.PRICE_CLASS_100,
            http_version=cloudfront.HttpVersion.HTTP2_AND_3,
            default_root_object="index.html",
            default_behavior=cloudfront.BehaviorOptions(
                # LIST lets S3 answer 404 (not 403 "AccessDenied") for a missing page such as
                # /admin, so the site's 404 page is shown. Listing itself is not reachable: the
                # rewrite function turns "/" into "/index.html" and query strings are not forwarded.
                origin=origins.S3BucketOrigin.with_origin_access_control(
                    web_bucket,
                    origin_access_levels=[cloudfront.AccessLevel.READ, cloudfront.AccessLevel.LIST],
                ),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                response_headers_policy=security_headers,
                function_associations=[
                    cloudfront.FunctionAssociation(
                        function=rewrite, event_type=cloudfront.FunctionEventType.VIEWER_REQUEST
                    )
                ],
            ),
            additional_behaviors={
                path: cloudfront.BehaviorOptions(
                    origin=origins.FunctionUrlOrigin(
                        api_url, custom_headers={"X-Origin-Verify": origin_secret}
                    ),
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                    cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
                )
                for path in ("/v1/*", "/health")
            },
            error_responses=[
                cloudfront.ErrorResponse(
                    http_status=404, response_http_status=404, response_page_path="/404.html"
                )
            ],
        )
        default_url = f"https://{distribution.distribution_domain_name}"
        site_url = f"https://{domain_names[0]}" if domain_names else default_url
        letters_bucket.add_cors_rule(
            allowed_methods=[s3.HttpMethods.POST, s3.HttpMethods.GET],
            allowed_origins=list(dict.fromkeys([site_url, default_url, "http://localhost:3000"])),
            allowed_headers=["*"],
            max_age=3000,
        )

        web_client = user_pool.add_client(
            "WebClient",
            generate_secret=False,
            prevent_user_existence_errors=True,
            access_token_validity=Duration.hours(1),
            id_token_validity=Duration.hours(1),
            refresh_token_validity=Duration.days(30),
            # The web app draws its own sign-in screens and calls the user-pool API directly
            # (ADR-0009). The password goes over TLS to Cognito only. No hosted UI, no OAuth.
            auth_flows=cognito.AuthFlow(user_password=True),
            disable_o_auth=True,
            enable_token_revocation=True,
        )
        # The iOS app draws its own sign-in screens too (ADR-0009), with the same API as the web.
        ios_client = user_pool.add_client(
            "IosClient",
            generate_secret=False,
            prevent_user_existence_errors=True,
            access_token_validity=Duration.hours(1),
            id_token_validity=Duration.hours(1),
            refresh_token_validity=Duration.days(60),
            auth_flows=cognito.AuthFlow(user_password=True),
            disable_o_auth=True,
            enable_token_revocation=True,
        )

        # Values the Lambda functions read at runtime. They live in SSM (not in
        # environment variables) because the clients depend on the distribution,
        # which depends on the API function: a direct reference would be a cycle.
        ssm.StringParameter(
            self,
            "ClientIdsParam",
            parameter_name=f"{ssm_prefix}cognito_client_ids",
            string_value=f'["{web_client.user_pool_client_id}","{ios_client.user_pool_client_id}"]',
        )
        ssm.StringParameter(
            self, "WebUrlParam", parameter_name=f"{ssm_prefix}public_web_url", string_value=site_url
        )

        # Web app: static export + runtime config.
        sources = [
            s3deploy.Source.json_data(
                "config.json",
                {
                    "apiBase": "",
                    "region": Aws.REGION,
                    "userPoolId": user_pool.user_pool_id,
                    "clientId": web_client.user_pool_client_id,
                    "authDomain": f"{domain.domain_name}.auth.{Aws.REGION}.amazoncognito.com",
                    "stage": stage,
                },
            )
        ]
        if WEB_DIR.is_dir():
            sources.insert(0, s3deploy.Source.asset(str(WEB_DIR)))
        s3deploy.BucketDeployment(
            self,
            "DeployWeb",
            destination_bucket=web_bucket,
            sources=sources,
            distribution=distribution,
            distribution_paths=["/*"],
            memory_limit=512,
        )

        # ------------------------------------------------------------------
        # Operations: alarms and budget (CloudWatch free tier: 10 alarms)
        # ------------------------------------------------------------------
        topic = sns.Topic(self, "Alarms", enforce_ssl=True)
        if config.get("alarmEmail"):
            topic.add_subscription(subs.EmailSubscription(config["alarmEmail"]))
        action = cw_actions.SnsAction(topic)

        def alarm(name: str, metric: cw.IMetric, threshold: float, periods: int = 1) -> None:
            a = cw.Alarm(
                self,
                name,
                metric=metric,
                threshold=threshold,
                evaluation_periods=periods,
                treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
                comparison_operator=cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            )
            a.add_alarm_action(action)

        alarm("ApiErrors", api.metric_errors(period=Duration.minutes(5)), 5)
        alarm("ApiLatencyP95", api.metric_duration(period=Duration.minutes(5), statistic="p95"), 10_000, 3)
        alarm("WorkerErrors", worker.metric_errors(period=Duration.minutes(5)), 3)
        alarm("PipelineFailures", state_machine.metric_failed(period=Duration.minutes(15)), 1)
        alarm(
            "LlmSpendDaily",
            cw.Metric(
                namespace="LetterLens",
                metric_name="LLMListPriceUSD",
                dimensions_map={"Service": "letterlens"},
                statistic="Sum",
                period=Duration.days(1),
            ),
            config["dailyLlmAlarmUsd"],
        )
        alarm(
            "GuardrailSpike",
            cw.Metric(
                namespace="LetterLens",
                metric_name="GuardrailBlocked",
                dimensions_map={"Service": "letterlens"},
                statistic="Sum",
                period=Duration.hours(1),
            ),
            50,
        )

        if config.get("alarmEmail"):
            budgets.CfnBudget(
                self,
                "MonthlyBudget",
                budget=budgets.CfnBudget.BudgetDataProperty(
                    budget_type="COST",
                    time_unit="MONTHLY",
                    budget_limit=budgets.CfnBudget.SpendProperty(
                        amount=float(config["awsBudgetUsd"]), unit="USD"
                    ),
                ),
                notifications_with_subscribers=[
                    budgets.CfnBudget.NotificationWithSubscribersProperty(
                        notification=budgets.CfnBudget.NotificationProperty(
                            notification_type=kind,
                            comparison_operator="GREATER_THAN",
                            threshold=pct,
                            threshold_type="PERCENTAGE",
                        ),
                        subscribers=[
                            budgets.CfnBudget.SubscriberProperty(
                                subscription_type="EMAIL", address=config["alarmEmail"]
                            )
                        ],
                    )
                    for kind, pct in (("ACTUAL", 50), ("ACTUAL", 100), ("FORECASTED", 100))
                ],
            )

        CfnOutput(self, "SiteUrl", value=site_url)
        # DNS target for an own domain: CNAME www (and the apex via ALIAS or CNAME flattening) to this name.
        CfnOutput(self, "CloudFrontDomain", value=distribution.distribution_domain_name)
        CfnOutput(self, "ApiFunctionName", value=api.function_name)
        CfnOutput(self, "UserPoolId", value=user_pool.user_pool_id)
        CfnOutput(self, "WebClientId", value=web_client.user_pool_client_id)
        CfnOutput(self, "IosClientId", value=ios_client.user_pool_client_id)
        CfnOutput(self, "AuthDomain", value=f"{domain.domain_name}.auth.{Aws.REGION}.amazoncognito.com")
        CfnOutput(self, "StateMachineArn", value=state_machine.state_machine_arn)
        CfnOutput(self, "SsmPrefix", value=ssm_prefix)
        self.distribution = distribution
