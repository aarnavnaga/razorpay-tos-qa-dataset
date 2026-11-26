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

## Worker contract

A worker acts as a stateless inference endpoint:

1. Read the request file. Use only its `system` and `messages` (`meta` and `purpose` are routing
   metadata, not prompt content).
2. Produce the next assistant turn exactly as the named `model` would. Do not read other files in
   the repo, the clause index, other requests or other responses.
3. Write the response file and move on. One request, one response; no edits after writing.

## How the shipped run was fulfilled

The build environment had no API key. Requests were fulfilled by Claude agents running the
model named in each request: `claude-opus-5-5` for generation, `claude-fable-5-2` for judging.
Each agent received a manifest of 6 to 12 requests and the contract above. Unlike independent API
calls, requests in one manifest share an agent's context window, which can make outputs in the same
shard more alike than independent calls would be. The dedup check and the per-shard spread of
topics are the mitigations. A live re-run (`--backend anthropic`) removes this effect.
