# Step 10 — Deploy (AWS Lambda zip package, GitHub Actions on tag)

Design references: ADR-006 (webhook on a scale-to-zero host, Neon Postgres — amended, see below) and ADR-010
(deploy triggered by a git tag rather than every push to main).

**Deviation from the original plan, recorded in ADR-006's amendment:** this step originally targeted Cloud
Run. GCP requires a billing account even for free-tier use, which was declined, and AWS App Runner stopped
accepting new customers on April 30, 2026. The service runs on AWS Lambda behind a Lambda Function URL.

**Second deviation: zip package, not a container image.** The first working deploy used a container image in
a private ECR repository. ECR storage is billed (about $0.10/GB-month, with no free tier after the first
year), and every tagged deploy added a ~240MB image that nothing deleted. October's bill showed $0.0024 of
ECR against about $0.00005 in earlier months. Lambda cannot run images from ECR Public, so the fix was a zip
package, which has no storage cost.

---

## Files

| File | Purpose |
|---|---|
| `remember_this/bot/webhook.py` | Lambda handler (rewritten from FastAPI, see ADR-006 amendment). |
| `scripts/register_webhook.py` | Registers the Function URL with Telegram. |
| `.github/workflows/deploy.yml` | On a `v*` tag push: build the zip, upload it, wait for the update. |

There is no `Dockerfile` and no ECR repository.

---

## Concepts

### Why a zip works here

Lambda zip packages are limited to 250MB unzipped and 50MB zipped for a direct upload (anything larger must
go through S3, which adds a storage cost). Measured for this project: **~140MB unzipped, ~32MB zipped**, so it
fits with room to spare and uploads directly.

