# Live smoke test — December 15, 2026

Synthetic input: I was charged twice for my monthly subscription. Both charges appear on my statement, and I need help correcting the duplicate charge.

Expected: billing, medium priority, human review required. No customer records or secrets were sent.

## OpenAI: gpt-6.2-sol

Elapsed time: 5.48 seconds; process exit code: 0.

```json
{
  "category": "billing",
  "priority": "medium",
  "summary": "The customer reports two charges for the same monthly subscription on their statement and asks for the duplicate charge to be corrected.",
  "suggested_action": "Have the billing team compare the two charges with the subscription's billing records to verify whether one is a duplicate.",
  "needs_human_review": true
}
```

## Anthropic: claude-sonnet-5-5

Elapsed time: 3.57 seconds; process exit code: 0.

```json
{
  "category": "billing",
  "priority": "medium",
  "summary": "Customer reports being charged twice for their monthly subscription, with both charges visible on their statement. They are requesting help correcting the duplicate charge.",
  "suggested_action": "Have a billing team member review the account's payment history to verify whether a duplicate charge occurred, then follow the standard process for correcting confirmed duplicates and update the customer.",
  "needs_human_review": true
}
```

Both matched the expected labels. The Anthropic response additionally proposed following the standard correction process if a duplicate is confirmed. Neither claimed a refund had been executed.

Limitations: one ticket and one run per model. The timing includes local process startup, provider requests, network latency, and parsing. This is evidence of end-to-end integration, not statistically meaningful evidence of model accuracy, comparative latency, or cost.
