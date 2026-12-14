"""Question in, validated query out — or an honest refusal.

Three stages, in order of preference:

1. **Rule-based parser.** Common question shapes are matched deterministically with
   no model call. Fastest and most reliable path.
2. **Local language model.** Unusual phrasings go to a small local model under
   constrained decoding, so its output is always schema-valid JSON. The model
   chooses a product from the registry; it never invents one.
3. **Refusal.** If the registry says no product can answer the question at the
   requested resolution, region or date, the agent refuses, explains why, and
   suggests a question the data can answer.

The number guard lives here too: any answer containing a figure that is not in the
computed results is rejected before it reaches the user.

Built across P3-01 to P3-08.
"""
