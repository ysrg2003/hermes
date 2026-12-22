## Live-verified free models

Models generated: 2026-12-22T09:51:46.182270+00:00
Provider policies checked: 2026-12-22T09:51:46.182270+00:00

Only free models that need no API key and passed a live chat probe are included below. Models that require API keys, or OAuth that this workflow cannot use, are excluded. The active workflow rejects model catalogs older than 36 hours. Limits may vary by account and can change. See each linked provider policy for current details.

### Provider access and quota policy

| Provider | Free check | API key | Other access requirement | Quota / scope | Reset | On limit |
| --- | --- | --- | --- | --- | --- | --- |
| [groq](https://console.groq.com/docs/models) | No free chat model currently passes the catalog's pricing criteria | Yes | Groq API key | No $0 chat SKU is currently included in this catalog (Account/model; depends on Groq plan) | Not applicable until a free model is listed — Not applicable until a free model is listed | No free catalog model is enabled; recheck official model/pricing documentation on refresh. |
| [kilocode](https://kilo.ai/docs/gateway/usage-and-billing) · [quota](https://kilo.ai/docs/gateway/models-and-providers) | Live model catalog marks the entry free or reports zero prices; positive price dimensions are rejected | No | No API key for anonymous free-model access; signed-in account optional | Not published (Shared free-model allowance per account when signed in, or per source IP when anonymous) | Not published — Not published | HTTP 429; do not retry immediately. Honor Retry-After if returned; otherwise fall back to another provider and retry later. |
| [nous](https://hermes-agent.nousresearch.com/docs/user-guide/configuring-models) | Live model catalog uses a :free model ID or reports zero input/output prices | No | Hermes/Nous Portal OAuth login (not a provider API key) | No fixed free-tier request allowance published for this endpoint (Nous account/tier; public free-tier quota scope not documented) | Not published — Not published | Honor Retry-After when present; otherwise back off and wait for provider recovery. Do not assume a reset time. |
| [nvidia](https://build.nvidia.com/api/runtime/content/help-center-faq.yaml) | NVIDIA Build model page labels the endpoint Free; free access is for prototyping | Yes | NVIDIA API key | Up to 40 requests/minute for most models; individual limits vary (Per model/account; dashboard shows the account-specific limit) | Per-minute rate window; model/account exceptions may apply — Not applicable to the published per-minute rate window | Honor Retry-After when present; otherwise back off for at least 60 seconds and consult the NVIDIA dashboard before retrying. |
| [opencode](https://opencode.ai/docs/zen/) | Live Zen catalog reports zero for all published model cost dimensions | Yes | OpenCode Zen API key | Free offers are listed, but no fixed request allowance is published (Account/provider; exact free-model quota scope not published) | Not published — Not published | Honor Retry-After when present; otherwise back off and fall back to another provider. Do not assume a reset time. |
| [openrouter](https://openrouter.ai/docs/faq) · [quota](https://openrouter.ai/docs/client-sdks/typescript/models/freemodeldailyrequests) | Live model catalog reports zero for every published price dimension | Yes | OpenRouter API key | 50 free-model requests/day by default; 1,000/day after at least $10 in credits have been purchased (Account-wide across free models) | Daily — UTC midnight | Honor Retry-After when present; otherwise wait for UTC midnight or select another provider. Do not retry in a tight loop. |

- Live-verified models without an API key: 12

| Provider | Live-verified models |
| --- | ---: |
| kilocode | 12 |

### Live-verified models without an API key

- `kilocode/kilo-auto/free` — chat ok: None (verification: live chat request)
- `kilocode/liquid/lfm-3-1.7b:free` — chat ok: None (verification: live chat request)
- `kilocode/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` — chat ok: None (verification: live chat request)
- `kilocode/nvidia/nemotron-3-ultra-550b-a55b:free` — chat ok: None (verification: live chat request)
- `kilocode/nvidia/nemotron-3.5-lightning:free` — chat ok:  (verification: live chat request)
- `kilocode/nvidia/nemotron-3.5-super-vl:free` — chat ok: None (verification: live chat request)
- `kilocode/openrouter/free` — chat ok: None (verification: live chat request)
- `kilocode/recursive/flint-v1.1:free` — chat ok: None (verification: live chat request)
- `kilocode/reflection/beam-contributor` — chat ok:  (verification: live chat request)
- `kilocode/stealth/glyph-cluster` — chat ok:  (verification: live chat request)
- `kilocode/upstage/solar-mini-4-5-free` — chat ok: OK (verification: live chat request)
- `kilocode/~recursive/flint-latest:free` — chat ok: None (verification: live chat request)
