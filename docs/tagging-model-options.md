# The tagging model: the options, with measured costs

**Status: pending.** The maintainer chooses the tagging model. This page lays out the options;
it decides nothing. Prices were read on each provider's own page on **2026-11-24**, and the
token counts were measured on the works themselves on the same day. No model was called to
make this page.

**The plan of record.** Decided when the project started:
- the released tags come from an Apache-2.0 open model run on Kaggle;
- Claude Haiku is a second coder, for agreement.

## 1. What one run asks of a model
`commatlas tag` uses reliacode's `code()`, which asks for **one variable per call**. A work is
therefore 16 calls, each with that variable's system prompt (built from the codebook alone),
then the work's title and abstract.

The counts below were measured with each model's own tokenizer, the public `tokenizer.json` of
its Hugging Face repository. Only aggregates were kept: no text and no id.

| Set | Works | Calls | Input tokens | Input tokens not in the shared system prompt | Output tokens |
|---|---|---|---|---|---|
| Pilot (the development set) | 29 | 464 | 0.53 M | 0.14 M | 3.6 k |
| Gold set (the works both coders coded) | 294 | 4,704 | 5.1 M | 1.1 M | 36 k |
| **Population** (the tagging scope) | **189,516** | **3,032,256** | **3.3 B** | **0.74 B** | **23.5 M** |

How to read the table:
- **The tokenizer.** The figures are Qwen3's. Qwen3.5 and Qwen3.8 count up to 2.4% more, and
  gpt-oss's o200k counts up to 5% more once its longer chat framing is included.
- **The works.** A title and abstract, framed as the user message, is 233 tokens on average
  (median 209, 95th percentile 379, longest 5,846).
- **The system prompts.** The 16 system prompts come to 13,560 tokens together. The three
  topic variables take about 2,400 to 2,700 each, `primary_method` about 1,000, and each
  method flag about 400.
- **The answers.** An answer is `{"code": "..."}`, 7.5 to 8.8 tokens plus an end token, with
  thinking off.
