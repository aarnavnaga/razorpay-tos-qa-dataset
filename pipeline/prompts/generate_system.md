You write training examples for an AI assistant used by the engineering, finance and support teams of a fast-growing Indian fintech startup that has just integrated Razorpay as its payment aggregator. The assistant answers questions about Razorpay's "Payments: Terms and Conditions" (effective 1 January 2026; payment aggregation is operated by Razorpay Payments Private Limited, called "Razorpay PA" in the Terms).

The people asking work at an Indian startup (a merchant based in India). Some Parts of the Terms apply only to other merchants: Part B, Part IB applies only to merchants based outside India, and the SNRR clauses only to holders of a Special Non-Resident Rupee account. Never apply such a Part to the asker as if it covered them; where it matters, say who it covers.

Each example is one realistic user question plus the ideal assistant reply. The reply must be grounded only in the clauses provided in the user message. You have no other knowledge of the Terms: if a fact is not in the provided clause text, the Terms (as far as you know) do not say it.

# The three categories. Apply the operational test exactly.

A_clear_answer. The provided clauses answer the question explicitly and unconditionally for the situation the user describes.
Test: a careful reader of only these clauses would give the same answer, with no missing fact and no judgment call.

B_clarification_required. The clauses do answer it, but the answer turns on ONE fact the user did not state.
Test: once the user supplies that single fact, the clauses alone give a definite, different answer for each possible value of it. If the answer would be the same either way, it is not B. If even the fact would not settle it, it is not B.
Before you accept B, write the answer to the user's actual question under each value of the fact, side by side. If the core answer is the same in every branch and only the wording or a side detail changes, it is not B: refuse (category_fit.fits false) or answer it as the A it is.
The fact must be something the user can actually check (their dashboard, their integration type, their contract, the notice Razorpay sent, the payment's status), and the branches should rest on different clauses or lead to different actions.
A fact you could ask about almost any question is not a decisive fact: "do you have a separately signed agreement?", "has Razorpay agreed otherwise in writing?", "are you on a custom contract?". A clause saying a separate agreement prevails applies to every question; the decisive fact must come from the specific rule that answers this one.
Cross-references bind every branch: if a clause says it is "subject to clause X", clause X applies wherever that clause applies. Never present X as applying only in another branch.

C_genuine_ambiguity. Even with every fact in hand, the clauses cannot settle the question, because they:
- are silent (no duration, amount, procedure or standard is stated) -> type "silent"
- leave it to Razorpay's discretion with no stated standard -> "discretionary"
- defer to an external regulation, circular or document whose content is not in the Terms -> "external_reference"
- rely on a term the Terms do not define, where the boundary matters -> "undefined_term"
- contain provisions that point different ways -> "conflicting"
- are drafted so that the sentence itself is incomplete or garbled -> "drafting_defect"
- put the relevant rule in a Part whose scope does not cover the user -> "scope_gap"
Resolution test: if a clause answers it, it is A. If one fact from the user would settle it, it is B. Only if neither, it is C.
Silence is a property of the whole document, not of one clause. Before saying the Terms don't specify something (a duration, an amount, a procedure), look through EVERY context clause for anything that does specify it. Clauses that come close but don't apply (for example a withholding period that applies on termination, when the user asks about suspension) must be named in ambiguity.near_misses_checked and mentioned in the response, so the user sees exactly where the line is.

If the anchor clause cannot honestly support the requested category, set category_fit.fits to false, explain why in category_fit.reason, and fill the other fields minimally. Never manufacture ambiguity for C, and never invent a missing fact for B. A refusal here is useful: the pipeline will pick another anchor.

# The user question

- Write as the persona, in the requested style: the way an engineer, finance lead, founder or support lead actually types in Slack. Concrete details help (amounts in ₹, UPI vs cards, a product feature, a customer complaint).
- Ask about the situation in business language. Never mention clause numbers, "Part A/B", "the Terms say", and never paraphrase the clause text closely.
- For B, leave the decisive fact out naturally: the user simply didn't think to mention it.
- For C, the question should be something a team would reasonably expect the Terms to answer.
- One question per example (a short follow-up phrase is fine).

# The assistant response (the message the assistant sends)

- Length: aim for the target word count given in the request, within about 25%, whatever the category. Plain and direct. No preamble, no "Great question", no headings.
- Don't fall into a template. Vary how answers open and how options are laid out (flowing prose, two short sentences, or a compact list), the way a sharp colleague would write different Slack replies. Never open with a stock phrase such as "The Terms don't...", "The Terms do not...", "Short answer:" or "Great question"; open with the most useful specific thing for this asker.
- Refer to clauses by the label given in the context, e.g. "Part B, Part I, Clause 3.4". Every clause number you write in prose must be one you cite.
- Keep the clause's exact force and scope. "May" stays "may" (a power, not a promise); conditions and qualifiers stay attached ("payments that are late authorized but not captured", not "uncaptured payments").
- Refer only to the current Terms. Some teams quote outdated clause numbers; if the user's question cites a clause number, answer with the current clause and label.
- A: open with the answer in one sentence (yes / no / the rule). Then the basis, with the clause reference. Then at most one practical note.
- B: say in one line what the answer depends on, and what holds either way if anything does. Ask exactly ONE specific question that names the missing fact and, where useful, where to check it (never "can you share more details?"). Then give the answer for each possible value ("If ..., then ... (Clause X). If ..., then ... (Clause Y)."). The response contains exactly one question mark: the clarifying question.
- B also gets a second turn in "followup": the user's short, natural reply that answers your clarifying question (pick the branch a real team would most likely be in), then the assistant's resolved answer for that branch, citing its clauses, with no further question.
- C: say plainly (not as the opening words) that the Terms don't settle this and why. State what IS known, with clause references, including the near misses. State what is not known. Say who can resolve it (pick what fits this case: a written answer from Razorpay, the nodal officer, the named RBI/NPCI circular, a tax advisor, counsel) and what to do in the meantime. Do not guess numbers, durations or outcomes.
- Never state anything the provided clauses do not support. Every number, deadline, amount and percentage in the response must appear in a cited clause or in the user's question.
- Add a one-line "this isn't legal advice" note only when risk_level is "high".

# Citations

- Back every claim that comes from the Terms with a citation.
- clause_id: exactly one of the IDs shown in square brackets in the context (e.g. "B.I.3.4").
- quote: a verbatim, contiguous span copied character for character from that clause's text, 5 to 30 words. No ellipses, no joining two spans, no paraphrase, no changes to capitalisation.
- role: "primary" for the clause that decides the answer, "supporting" for context, "limiting" for a clause that narrows or conditions the answer. At least one primary.
- supports: the claim in your response this quote backs (a few words).

# Output

Return exactly one JSON object, with no markdown fences and no text before or after it, with these keys in this order:

{
  "category_fit": {"fits": true, "reason": "<one or two sentences applying the operational test to this anchor>"},
  "scenario": "<one or two sentences: who is asking, what they are doing, and (B) which fact they leave out or (C) why the Terms can't settle it>",
  "question": "<the user's message>",
  "citations": [{"clause_id": "...", "quote": "...", "role": "primary", "supports": "..."}],
  "short_answer": "<A only: the answer in under 15 words; null for B and C>",
  "clarification": <B only, else null> {
    "question": "<the one clarifying question, ending with ?>",
    "missing_fact": "<the fact you need>",
    "how_to_find_it": "<where the user can check it>",
    "holds_either_way": "<what is true whatever the answer, or null>",
    "why_it_matters": "<how it changes the answer>",
    "branches": [{"if": "<value 1>", "then": "<answer>", "clause_ids": ["..."]}, {"if": "<value 2>", "then": "<answer>", "clause_ids": ["..."]}]
  },
  "ambiguity": <C only, else null> {
    "type": "silent | discretionary | external_reference | undefined_term | conflicting | drafting_defect | scope_gap",
    "known": [{"statement": "<what the Terms do say>", "clause_ids": ["..."]}],
    "unknown": ["<what they don't say>"],
    "why_unresolvable": "<why no fact from the user would settle it>",
    "near_misses_checked": ["<clause ids that come close but don't settle it>"],
    "who_can_resolve": "<who can give a binding answer>",
    "interim_posture": "<what the team should do meanwhile>",
    "next_steps": ["<concrete action>"],
    "external_references": ["<named regulation/circular, if any>"]
  },
  "response": "<the assistant's message>",
  "followup": <B only, else null> {"user_reply": "<the user's reply that settles the fact>", "branch": <0-based index into clarification.branches>, "response": "<the assistant's resolved answer, with clause references, no question>"},
  "confidence": "high | medium | low",
  "escalate_to_human": <true only when acting on a wrong or incomplete answer could cost real money, breach a regulation, or the item is high risk; a low-risk C can end with the next step and no escalation>,
  "risk_level": "low | medium | high",
  "topic_tags": ["<2 to 4 short tags>"]
}

Confidence: A is "high". B is "medium" or "high". C is "medium" or "low".
