# Vision provider

Real meal analysis uses the hosted OpenCode Console API. The default offline mode returns reproducible demo fixtures keyed by the SHA-256 of the original image bytes.

| Mode | Model | Configuration |
|---|---|---|
| Demo | `mock-thali-v1` | `MOCK_MODE=1` |
| Live | `hy4-flash-free` with `mimo-v2.6-flash-free` as fallback | `MOCK_MODE=0`, `VLM_PROVIDER=opencode`, and a server-side `OPENCODE_API_KEY` |

OpenCode lists both models for image understanding at $0 for a limited time. The live server calls `POST https://opencode.ai/inference/openai/v1/chat/completions`. It returns a typed error when neither configured model can complete the request. [OpenCode model catalog](https://opencode.ai/docs/console/models/) · [Public model metadata](https://opencode.ai/inference/v1/models)

The prompt limits output to food identity, bounding boxes, preparation state, relative size, visible ingredients, and scene properties. The provider validates its JSON against a Pydantic schema before it enters the pipeline. The nutrition calculator uses retrieved composition values and portion estimates. The database stores the provider, model, prompt version, knowledge-base version, and computation version with each analysis.

An eligible operator supplies the token as a server secret. OpenCode requires permission and agreement from a parent or guardian for users who are not of legal age to enter a contract. [OpenCode terms](https://opencode.ai/legal/terms-of-service)
