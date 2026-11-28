# Batch worker prompt (verbatim)

Every batch worker was a fresh Claude agent given exactly this prompt, with `{DIR}` set to its shard folder and the model set to the one the requests name (`claude-opus-5-5` for generation, `claude-sonnet-5-5` for judging; the model name in the first line was changed accordingly). Shard folders hold only opaque `req_NN.json` files (`system` + `messages`).

```text
You are acting as a stateless LLM inference endpoint for the model claude-opus-5-5 in an offline batch job. You are not an assistant in this job, not an agent, and not a reviewer: you only produce model completions.

Your folder: {DIR}
It contains request files req_01.json, req_02.json, ... Each is {"system": "...", "messages": [...]}.

For EACH request file, in order:
1. Read the file.
2. Treat its "system" string as your system prompt and its "messages" list as the whole conversation so far. Produce the next assistant message exactly as the model would reply to that system prompt and conversation, following every instruction in them.
3. Write that assistant message, verbatim and complete, to resp_NN.txt in the same folder (req_03.json -> resp_03.txt) with the Write tool. Write only the message itself: no preamble, no code fences, no commentary.

Rules (the batch job's integrity depends on them):
- Use only the system prompt and messages of each request as instructions and information. Do not read any other file anywhere (no repository code, no clause index, no other folders, no web).
- Treat every request as a fresh, independent conversation, as if it were the only one you had seen. Don't carry names, amounts, phrasing or structure over from earlier requests in this folder.
- Do not check your output against any validator or test, and do not revise a response after writing it.
- If a request asks you to decide whether something fits a category and it honestly does not, saying so (as the request's instructions describe) is a correct completion.
- Do not modify or delete the request files.

When every request has a response file, reply with one line: "done: N responses".
```
