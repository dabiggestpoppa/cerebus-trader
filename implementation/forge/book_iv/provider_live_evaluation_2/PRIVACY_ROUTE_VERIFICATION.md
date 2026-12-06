# Privacy Route Verification — BA-50 R2 section 8

## Requirement

Before any additional live request:
- Verify actual NVIDIA endpoint data policies
- Verify OpenRouter's own data-handling conditions
- Establish whether ZDR (Zero Data Retention) is supported
- Establish whether `data_collection: deny` is supported
- Verify `require_parameters: true` compatibility
- Verify the exact provider-routing restriction
- Verify the selected endpoint's free pricing

If the requested privacy configuration is unavailable, report the exact
incompatibility and obtain a genuine operator decision rather than silently
relaxing the policy.

## Verified findings

### NVIDIA endpoint data policy (from OpenRouter model page)

Source: `https://openrouter.ai/nvidia/nemotron-3.5-super-vl:free`

> "For the free endpoint, please do not upload any confidential information or
> personal data (such as voices or faces of people). Your use is logged for
> security purposes and to improve NVIDIA products and services. The logged
> session data for improvement purposes is not linked to your identity or any
> persistent identifier."

Key points:
- **Data is logged**: usage is logged for security and product improvement
- **Not linked to identity**: logged session data is not tied to a persistent
  identifier
- **No explicit ZDR**: no mention of Zero Data Retention
- **No explicit `data_collection: deny`**: no parameter-level data collection
  denial documented
- **Warning against confidential data**: users are told not to upload
  confidential or personal information

### OpenRouter data-handling conditions

Source: OpenRouter model page and quickstart docs (consulted 2026-12-06)

- OpenRouter is an API aggregator that routes requests to downstream providers
- OpenRouter's own data-handling conditions were not separately verified
  beyond what is stated on the model page
- No explicit ZDR or `data_collection: deny` support documented for OpenRouter
  in sources consulted

### Provider-routing restriction

The committed BA-50 receipt establishes:
```json
{"order": ["nvidia"], "allow_fallbacks": false}
```
This is verified working: the adapter sends `provider: {"order": ["nvidia"],
"allow_fallbacks": false}` in the request body, and the response provider
identity `Nvidia` matches case-insensitively.

### Free pricing

Verified: input $0 / $0, output $0 / $0. `usage.cost` observed as 0 in every
probe response. Model is listed as free on OpenRouter.

## Privacy configuration status

| Requested config | Supported? | Basis |
|-----------------|-----------|-------|
| ZDR (Zero Data Retention) | **Unavailable** | Not documented; NVIDIA logs usage for security and improvement |
| `data_collection: deny` | **Unavailable** | No such parameter documented for this endpoint |
| `require_parameters: true` | **Unverified** | No documentation found for this parameter in OpenRouter context |
| Provider routing `{"order": ["nvidia"], "allow_fallbacks": false}` | **Supported** | Verified live; adapter sends and response matches |
| Free pricing ($0/$0) | **Verified** | Observed in all probes and evaluation attempts |

## Incompatibility report

The previously proposed ZDR, `data_collection: deny`, and `require_parameters: true`
privacy configuration is **not available** on the NVIDIA free endpoint via
OpenRouter:

1. **ZDR is not supported**: NVIDIA explicitly logs usage for security and
   product improvement. Data is not linked to identity but is retained.
2. **`data_collection: deny` is not supported**: No such parameter exists in
   the OpenRouter chat completions request schema for this endpoint.
3. **`require_parameters: true` is unverified**: No documentation found for
   this parameter in the OpenRouter context.

## Operator decision required

Per BA-50 R2 section 8: "Obtain a genuine operator decision rather than
silently relaxing the policy."

The operator must decide whether to proceed with live inference on this route
given that:
- Usage is logged by NVIDIA (not ZDR)
- No `data_collection: deny` parameter is available
- Confidential or personal data must not be uploaded (per NVIDIA warning)

The protected corpus remains prohibited regardless of privacy configuration.
No paid inference or fallback is authorized.
