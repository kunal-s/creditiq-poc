# Case assistant: what it is given, and how to see it

How a question reaches the case assistant (`services/copilot`), what it may read, and where every turn is recorded.
Configuration is in `services/copilot/config/`; the engine routes are in `engine/api.py`.

## 1. What the screen sends

`POST /chat {message, session_id?, context}` with the user's bearer token. The context is `{case_id}`, or
`{case_id, document_id}` while a document is chosen with the "+" beside the question box (`CaseAssistant.tsx`). Any other
key is dropped (`host.yaml` `context_keys`). Choosing another document starts a new conversation, so answers never mix
two documents. The token is checked against the engine's `GET /api/auth/session` and sent on every tool call, so the
engine's own permissions and case scoping apply to everything the assistant reads.

## 2. How the router picks a use case

One model call (`router` in the call log) sees `prompts/router.md`, the catalogue of use cases (id, title, examples,
slot names) and the message; nothing from the case. The four use cases about one document (`ask_document`,
`document_figures`, `document_ratio`, `document_trend`) are in the catalogue only while `document_id` is in the context,
with the line `runtime.yaml` `router.context_notes.document_id`; the id itself is never sent, so a recorded answer
replays for any document. The model returns a use case, a confidence and slot values. Code then decides:

| Router answer | Outcome |
|---|---|
| No use case, or one not offered | Decline (`messages.decline`) |
| Confidence under 0.6 (`router.confidence_threshold`) | With a document chosen: `ask_document` (`router.context_fallbacks`); without: one clarifying question |
| The user lacks the use case's permissions | `messages.forbidden` |
| A case number other than the open one | `messages.context_case_differs` (the open case wins) |

## 3. Which tool calls which engine route

| Tool (`tools.yaml`) | Engine route | Engine permission | Use cases |
|---|---|---|---|
| `get_rejection_reasons` | `GET /api/cases/{case_id}/rejections` | `case.read` | explain_rejections, draft_followup_email |
| `get_additional_information` | `GET /api/cases/{case_id}/additional-information` | `case.read` | additional_information |
| `calculate_ratio` | `GET /api/cases/{case_id}/spread`, then `compute.py` | `output.read`, assessment open | calculate_ratio |
| `get_document_content` | `GET /api/cases/{case_id}/documents/{document_id}/content` | `data.read` | ask_document, document_figures |
| `calculate_document_ratio` | the same route, then `compute.py` | `data.read` | document_ratio |
| `get_document_trend` | the same route, then `trend.py` | `data.read` | document_trend |
| `send_customer_email` | `POST /api/cases/{case_id}/messages` | `message.send` | send_followup_email, only after the user presses Send |

`case_id` and `document_id` are filled from the context, never by the model. `draft_email_from_answer` calls no tool: it
writes from the conversation's previous answer. Every ratio, change and total is worked out by code (`compute.py`,
`trend.py`, the engine); the model only words the result, and a figure in its reply that no tool returned is refused.

Guards on a turn (`copilot/tools.py`, `copilot/runner.py`):

- The host is asked once per lookup. If the model asks again for the same lookup (including one made before it was
  asked), it is handed the same answer once more and told to reply from it; a third ask ends the turn ("the same lookup
  would have been repeated"). A lookup made before the model that fails ends the turn without a model call.
- A document with no figures to compare (one month or one year only) gets the trend tool's configured reply
  (`tools.yaml`, `trend.none_found`) instead of the general "could not complete the request".
- A ratio year that could not be worked out has an empty status: only a year with a result is confirmed or not.
- A host that cannot be read (an error or no answer in time) is said as that, with "try again in a moment"
  (`runtime.yaml`, `messages.reasons.unavailable`), not as nothing found.
- When the model cannot be asked (`copilot/model_errors.py`, the same kinds in the engine and the document service):
  an account with no usage left (a 429 whose code or type names it, or whose message says no credits remain) is a
  quota, never waited on, and the person is told at once that an administrator needs to restore it. A per-minute
  limit is waited out only when the wait is short (`llm.yaml`, `retry.max_wait_s`, 15 s for the assistant); a longer
  wait asked for fails at once with "busy, try again in a minute", since a person is waiting on the answer.

What a question sends to the model (FRD F-23A.8). The first call (the router) gets the question, the list of use
cases and, after the first question, the previous question (`runtime.yaml` `router.previous_note`); never the document.
When the use case's tool takes nothing from the model (the chosen document's content or trend, the case's rejections),
`runner._look_up` makes the lookup before the model is asked and gives its answer to the model as that tool's answer,
ahead of the question: one model call instead of two. The model then gets, in this order:

1. its instructions (the role and the use case's prompt), the same on every turn of that use case;
2. what the lookups returned: for a document question, the document's fields, tables and page text (cut to
   `config/app.yaml` `document_content`: 15 pages, 24,000 characters); for a trend, only the table the code worked out;
3. the conversation's earlier questions and answers (`runtime.yaml` `session.history_turns`, 6, capped by
   `history_token_limit`), oldest first;
