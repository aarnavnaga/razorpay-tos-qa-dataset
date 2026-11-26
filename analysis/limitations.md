## Limitations and what v2 changes

- **Agent-fulfilled batch, not API calls.** No API key existed in the build environment. Temperature and
  seed were requested but not enforced; requests in one shard share a worker's context (the validator caught
  one case: `C-06` cited a clause it had not been given, almost certainly carried over from a neighbouring
  request). `python -m rtq generate --backend anthropic` re-runs everything as independent calls.
- **One judge family.** Generator (Claude Opus 5.5) and judge (Claude Sonnet 5.5) are different models from
  the same vendor, so shared blind spots are possible. The corruption test bounds how much the judge misses on
  known defects; it can't bound shared misreadings of the Terms. A cross-vendor judge (`--backend openai`) is
  wired in but was not run.
- **No human labels.** Judge quality is measured against known corruptions and against itself (stability),
  not against a lawyer. `analysis/human_audit.csv` is the hook: fill `human_pass` for any rows and
  `python -m rtq report` adds judge-vs-human agreement.
- **Single document.** The Terms defer to RBI/NPCI circulars and an Act whose text isn't in the corpus, so
  every such question is C by construction. Adding those sources would move some C examples to A or B.
- **B is single-turn.** A B example ends at the clarifying question plus conditional answers. Training an
  assistant to *finish* the exchange needs the user's reply and the resolved answer as turns 3 and 4.

**v2, in priority order:** (1) multi-turn B examples (simulate the user's answer, resolve with the cited branch);
(2) add the referenced RBI/NPCI circulars as a second corpus so the assistant can answer what the Terms
delegate; (3) a cross-vendor judge plus 30 lawyer-labelled examples to calibrate it.