I had assumed the dependencies (`pydantic-ai`, `langfuse`, `asyncpg`'s compiled extension) were too large for
zip. They are not; measure before assuming.

### Building arm64 wheels on any machine

The function runs on `arm64` (Graviton2, cheaper than x86). Compiled packages must match, so the build
installs wheels for the target platform instead of the machine it runs on:

```bash
uv export --frozen --no-dev --no-editable -o requirements.txt
uv pip install -r requirements.txt --target package \
  --python-platform aarch64-manylinux_2_28 --python 3.12 \
  --only-binary :all: --no-installer-metadata --no-compile-bytecode
cp -r remember_this package/
(cd package && zip -qr -X ../function.zip .)
```

`--only-binary :all:` makes a missing wheel an error instead of a silent attempt to compile for the wrong
platform. The platform tag matters: with `aarch64-manylinux2014`, `asyncpg` has no wheel and the install fails;
`aarch64-manylinux_2_28` works. The Python 3.12 runtime is Amazon Linux 2023, whose glibc is new enough.

### Lambda handlers are synchronous

Lambda does not support `async def` handlers. `webhook.py` keeps one `asyncio` event loop at module scope and
reuses it across warm invocations, because `asyncpg`'s pool is bound to the loop that created it. A fresh loop
per invocation (`asyncio.run()`) would leave a dead pool after the first call.

### Function URL and its two permissions

A Function URL is a dedicated HTTPS endpoint for one function. `AuthType=NONE` is deliberate: Telegram cannot
sign requests with AWS credentials, so the real authentication is the `X-Telegram-Bot-Api-Secret-Token` check
inside `webhook.py`. The URL alone grants nothing, but anyone who finds it can POST to it and gets a 401.

`NONE` is not enough on its own. The function also needs two resource-policy statements, added with
`aws lambda add-permission`:

```bash
aws lambda add-permission --function-name remember-this-webhook \
  --statement-id FunctionURLAllowPublicAccess --action lambda:InvokeFunctionUrl \
  --principal "*" --function-url-auth-type NONE
aws lambda add-permission --function-name remember-this-webhook \
  --statement-id UrlPolicyInvokeFunction --action lambda:InvokeFunction \
  --principal "*" --invoked-via-function-url
```

If either is missing, AWS itself returns `403 {"Message": "Forbidden..."}` before the handler runs. That body
is AWS's, not the application's own 401.

### Configuration

The package ships code only. Every `Settings` field arrives as a Lambda environment variable on the function;
`pydantic-settings` falls through to real environment variables when there is no `.env`. Plain environment
variables were chosen over Secrets Manager (per-secret monthly fee, more setup) for the same reason as before:
five users, free tier, no audit requirement.

**`aws lambda update-function-configuration --environment` replaces the whole variable map, it does not
merge.** Always re-apply the complete set. To clone a function's variables safely, read them with
`get-function-configuration --query '{Variables:Environment.Variables}'` into a file and pass
`--environment file://...`.

---

## What exists in AWS

- Lambda function `remember-this-webhook`: Python 3.12, `arm64`, 512MB, 60s timeout, handler
  `remember_this.bot.webhook.handler`, package type Zip.
- Execution role `remember-this-lambda-role` with only `AWSLambdaBasicExecutionRole` (CloudWatch Logs). The
  function talks to Neon, the university LLM endpoint, Langfuse and Telegram, none of which are AWS services.
- Function URL with `AuthType=NONE` and the two permission statements above.
- OIDC provider for `token.actions.githubusercontent.com` and the role `github-actions-deploy-remember-this`,
  trusted only for this repository, allowed only `lambda:UpdateFunctionCode`, `GetFunction` and
  `GetFunctionConfiguration` on the one function. No ECR permissions.

### GitHub OIDC trust condition

Repositories created after mid-2026 use an immutable `sub` claim containing owner and repository IDs, not
names: `repo:<owner>@<owner_id>/<repo>@<repo_id>:ref:...`. A trust policy written with plain names fails with
`Not authorized to perform sts:AssumeRoleWithWebIdentity`. Get the IDs with
`gh api repos/<owner>/<repo> --jq '{repo_id: .id, owner_id: .owner.id}'`.

---

## Deploying

```bash
git tag v0.x.y && git push origin v0.x.y
```

The workflow builds the zip on an x86 runner using the cross-platform install above, uploads it with
`update-function-code --zip-file`, and waits with `aws lambda wait function-updated`. A green run is not proof
the service works: check CloudWatch Logs (`aws logs tail /aws/lambda/remember-this-webhook`) for the first real
invocation.

To register or move the webhook:

```bash
uv run python -m scripts.register_webhook https://<function-id>.lambda-url.<region>.on.aws/
```

then confirm with Telegram's `getWebhookInfo`.

### Migrating between functions without downtime

Create the new function and URL, test it with a hand-built request (a wrong secret should return 401; the
correct secret with a fake `chat_id` should reach Telegram and get a 400 back), re-register the webhook, send
one real message, and only then delete the old function. This is how the container function was replaced.

---

## Pitfalls

- A function's package type cannot be changed. Moving from container to zip means a new function with a new
  Function URL, so the Telegram webhook must be re-registered.
- Building an `arm64` function from `amd64` artifacts fails at invoke time with `Runtime.InvalidEntrypoint`,
  which does not mention architecture. Install wheels for `aarch64` explicitly.
- Container images, if ever used again: modern Docker adds provenance attestations that Lambda rejects;
  build with `--provenance=false --sbom=false`. Cross-architecture builds on an `amd64` runner also need
  QEMU, otherwise `RUN` steps fail with `exec format error`.
- A 403 whose body is `{"Message": "Forbidden. For troubleshooting Function URL authorization issues..."}`
  comes from AWS, and means a missing resource-policy statement.
- A cold start is slow (observed 6–10 seconds of init plus Neon's own wake time on the first request).
  Lambda init has a 10-second limit; importing the full dependency set sits close to it.

## Done when

- [x] A real message from an actual Telegram client round-trips against the deployed function.
- [x] `getWebhookInfo` shows the Function URL with no pending updates or errors.
- [x] A `v*` tag push runs the workflow to green with no manual steps (container version verified; the zip
  workflow has its first run on the next tag).
- [x] No ECR repository exists and no old function is left running.
- [ ] Cold vs. warm latency compared deliberately (ADR-006 commitment; informal numbers only so far).
- You can state why this project deploys on a tag rather than on every push to main, and why it uses a zip
  package rather than a container image.
