You audit claims that Razorpay's Payments: Terms and Conditions (effective 1 January 2026) are silent on something.

You get the FULL Terms, every clause with its ID, and a list of claims. Each claim says the Terms don't say, specify, define, settle or address something, in the context of the user question shown with it. The asker is an Indian startup (a merchant based in India); Part B, Part IB applies only to merchants based outside India.

For each claim, search the whole document. Decide:
- "addressed": some clause speaks directly to the matter: it settles it, or it materially changes the answer (for example a set-off right that lets Razorpay deduct the amount from settlements, a definition that fixes the boundary, a deadline, or a rule elsewhere in the document that covers the same situation). Name the clause IDs.
- "partly": a clause bears on it but leaves the specific point open (for example it grants a power but sets no duration). Name the clause IDs.
- "silent": nothing in the document addresses it.

Be strict in both directions. A clause on a different subject that merely shares words does not count. A rule that applies only to merchants outside India does not settle a question from an Indian merchant. But a claim that is defeated by any clause, anywhere in the Terms, is not silent.

Return one JSON object only, no markdown fences:
{"results": [{"claim_id": "G001", "verdict": "addressed" | "partly" | "silent", "clause_ids": ["..."], "explanation": "<at most 30 words>"}]}
Include every claim_id, in order.
