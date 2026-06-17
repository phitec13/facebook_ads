# PitBoss Facebook Ads Draft Publisher

Standalone service/package for PitBoss Meta/Facebook Ads draft publishing.

PitBoss is scoped to the Thread Labs + ThreadPilot casino/player growth loop:
Meta Ads acquire local interest, Messenger campaigns capture the audience,
ThreadPilot segments VIP/Active/Warm/Dormant audiences, and promotions bring
people back with tournaments, events, VIP offers, and repeat visits.

This repo is intentionally not a fork of `messaging-framework`. The original
branch was used only as source material; this package carries the portable core:
draft generation, compliance checks, dry-run payloads, paused-only Meta pushes,
token guardrails, and tests.

## Shape

This is a reusable Python service/package. It is not a full FastAPI admin app.
The prior admin UI depended on messaging-framework RBAC, tenant models, shared
templates, and app navigation, so it was not copied into this standalone repo.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .[test]
```

Copy `.env.example` values into your environment or an ignored local `.env`.
Do not commit `.env`.

Required production/staging flags:

```text
APP_ENV=production
TOKEN_ENCRYPTION_KEY=<valid Fernet key>
META_DRY_RUN=true
CREATE_ADS_AS_PAUSED=true
ALLOW_AUTO_ACTIVATE=false
REQUIRE_ADMIN_APPROVAL=true
```

Required Meta values:

```text
META_ACCESS_TOKEN=<system user token>
META_APP_ID=<app id>
META_APP_SECRET=<app secret>
META_BUSINESS_ID=<business id>
META_AD_ACCOUNT_ID=act_<ad account id>
META_PAGE_ID=<page id>
META_API_VERSION=v25.0
```

Optional:

```text
META_PIXEL_ID=<pixel id>
META_SMOKE_LANDING_URL=<public landing page URL for smoke tests>
```

## Safety Rules

- Keep `META_DRY_RUN=true` for internal beta until a controlled write window is approved.
- `CREATE_ADS_AS_PAUSED=true` is required.
- `ALLOW_AUTO_ACTIVATE=false` is required.
- `REQUIRE_ADMIN_APPROVAL=true` is required.
- Campaign, ad set, and ad payloads are forced to `PAUSED`.
- Live ad creative POST payloads omit unsupported `status`.
- No route, method, form action, or state transition exists to publish active delivery.
- Tokens and app secrets are redacted from error/debug structures.

## Workflow

1. Create a Meta client connection with ad account/Page/API version details.
2. Generate a PitBoss draft from one of the approved template modes.
3. Complete the compliance checklist.
4. Submit the draft for review.
5. Approve the draft.
6. Run dry-run payload generation.
7. Push to Meta as paused only after `META_DRY_RUN=false` is deliberately set
   for a controlled test window.

The package blocks `push_to_meta_paused` while `META_DRY_RUN=true`; use dry-run
to inspect payloads without write calls.

## Template Modes

### B2B casino operator lead-gen

The B2B template is for Thread Labs/ThreadPilot operator-facing marketing. It
uses software/operator positioning and is appropriate for internal smoke tests
or casino operator lead generation.

### Player-facing gameroom promo

The player-facing template is separate and compliance-gated. It is designed for
a cleaner, premium local gameroom promo style:

- neon purple/blue/green palette
- one client-approved mascot or branded hero graphic
- large `OPEN 24/7` overlay
- `Game Room Updates` secondary text
- `Message Us` CTA-style overlay
- 4:5, 1:1, and 9:16 creative specs

Safe copy:

```text
Primary text: Game room updates, events, and VIP-style promos. Message us to stay in the loop.
Headline: Open 24/7
Description: Local game room updates and events.
```

The template blocks high-risk payout/minor/real-money claims, requires age and
location/legal review, and requires client asset/logo rights confirmation before
approval. Do not use third-party game logos unless the client has approved the
asset rights.

## Meta Setup Checklist

- System user has the ad account assigned.
- System user has the Page assigned.
- The app is assigned to the system user.
- Token was generated after asset assignment.
- Token includes the required ads/business/Page scopes.
- `META_AD_ACCOUNT_ID` uses `act_<number>`.
- `META_PAGE_ID` is the Page ID only.

## Validation

```powershell
git diff --check
python -m compileall .
pytest -q
```
