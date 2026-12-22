## Live-verified free models

Models generated: 2026-12-22T10:44:15.549865+00:00
Provider policies checked: 2026-12-22T10:44:15.549865+00:00

Candidate counts include advertised models that pass each provider's free-eligibility rules; entries with unknown eligibility are excluded. A model is selectable only after it passes a live chat probe with the provider's required credentials. Kilo is restricted to Nemotron 3 Ultra (free) and Nemotron 3.5 Super VL (free); keyed-provider candidate counts remain visible before keys are configured. Nous OAuth is not probed here. The active workflow rejects model catalogs older than 36 hours. Limits may vary by account and can change. See each linked provider policy for current details.

### Provider access and quota policy

| Provider | Free check | API key | Other access requirement | Quota / scope | Reset | On limit |
| --- | --- | --- | --- | --- | --- | --- |
| [cloudflare](https://developers.cloudflare.com/workers-ai/platform/pricing/) · [quota](https://developers.cloudflare.com/workers-ai/get-started/rest-api/) · [compatibility](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/) · [model API](https://developers.cloudflare.com/api/typescript/resources/ai/subresources/models/methods/list/) | Shared 10,000-Neuron/day allowance; only explicit free/non-paid metadata is accepted. Paid/premium IDs or markers and unknown eligibility are excluded; the search API may not expose eligibility for every model. | Yes | Cloudflare API token with Workers AI Read and Edit permissions, plus the account ID repository variable | 10,000 Neurons/day at no charge; further usage on Workers Paid costs $0.011 per 1,000 Neurons (Shared across Workers AI models per account) | Daily — UTC midnight | Workers Free requests fail after the daily allowance is exhausted; wait until 00:00 UTC. Workers Paid bills usage above the allowance at $0.011 per 1,000 Neurons. |
| [google](https://aistudio.google.com/docs/pricing) · [quota](https://ai.google.dev/gemini-api/docs/rate-limits) | Google AI Studio model pages mark selected Gemini models Free of charge on the free tier | Yes | Google AI Studio Gemini API key | Consult the current Google AI Studio rate-limit page; no single provider-wide allowance (Per Google Cloud project and model; quotas vary by model and account tier) | Model-specific rate limits; do not assume a universal reset interval — Not published as a provider-wide window | Honor Retry-After when present; otherwise back off and check the AI Studio project quota. Do not retry in a tight loop. |
| [kilocode](https://kilo.ai/docs/gateway/usage-and-billing) · [quota](https://kilo.ai/docs/gateway/models-and-providers) | Live model catalog marks the entry free or reports zero prices; positive price dimensions are rejected | No | No API key for anonymous free-model access; signed-in account optional | Not published (Shared free-model allowance per account when signed in, or per source IP when anonymous) | Not published — Not published | HTTP 429; do not retry immediately. Honor Retry-After if returned; otherwise fall back to another provider and retry later. |
| [nous](https://hermes-agent.nousresearch.com/docs/user-guide/configuring-models) | Live model catalog uses a :free model ID or reports zero input/output prices | No | Hermes/Nous Portal OAuth login (not a provider API key) | No fixed free-tier request allowance published for this endpoint (Nous account/tier; public free-tier quota scope not documented) | Not published — Not published | Honor Retry-After when present; otherwise back off and wait for provider recovery. Do not assume a reset time. |
| [opencode](https://opencode.ai/docs/zen/) | Live Zen catalog reports zero for all published model cost dimensions | Yes | OpenCode Zen API key | Free offers are listed, but no fixed request allowance is published (Account/provider; exact free-model quota scope not published) | Not published — Not published | Honor Retry-After when present; otherwise back off and fall back to another provider. Do not assume a reset time. |
| [openrouter](https://openrouter.ai/docs/faq) · [quota](https://openrouter.ai/docs/client-sdks/typescript/models/freemodeldailyrequests) | Live model catalog reports zero for every published price dimension | Yes | OpenRouter API key | 50 free-model requests/day by default; 1,000/day after at least $10 in credits have been purchased (Account-wide across free models) | Daily — UTC midnight | Honor Retry-After when present; otherwise wait for UTC midnight or select another provider. Do not retry in a tight loop. |

- Live-verified free models: 2

| Provider | Free candidates | Live-verified models |
| --- | ---: | ---: |
| cloudflare | 0 | 0 |
| google | 5 | 0 |
| kilocode | 2 | 2 |
| opencode | 10 | 0 |
| openrouter | 15 | 0 |

### Live-verified free models

- `kilocode/nvidia/nemotron-3-ultra-550b-a55b:free` — chat ok: None (API key required: no)
- `kilocode/nvidia/nemotron-3.5-super-vl:free` — chat ok: None (API key required: no)
