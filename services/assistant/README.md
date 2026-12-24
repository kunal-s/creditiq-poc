# Case assistant

A user asks a question about **one open case**. The assistant reads that case's data from the engine, with the
user's own sign-in, and answers with its sources and a confidence. It is an API only: there is no screen.

- One AI agent with nine read-only tools (`config/tools.yaml`). It never writes to the engine.
- Each tool reads one engine route. A user gets only the tools their role may read.
- Code, not the model, works out every figure (`config/ratios.yaml` for ratios the engine does not give).
- Every number in the answer is traced back to a tool result; that sets the confidence (high, medium or low).
- Aadhaar, Virtual ID, PAN, GSTIN and DIN are masked before anything is sent to the model or stored.
- Chats are kept. A follow-up sends the last 6 answers of the same chat, never another chat's, never another case's.

## Setup (once)

```sh
cd services/assistant
python3.12 -m venv .venv
.venv/bin/python -m pip install pip-tools   # if the venv has no pip: python3.12 -m ensurepip first
.venv/bin/pip-sync requirements.txt
```

## The model: Azure OpenAI

`config/llm.yaml` names the model. It is set to the bank's Azure OpenAI resource:

| Key | Value |
|---|---|
| `provider` | `azure` |
| `base_url` | `https://rbl-credit-iq-south-india.services.ai.azure.com/openai/v1` (the v1 API: no api-version) |
| `deployment` | `gpt-4.1-mini` (the name the model was deployed under; sent as the request's model) |
| `model` | `gpt-4.1-mini` (the model's own id, for the call log and prices) |
| `api_key_env` | `AZURE_OPENAI_API_KEY` |

The key itself is never in a file in this folder. It is in `workflow/private/azure.env` as `AZURE_OPENAI_API_KEY=...`
(git-ignored, readable only by its owner); `scripts/start.sh` passes it on in `record` and `live` modes. The
environment variable, if set, wins. While `base_url` has a placeholder, no model call is made.

Only `temperature` and `seed` are sent besides the model, the messages and the tools.

## Model modes (`ASSISTANT_MODEL_MODE`)

| Mode | What it does |
|---|---|
| `replay` (the service's default) | Answers only questions already recorded. Never calls the model. A new question gets `model_unavailable` (the log line says `"why": "no_recording"`). |
| `record` (what `./scripts/start.sh` uses unless `ASSISTANT_MODEL_MODE` is set) | Uses a recording when there is one; else calls the model once and stores the answer. |
| `live` | Always calls the model; stores nothing. |

Recordings can be moved between data roots:

```sh
PYTHONPATH=. .venv/bin/python -m assistant.cli export-recordings /path/recordings.json
PYTHONPATH=. .venv/bin/python -m assistant.cli import-recordings /path/recordings.json
```

## Run

```sh
CREDITIQ_DATA_ROOT="$PWD/../../workflow/data" PYTHONPATH=. .venv/bin/python -m assistant.cli serve
```

It listens on `127.0.0.1:8020` (`ASSISTANT_PORT`) and reads the engine at `http://127.0.0.1:8010`
(`ASSISTANT_ENGINE_URL`). Its data (chats, call log, recordings) is in `$CREDITIQ_DATA_ROOT/assistant/`.

## Ask a question (curl)

Sign in to the engine first, and use that session's token:

```sh
TOKEN=$(curl -s -X POST http://127.0.0.1:8010/api/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"<user from config/roles.yaml>","password":"<auth.demoPassword>"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')

curl -s -X POST http://127.0.0.1:8020/chat -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"case_id":"BBG-2026-000021","question":"What is the current ratio for the last two years?"}'
```

A follow-up in the same chat: add the `chat_id` the first answer gave.

```sh
curl -s -X POST http://127.0.0.1:8020/chat -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"case_id":"BBG-2026-000021","chat_id":"c_...","question":"And how does it compare with the norm?"}'
```

The chats of a case, and one chat's turns:

```sh
curl -s "http://127.0.0.1:8020/chat/history?case_id=BBG-2026-000021" -H "Authorization: Bearer $TOKEN"
curl -s "http://127.0.0.1:8020/chat/history/c_..." -H "Authorization: Bearer $TOKEN"
```

`postman/case-assistant.postman_collection.json` has the same requests for Postman. Import it with
`postman/case-assistant.postman_environment.json`, fill in `email` and `password` (the test copy's seeded user),
and run "Sign in (engine)" first: it sets `token` for the other requests. Never save a filled-in environment.

### The answer

```json
{
  "chat_id": "c_…", "message_id": "m_…",
  "case": {"id": "BBG-2026-000021", "product": "BBG", "label": "Asking about BBG-2026-000021"},
  "answer": "The current ratio is 1.34 in FY2026 and 1.21 in FY2025.",
  "explanation": "From the spread: current assets over current liabilities.",
  "cannot_answer": false,
  "sources": [{"ref": "R1", "tool": "calculate_ratio", "items": [{"document": "D2", "page": 4}]}],
  "confidence": "high", "notes": [], "warning": null,
  "tools_used": ["calculate_ratio"], "rounds": 2
}
```

`D2` is the document's number in the case's document list (the order the case card shows). `rounds` counts the
model's steps for this answer: each round of tool calls, and the answer itself. `notes` come only with a
`medium` answer (why it is not `high`), and `warning` only with a `low` one.

`cannot_answer` is also set by code when tools were called and none of them found data for the question, whatever
the model's flag said. Money is written as the tools give it, such as `₹25,04,979 (0.25 cr)`.

A question that the model's safety filter blocks (Azure answers it with a content-filter error) is not an error:
it gets status 200 with the fixed reply `messages.refused` from `config/runtime.yaml`, `cannot_answer: true`, no
sources. Asking it again gets the same reply.

### Errors

Every error has `{"error": "<code>", "message": "<words for the user>"}`.

| Status | Code | When |
|---|---|---|
| 400 | `question_empty`, `question_too_long`, `case_missing`, `bad_request` | the request itself |
| 401 | `not_signed_in` | no token, an expired one, or a sign-out during the turn |
| 403 | `no_access` | the role cannot read cases, or the model usage |
| 404 | `case_not_found`, `chat_not_found` | not there, or not this user's |
| 409 | `chat_other_case`, `chat_busy` | the chat is another case's, or still answering |
| 413 | `request_too_large` | a request body over 64 KB |
| 429 | `too_many_questions` | more than 6 a minute or 200 a day |
| 502 | `engine_unavailable` | the engine did not answer |
| 503 | `model_unavailable`, `model_out_of_credit`, `model_rate_limited` | the model could not answer |
| 504 | `timeout` | the turn took longer than 90 seconds |
| 500 | `internal_error` | anything unexpected |

## Limits (`config/runtime.yaml`)

Per question: at most 5 tool calls (`max_tool_calls`, 1 to 10), 4 rounds of tool calls, 6 model calls and
10,000 tokens (`max_tokens_per_question`, input + output, cached input included). A tool result is cut to 8,000
characters; a question is at most 2,000 characters; 6 questions a user a minute and 200 a day.

A limit never leaves a question without an answer. Before each model call the assistant estimates its size (the
last call's input tokens, plus a quarter of the new characters, plus 400 for the reply). When the tool calls are
used up, or the estimate would take the question past its token budget, it turns the tools off and makes one
last call that answers from the results already collected. That last call is always made, so a question can end
a little over the budget. When something was held back (a tool call refused, or the rounds or tokens used up) the
answer carries the note "may be incomplete"; using exactly the allowed tool calls is not held back.

Every model call carries about 4,300 tokens of instructions and case card, so a question with one round of tools
spends about 10,000. On a 15-question test (24 Dec) the 10,000 budget stopped 8 questions before their second
look; 20,000 stopped none, with the same answers right.

## Trace: how a question was answered

Every question keeps a trace, in the same transaction as its answer (`traces` table, append-only): each model
call in order (round, tools on or off, tokens in / cached / out, time, recorded or live, what it returned: tool
calls or an answer, and what it was sent since the step before; the instructions are named by configuration
version, not copied), each tool call (input, status, time, result size), the limit that stopped it, and the
answer check's confidence and notes. `trace.keep_messages: false` keeps the steps without what was sent.

```sh
# the latest questions, with their tool calls, tokens and the limit that stopped them
PYTHONPATH=. .venv/bin/python -m assistant.cli trace --last 20 [--case BBG-2026-000029]
# one question, step by step (--messages adds what each call was sent; --json the whole trace)
PYTHONPATH=. .venv/bin/python -m assistant.cli trace m_01... [--messages] [--json]
# over the API, for the user who asked it (404 for anyone else)
curl -s http://127.0.0.1:8020/chat/trace/m_01... -H "Authorization: Bearer $TOKEN"
```

The `turn` log line names the `message_id` and adds `tokens` and `stopped_by`; each step is also logged as a
`step` line with the same `message_id`. Neither carries the question or the answer.

## Tuning

Every change below is configuration or code under review: nothing learns while it runs. A change to the
instructions, a tool's description or the model settings changes every request, so recorded answers no longer
replay; ask the question set again (in `record` mode) after it.

| What you see | Where to change it |
|---|---|
| It answers something it should refuse, or the wrong part of a chat | the rules in `config/prompts/agent.md` |
| It picks the wrong tool, or the wrong arguments | that tool's `description` in `config/tools.yaml` |
| A ratio's method or a ratio the engine does not give | `config/ratios.yaml` |
| An answer is cut short, or questions per user | `limits` in `config/runtime.yaml` |
| A fixed reply or a note shown with an answer | `messages` and `notes` in `config/runtime.yaml` |
| A tool reads the wrong data or gives too little | the tool's code in `assistant/tools/`, with a test |
| A wrong figure passes, or a right one is marked unsure | the answer check, `assistant/check.py`, with a test |
| The model itself | `config/llm.yaml`: `deployment`, `model`, `temperature`, `seed` |

**Proving a change.** Write each question with its true answer in a question set (the shape of
`eval/run_eval.py`'s default set: `question`, `truth`, `tools`, `expect`), then ask it of a running assistant:

```sh
PYTHONPATH=. .venv/bin/python eval/run_eval.py --assistant http://127.0.0.1:8020 --questions <set.yaml> \
  --token-file <file holding a test user's session> --report <report.md> --answers <answers.json>
```

Each line says PASS, FAIL (with the reason) or GAP (the engine does not give the figure). Read the answers, not
only the marks: the marks check that the true figures are there, not that the words are right.

**Fine-tuning the model.** Not needed so far: every wrong answer found in testing was fixed by the instructions,
a tool or the check. If it is wanted later, the training examples are the reviewed answers kept by the assistant
(question, tool calls, tool results, final answer; only the ones a person marked right). A tuned model is
deployed under a new deployment name, which goes in `config/llm.yaml` as a new published version; then the whole
question set is asked again and compared with the model before it. Keep personal data (names, PAN numbers,
account numbers) out of the examples.

## Checks

```sh
npm run test:assistant   # from the repo root: the tests, with coverage at least 80%
npm run lint:assistant   # import contracts, and the configuration
```

The tests use a fake engine and a scripted model (`tests/fakes.py`): no real data and no model calls.