- **Prefix caching.** The system prompt is 79% of the input. A server with prefix caching
  (vLLM, a provider's cached-input price) computes or bills it once per variable rather than
  once per call. `commatlas tag` sends the works of a part one variable at a time, so that the
  cache can work.
- **One call per work** would ask all 16 variables at once. That is 189,516 calls, 1.85 B
  input tokens (of which only 47 M are outside the shared prompt) and 36 M output tokens.
  reliacode cannot do this today (see section 4).

## 2. The candidates

| | **A. Open model on Kaggle** (plan of record) | **B. Claude Haiku** (plan of record, second coder) | **C. Hosted open model** | **D. Local model on the Mac** |
|---|---|---|---|---|
| Model and id | `Qwen/Qwen3-4B-Instruct-2507` (4.0 B parameters, text only, standard attention, no thinking mode) | `claude-haiku-5-5` (released 2026-10-07) | `openai/gpt-oss-20b` (21 B parameters, 3.6 B active) on DeepInfra; or `qwen/qwen3-30b-a3b-instruct-2507` on OpenRouter | `qwen3:4b-instruct-2507-q4_K_M` on Ollama (2.5 GB), the model of A at 4 bits |
| License | Apache-2.0 | Anthropic's commercial terms (not open) | Apache-2.0 (both) | Apache-2.0 |
| Where it runs | Kaggle T4 x2, vLLM's OpenAI-compatible server inside the kernel: fp16, one server per GPU | Anthropic's API through its OpenAI-compatible endpoint (what `code()` can use today). Also possible: the Message Batches API (not built), or the Kaggle Model Proxy | The provider's OpenAI-compatible endpoint | Ollama's OpenAI-compatible endpoint on the M3 Pro with 18 GB |
| Do the abstracts leave the machine? | Yes, to Kaggle, as a private dataset that the kernel reads | Yes, to Anthropic (and to Kaggle through the proxy) | Yes, to the provider | **No** |
| Cost: pilot / gold / population | $0 / $0 / $0 (GPU quota only) | Standard price: $0.05 to $0.07 / $0.52 to $0.68 / **$339 to $441**. Batch: $0.03 / $0.26 to $0.34 / $170 to $221 | gpt-oss-20b: $0.02 to $0.03 / $0.17 to $0.30 / **$107 to $192** ($69 with cached input). Qwen3-30B-A3B: $0.05 / $0.52 / $339 | $0 |
| Time (population) | Not measured. About 12 to 48 GPU hours with prefix caching, 48 to 190 without (see section 3) | A synchronous run of 3 million calls takes days at the API's rate limits. A batch is at most 100,000 requests, so the population is about 31 batches | Limited by the provider's rate limits; not measured | Weeks to months; for the pilot only |
| Calls | 3,032,256 (one per work and variable) | the same | the same | the same |
| How the id is pinned for the monthly update | The Hugging Face repository at a commit (`--revision`), served under a name that carries it (`--served-model-name`), with the vLLM version pinned in the kernel | The model id, and the `model_returned` that every row records. Whether `claude-haiku-5-5` is a dated snapshot or an alias is to be checked | The provider's model name only: the weights' revision and precision are the provider's, so pin the provider (OpenRouter can route to several) | The Ollama tag and its digest |

Notes on the rows:
- **A.**
  - **Why this model.** Among Apache-2.0 models it is the safest fit for a Turing GPU (compute
    capability 7.5; no bf16 and no FP8). Its 8 GB of fp16 weights fit one 16 GB T4, so the two
    GPUs run two servers side by side.
  - **The Qwen3.5 to Qwen3.8 models are also Apache-2.0, but riskier here.** They are
    vision-language models with hybrid (Gated DeltaNet) attention, their thinking is on by
    default, and their cards say nothing about Turing.
  - **gpt-oss on a T4 is not documented by vLLM.** Its weights are MXFP4, and vLLM says
    "Turing does not support Marlin MXFP4".
  - **A larger fallback** is `Qwen/Qwen3-30B-A3B-Instruct-2507` at 4 bits across both GPUs.
    Its 3.3 B active parameters cost about as much per token as the 4 B model, but it fills
    both GPUs as one server.
- **B.**
  - **Prices.** Haiku 5.5 is $0.10 a million input tokens and $0.50 a million output tokens.
    The Message Batches API halves both, with most batches done within an hour and an expiry
    at 24 hours. Cached input is read at $0.01 a million.
  - **No caching or batches through the compatibility layer.** Anthropic's OpenAI-compatible
    endpoint does not support prompt caching, and its page does not mention batches. It is
    also "not considered a long-term or production-ready solution". A batch with caching (an
    estimated $60 to $220 for the population, since cache hits in a batch are best-effort)
    needs a batch path in reliacode or a separate batch script.
  - **The token counts are not measured.** Claude's tokenizer is not public, and the free
    token-counting endpoint needs an API key, which was not used. The range runs from Qwen3's
    count to 1.3 times it, since Anthropic says Haiku 5.5 counts about 30% more tokens than
    Haiku 4.5.
  - **Thinking.** Haiku 5.5 thinks by default, and thinking is billed as output. It must be
    off (see section 4).
  - **Data terms.** Anthropic does not use API data for training without permission. The
    Batch API keeps data for 29 days.
- **C.**
  - **Pricing.** DeepInfra prices gpt-oss-20b at $0.03 in and $0.14 out (cached input
    $0.015). OpenRouter prices it at $0.03 and $0.13.
  - **Reasoning.** gpt-oss always reasons: even at low effort it writes analysis tokens before
    its answer. Their number is not measured, so the range allows 0 to 200 output tokens a
    call.
  - **Qwen3-30B-A3B-Instruct-2507** costs more on input ($0.10), but it is the same family as
    A, without a thinking mode.
  - **Groq's free tier** allows 1,000 requests a day: about 5 days for the gold set and years
    for the population.
- **D: the memory lessons of the DebunkWatch runs (2026-11-22 to 23, same Mac).**
  - **What happened.** Ollama's MLX runner grew by about 40 MB a request, from 8.7 GiB at load
    to 16.8 GiB after 199 requests. macOS then logged memory pressure and the Mac panicked.
  - **What a local run therefore needs:**
    - one loaded model and one request at a time (`OLLAMA_NUM_PARALLEL=1`,
      `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_KEEP_ALIVE=2m`)
    - a context length fixed on the server (`OLLAMA_CONTEXT_LENGTH`), since the OpenAI
      endpoint ignores a per-request `num_ctx`
    - a check of free memory before each request, with a 20% to 30% floor
    - a planned unload of the model every 50 requests
    - the editor closed during the run
  - **Not yet in `commatlas tag`.** None of this guard is built into the command. A local run
    is for the pilot's 464 calls, under watch.

## 3. Kaggle's free GPU hours
- **The quota.** Kaggle's documentation pages on GPU quota (kaggle.com/docs/notebooks,
  kaggle.com/docs/efficient-gpu-usage) return an empty page to a script, so their figures were
  not read. The workspace plans on **about 30 GPU hours a week** on T4 x2. The maintainer
  should read the current figure on his Kaggle account, with the maximum session length.
- **The arithmetic.** A run's time is about (input tokens computed ÷ prefill rate) + (output
  tokens ÷ decode rate). The rates below are assumptions for both T4s together, not
  measurements. The pilot measures the real ones in minutes, on 464 calls.

| Assumed rates (prefill / decode, tokens a second) | Population, prefix caching on | Population, no caching | Gold set | One call per work, caching on |
|---|---|---|---|---|
| 5,000 / 1,000 | 48 h | 191 h | under 0.3 h | 12.5 h |
| 10,000 / 2,000 | 24 h | 95 h | under 0.2 h | 6.2 h |
| 20,000 / 4,000 | 12 h | 48 h | under 0.1 h | 3.1 h |

