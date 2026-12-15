# LangChain Learning Labs

Practical, incremental Python projects inspired by concepts from LangChain Academy. This is an AI-assisted learning portfolio: the starter implementation is provided as a foundation to study, run, test, and extend. It does not reproduce Academy course notebooks.

## Lab 01 — Support ticket triage

Turn a free-text support ticket into a structured routing suggestion with a category, priority, summary, proposed next action, and required human review.

**Why it matters:** Operations teams often receive inconsistent free-text requests. A validated output schema makes routing suggestions easier to review and integrate with downstream workflows.

### How it works

```mermaid
flowchart LR
    A[Synthetic ticket] --> B[Validate input]
    B --> C{Mode}
    C -->|Offline| D[Keyword baseline]
    C -->|Live| E[LangChain chat model]
    D --> F[Pydantic schema]
    E --> F
    F --> G[JSON for human review]
```

### Run locally

Requires Python 3.11–3.14 and [uv](https://docs.astral.sh/uv/). Use Python 3.12 for a consistent learning environment.

```bash
uv sync --python 3.12
uv run python -m ticket_triage "My invoice shows two charges."
```

The offline baseline runs without API credentials. Example JSON:

```json
{
  "category": "billing",
  "priority": "medium",
  "summary": "My invoice shows two charges.",
  "suggested_action": "Ask the billing team to review the relevant transaction.",
  "needs_human_review": true
}
```

### Web dashboard

Run the interactive dashboard on your own computer:

```bash
uv run python -m ticket_triage.dashboard
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Select the free offline keyword baseline, GPT-6.2 Sol, Claude Sonnet 5.5, or any combination. Compare proposed classifications and actions, inspect validated JSON, measure per-model response times, and export the run as a JSON file. The UI uses sample tickets or your own synthetic examples.

![Triage Lab dashboard comparing two live models](docs/dashboard-preview.png)

The Python server binds to loopback only. Keys remain in the server-side environment, and the browser receives readiness flags rather than secret values. Live mode sends the supplied ticket to the selected providers and can incur charges. Single-ticket runs are not retained by the server; the current or latest batch is kept only in process memory. JSON/CSV exports are explicit local downloads. This is a learning tool, not a publicly deployable authenticated service.

Stop the local server with Ctrl+C in the Terminal running it.

Optional Playwright browser smoke test:

```bash
uv run --with playwright playwright install chromium
uv run --with playwright python -m tests.browser_smoke
```

Add `--live` only when you intend to test real provider calls using your configured keys. It tests one synthetic ticket with both providers. The ordinary unit tests and default browser test make no paid calls.

### Batch evaluation

Open [the batch workspace](http://127.0.0.1:8765/batch) from the single-ticket dashboard. Load the included 15-ticket synthetic CSV or upload your own labeled CSV (up to 25 rows and 512 KiB). Required columns: ticket, expected_category, expected_priority; id is optional. Select the offline baseline and/or configured live providers. Live mode requires explicit confirmation and displays the planned number of calls. Labels are used locally for scoring and are not sent to the model.

The dashboard computes category accuracy, priority accuracy, exact match (both labels), schema-valid outputs, provider failures and mean response time for valid predictions. Accuracy denominators include all attempted rows, including failed calls. Inspect mismatches, stop after the current ticket finishes, and export the attempted rows as CSV or JSON. The latest batch is held in local memory until replaced or the server restarts.

![Batch comparison using actual synthetic live results](docs/batch-dashboard-preview.png)

#### Recorded evaluation — December 15, 2026

One live run of the 15-ticket [synthetic dataset](examples/batch-tickets.csv) produced 45 valid predictions (15 per model).

| Model | Category match | Priority match | Exact match | Mean valid elapsed |
| --- | ---: | ---: | ---: | ---: |
| Offline keyword baseline | 10/15 (66.7%) | 10/15 (66.7%) | 10/15 (66.7%) | 0 ms (rounded) |
| GPT-6.2 Sol | 15/15 (100%) | 15/15 (100%) | 15/15 (100%) | 2.14 s |
| Claude Sonnet 5.5 | 15/15 (100%) | 13/15 (86.7%) | 13/15 (86.7%) | 2.23 s |

See the [recorded JSON report](examples/batch-live-results.json) for every expected label, prediction and measured time, or choose **View recorded run** in the batch workspace without making paid calls.

Claude differed on T004 (reported phishing: high vs. urgent) and T007 (billing statement request: low vs. medium). These are understandable judgment calls under the rubric: a report of phishing is not necessarily an active compromise, while a statement request may reasonably be considered low priority. Labels were fixed before testing and are not altered after observing results. The five added challenge cases expose keyword-baseline limitations such as negation, paraphrases and broader context.

This is an educational comparison on a tiny, hand-labeled synthetic dataset, **not a general benchmark of model quality**. Times are one locally measured run, including provider/network overhead and initialization, not repeatable performance guarantees. Summary/action factual quality is not scored by this categorical evaluation.

#### Reproduce the batch

Run the offline smoke test without paid calls. Add the live flag only to compare both configured providers on the full sample; that makes 30 live calls.

    uv run python -m tests.batch_smoke
    uv run python -m tests.batch_smoke --live --output outputs/batch-live-results.json

### Try a real model

Copy `.env.example` to `.env` (do not overwrite an existing configuration), then set either your OpenAI or Anthropic API key and a supported model ID. Do not commit the `.env` file.

```bash
cp -n .env.example .env
# Edit .env in your editor, then:
uv run python -m ticket_triage --live "I cannot sign into my account."
```

Live mode sends the ticket to the configured model provider and may incur API charges. Use synthetic tickets only. A model response is a **suggestion**, not an automated support decision. The tool does not connect to any ticketing system or perform any external action.

### Live-model smoke test

On December 15, 2026, both configured providers successfully classified the same synthetic billing ticket and returned schema-valid results with human review required.

| Model | Category | Priority | End-to-end elapsed time |
| --- | --- | --- | ---: |
| GPT-6.2 Sol | Billing | Medium | 5.48 s |
| Claude Sonnet 5.5 | Billing | Medium | 3.57 s |

Both suggested verifying the reported duplicate charge before taking action. The [smoke-test record](examples/live-smoke-test.md) includes the input and actual outputs. Timing is one locally measured CLI run per provider, including startup and network overhead; it is not a performance benchmark. Model availability depends on your API account.

### Tests

```bash
uv run python -m unittest discover -s tests -v
```

Tests cover synthetic fixture routing, input limits, schema validation, and the LangChain model interface with a test double. They do not measure live model accuracy. The keyword baseline is intentionally simplistic and not suitable for production.

### Concepts to study

- In `ticket_triage/triage.py`, compare the deterministic baseline to model-based classification.
- Trace the system and human messages passed to the LangChain model.
- Change the `TriageResult` Pydantic schema and update tests accordingly.
- Add ten new synthetic tickets that challenge ambiguous priority and overlapping categories.
- Compare live model predictions with expected labels; record mismatches without treating a small sample as a production benchmark.

Reference: [LangChain model documentation](https://docs.langchain.com/oss/python/langchain/models).

### Future labs

- Tool calling and agent workflows
- Document Q&A and retrieval
- Retrieval evaluation and larger labeled datasets