4. the question; when a lookup's answer stands between the instructions and the question, the use case's instructions
   are given again just before it (a long document otherwise pushes them out of the model's attention).

Everything before the question is the same on every turn of the use case, so the start is shared from turn to turn. The provider keeps the processed start
of a recent prompt (its prompt cache: minutes on this model, up to an hour) and reuses it, so the document is not
processed again for a follow-up. Every request about one case and document carries the same `prompt_cache_key`
(`llm.yaml` `prompt_cache.key: context`: a hash of the two ids, no names). `cached_tokens` in `model_log` shows what was
reused. A ratio's tool takes the ratio from the model, so that use case still asks the model first.

The document is still read from the engine on every question (nothing of it is kept by the assistant between
questions), and sent again: the provider's cache is what spares the work. In record mode a question whose request is
the same as one already answered (same words, same document content, same earlier turns, same configuration) is
answered from the stored answer, with no model call.

Pictures of an answer (`copilot/trend.py`, `copilot/compute.py`, `ui/src/Charts.tsx`): the trend and ratio tools return
`charts` beside their rows: a bank statement's months as columns (credits, debits) and a line (closing balance), the
lines of statements as one bar per percentage change, a ratio as a column per year. `tools.py` takes them out of the
tool result before the model sees it (`ToolResult.charts`), the runner attaches them to the answer and the message
kept in `messages.payload`, and the panel draws them above the table. The figures are the amounts as shown in the
table, so a chart and its table always agree. The host titles each chart by its id (terminology `assistant.chart`).

## 4. What one document's read returns

`engine/document_content.py`, contract `engine/contracts/document_content.py`:

| Part | Content |
|---|---|
| `document`, `identified`, `type_names` | The type, or "Not identified" (then nothing in it is confirmed) |
| `fields` | Each field and table row read, with value as printed, page, line and status (confirmed or not confirmed) |
| `pairs`, `tables` | What the document prints that no field holds, with pages; never confirmed |
| `figures` | Statement lines by year (the spread's shape), each cell with page and status; read from the page text when the document is not identified |
| `months` | A bank statement only: credits, debits, their counts, the balance on each month's last entry, pages, status; returned cheques only for a reader with `output.read` while the assessment is open |
| `pages`, `page_text` | The page text and whether it is complete, cut, none or unavailable |

Caps: page text stops at `config/app.yaml` `document_content` (15 pages, 24,000 characters); the tool keeps only its
`result_fields` and cuts any list longer than `row_limit` (300), marking the result `truncated`.

## 5. Where page text comes from

The engine keeps no copy. It asks the document service (`services/ingestion`) for the pages it read when the file was
processed: `GET /v1/page-text?case_ref&sha256&first&last` (at most 200 pages a call), through `engine/ingest_client.py`.
If the service is down, the read still answers, with `page_text: unavailable`.

## 6. How to see a conversation

Everything is in the assistant's store, `$COPILOT_DATA_DIR/copilot.sqlite3` (by default
`$CREDITIQ_DATA_ROOT/copilot/copilot.sqlite3`, so `workflow/data/copilot/copilot.sqlite3` for the team's app):

| Table | Holds |
|---|---|
| `sessions` | Each conversation: the `context` the screen sent, the use case and slots in force, the pending draft |
| `messages` | Each message and answer: text, ending (`terminal`) and `payload` (table, sources, follow-ups) |
| `trace` | Append-only, per turn: `route` (kind, use case, confidence, slot names), `tool_call` (tool, arguments, outcome), `offer`/`propose` (drafts), `terminal` |
| `llm_calls` | In `record` mode, each request sent to the model (instructions, message, tool results it saw) and its answer, by `request_key` |
| `model_log` | Append-only, one row per model call: `task` (router or runner), `source` (live or replay_hit), status, tokens, latency; `run_id` is the turn |

The latest conversation, turn by turn, with its model calls (from the repository root):

```sh
.venv/bin/python - workflow/data/copilot/copilot.sqlite3 <<'EOF'
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
sid, context = db.execute("SELECT session_id, context FROM sessions ORDER BY updated_at DESC LIMIT 1").fetchone()
print("context:", context)
for row in db.execute("""
    SELECT t.turn_id, t.event, t.detail FROM trace t WHERE t.session_id = ? ORDER BY t.seq""", (sid,)):
    print(*row)
for row in db.execute("""
    SELECT run_id, task, source, status, input_tokens, output_tokens, latency_ms, request_key FROM model_log
    WHERE run_id IN (SELECT DISTINCT turn_id FROM trace WHERE session_id = ?) ORDER BY at""", (sid,)):
    print(*row)
EOF
```

To read exactly what the model was given for one call, look up its `request_key` in `llm_calls` (`request` column).
The store holds case content: read it where it is, and never copy it into the repository.