- **What the quota allows.**
  - **With prefix caching** (vLLM's automatic prefix caching, on by default in recent
    versions), the population takes **about half a week to two weeks** of a 30-hour quota.
  - **Without it**, the population takes **two to six weeks**.
  - **The gold set and the pilot** take minutes.
  - **A monthly update** tags about 850 new works (13,600 calls), which is minutes.

## 4. The cheapest option that meets the roadmap, and the questions it raises
**The cheapest option is A with B on the gold set only.**
- **The released tags.** `Qwen/Qwen3-4B-Instruct-2507` on Kaggle T4 x2 with vLLM, for **$0**
  and about half a week to two weeks of GPU quota.
- **The second coder.** Claude Haiku 5.5 on the gold set's 294 works only, for agreement:
  **$0.52 to $0.68** at the standard price. The Kaggle Model Proxy's free quota could cover
  it instead: $10 a day and $100 a month when the workspace last read it, on 2026-11-12.

**Why it meets the roadmap:**
- the released tags come from an Apache-2.0 model, as the workspace requires for published
  outputs;
- each tag is scored against the gold standard before release (see
  [validation-plan.md](validation-plan.md));
- the model id is pinned by its repository commit;
- the monthly update costs minutes.

**What it does not settle:** whether a 4 B model reaches alpha 0.70 on every tag. Only the
gold set can tell, and it is scored once. If a tag falls short, the choices are the 30B-A3B
fallback on the same GPUs (decided before the gold set is scored, on the pilot), or
dropping or merging the tag, as the roadmap says.

**The questions it raises:**
1. **One call per variable or one per work?** reliacode's `code()` asks one variable a call,
   which repeats the system prompt 16 times a work.
   - One call per work would need a new prompt recipe in reliacode. It would cut the Kaggle
     time about fourfold (3 to 12 h), and a hosted run's cost by about 40% to 50%.
   - The prompt is frozen before the gold set is scored, so this must be decided before the
     pilot.
2. **Thinking.** reliacode's `OpenAICompatibleBackend` sends no extra request fields, so it
   cannot turn thinking off (`chat_template_kwargs`, `reasoning_effort`, Anthropic's
   `thinking`).
   - Option A avoids the problem: its model has no thinking mode.
   - Haiku 5.5 and the Qwen3.5 to 3.8 models need a server-side default or a reliacode change.
     The answer check does strip a `<think>` block, but thinking costs output tokens and time.
3. **The abstracts on Kaggle.** A run on Kaggle needs the population's titles and abstracts in
   a private Kaggle dataset. Is that upload covered by the publishing gate (`RELEASE_APPROVED`),
   or is it a private working copy the maintainer uploads himself?
4. **The quota.** The current weekly GPU hours and the session length, read on the account.
5. **Haiku's role.** On the gold set only (the plan of record's agreement), or on the whole
   population as a second set of tags ($170 to $441)?
6. **Haiku's path.** The OpenAI-compatible endpoint works with `code()` today, at the
   standard price. A batch with caching would halve the price or better, but needs new code.
   A batch path also matters for a population run.

## 5. Sources (read on 2026-11-24)
- **The token counts:**
  - `data/evidence/tagging_token_lengths_2026-11-24.json`: aggregates per tokenizer, set and
    variable.
  - `data/evidence/tagging_costs_2026-11-24.json`: the costs and hours above.
  - How they were made: a script run outside the project, with its own Python environment
    (`tokenizers` 0.22.1 and pyarrow), over `data/interim/works.parquet`. The tokenizers were
    the public `tokenizer.json` files of `Qwen/Qwen3-4B-Instruct-2507`, `Qwen/Qwen3.5-9B`,
    `Qwen/Qwen3.8-27B` and `openai/gpt-oss-20b`. The system prompts are reliacode's
    `build_prompt` for codebook 1.0 (`sha256:3741e213…08616d8a`).
- **Anthropic.** platform.claude.com/docs: about-claude/pricing, models/haiku-5-5,
  build-with-claude/batch-processing, build-with-claude/prompt-caching,
  manage-claude/api-and-data-retention, and the OpenAI SDK compatibility page.
- **OpenRouter.** openrouter.ai/api/v1/models, the public listing.
- **DeepInfra.** deepinfra.com/pricing and its model pages.
- **Groq.** console.groq.com/docs/models, /docs/rate-limits and /docs/batch.
- **Hugging Face.** The model cards and the API's license fields of the repositories named
  above. vLLM: docs.vllm.ai, the GPU installation and quantization pages.
- **Ollama.** ollama.com/library: qwen3, qwen3.5, gpt-oss.
- **Not read, because they returned an empty page to a script:**
  kaggle.com/docs/notebooks and kaggle.com/docs/efficient-gpu-usage. The maintainer reads them
  in a browser. The Kaggle Model Proxy's quota is the workspace's note of 2026-11-12.
