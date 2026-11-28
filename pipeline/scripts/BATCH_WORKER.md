# Batch backend: request/response exchange

`--backend batch` never calls a model itself. Each LLM call the pipeline cannot answer from the
cache is written to `runs/batch/requests/<key>.json`:

```json
{"key": "<sha256 of model+system+messages+temperature+max_tokens+seed>",
 "model": "claude-opus-5-5", "system": "...", "messages": [...],
 "temperature": 0.8, "max_tokens": 3000, "seed": 123, "purpose": "generate:A-03:B.I.4.4:a0", "meta": {...}}
```

A worker fulfils a request by writing the assistant's reply, verbatim, to
`runs/batch/responses/<key>.txt`. The orchestrator then attributes the shard's responses to the model
and worker that produced them:

```
python -m rtq batch-record --shard shard_03 --worker gen-w03 --model claude-opus-5-5
```

which appends `{"key", "fulfilled_by", "worker", "fulfilled_at"}` lines to
`runs/batch/responses/_fulfilment_<worker>.jsonl`. A response with no attribution is treated as still
pending and is never cached. (A `<key>.json` with `{"key", "content", "fulfilled_by", ...}` is also
accepted, e.g. from a Message Batches results file.)

Re-running the same stage then moves each response into the content-addressed cache
(`.cache/llm/responses/`) and continues. Keys bind a response to the exact prompt: a response
whose key does not match its request is rejected.

`python -m rtq batch-status --shards N` splits unfulfilled requests into N manifests under
`runs/batch/manifests/` so N workers can run in parallel.

## Isolated worker shards (how the shipped run was executed)

```
python -m rtq generate --backend batch            # queues requests, exits 3
python -m rtq batch-shard --prefix generate --size 5
#   -> /home/claude/shards/generate-NN/req_01.json ... (only "system" + "messages": no keys, ids or labels)
#   -> runs/batch/shard_maps/generate-NN.json      (orchestrator-only mapping req_NN -> request hash)
# a worker writes resp_NN.txt next to each req_NN.json (prompt: scripts/WORKER_PROMPT.md)
python -m rtq batch-collect --shard generate-03 --worker gen-w03 --model claude-opus-5-5
python -m rtq generate --backend batch            # picks responses up, validates, queues repairs
```

Sharding keeps workers from seeing anything that could bias them:
- generation shards hold at most 2 requests per category and never two on the same topic;
- judge shards never hold two requests about the same example, so the blind classification, the
  rubric pass, the stability re-run and the deliberately corrupted copies of one example are always
  judged by different workers, and no worker can compare an original with its corrupted copy;
- prompts carry no run tags; corrupted copies and re-runs differ from originals only by seed.

## Worker contract

A worker acts as a stateless inference endpoint (full prompt: scripts/WORKER_PROMPT.md):

1. Read the request file. Use only its `system` and `messages`.
2. Produce the next assistant turn exactly as the named model would. Do not read other files (repo, clause
   index, other requests or responses, web).
3. Treat every request as an independent conversation; never revise a response after writing it, never run
   validators or tests on it, and treat an honest "this anchor doesn't fit the category" as a valid answer.

## Limits of this setup (stated plainly)

- Sampling parameters (temperature, seed) are recorded in every request but are not enforced by an agent
  worker; `sampling_enforced` is false for every batch-fulfilled call in the manifests.
- Requests in one shard share a worker's context window, unlike independent API calls. Shards are small
  (about 5) and content-balanced, and the report compares mean judge scores across shards as a check.
- Workers were instructed, not sandboxed. A live re-run with `--backend anthropic` removes all three caveats.
