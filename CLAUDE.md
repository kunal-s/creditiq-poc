# CreditIQ, RBL Bank instance: working rules

This repository is the RBL Bank instance of CreditIQ. One app serves two products, chosen when an appraisal is created: business banking for the Business Banking Group (BBG) and loan against property (LAP). It was cloned from the generic product. The generic repository must never be modified.

## Read first

- **Business banking: `docs/functional-requirements.md` governs the build** (since 2026-09-29). It lists features F-00 to F-27 in build order, each traced to the PoC test plan (TC-01 to TC-31, C1 to C9). Where it differs from anything in `workflow/docs/`, it wins.
- **Loan against property: `docs/lap-functional-requirements.md` governs LAP** (L-01 to L-34). It extends the business banking FRD. LAP code is in `engine/lap/`; its configuration is `config/lap_*.yaml` and the `lap:` blocks of `config/cam.yaml` and `config/policy.yaml`.
- Screens, services and the configuration store are shared by both products: a change to shared code must leave the other product's behaviour unchanged, and its tests show that.
- Background only, load when a feature needs it: `workflow/docs/` (git-ignored, so its contents differ from clone to clone) holds the earlier plans, handoff notes, reference reports and the document-intelligence reviews (`workflow/docs/reviews/`); `docs/` holds the logic notes (cross-verification, policy norms, outputs and CAM, LAP checklist parameters).
- Work feature by feature in the FRD's order and stop for the user's sign-off at every phase boundary.
- Frontend work follows the project skills in `.claude/skills/`: `creditiq-ui` to design and build (tokens, the pale-tint colour rule, components, copy, tests) and `creditiq-ui-audit` to review before hand-back (`.claude/skills/creditiq-ui-audit/scripts/ui_check.py` for the mechanical checks).

## Hard rules

1. **Work stays inside the clone.** Code, data, captures, notes and temporary files stay in this repository (private material under the git-ignored `workflow/`) or in `/tmp` for scratch. Bank source material kept outside the clone (the scope documents and call transcripts) is read-only: read it where it is and never copy it in. Where a clone has copies of the FRD and the brief's OCR text, they live in `workflow/docs/reference/source/`.
2. **Push only to a remote the user names, never to the generic repository.** The generic CreditIQ repository syncs to an external hosted editor; where a clone has it as a remote (usually `upstream`), push to it stays disabled.
3. **Private material never enters git.** It all lives under the git-ignored `workflow/`: the stakeholder-name list and API keys (`workflow/private/`, mode 700), route captures (`workflow/captures/`; pre-strip ones contain removed names), copies of source documents (`workflow/docs/`), and all case data (`workflow/data/` is the default `CREDITIQ_DATA_ROOT`; RBL case files in `workflow/data/cases`, mode 700). Never `git add -f` anything under `workflow/`. **Never run `git clean -x` or `-X`**: it deletes ignored files, which would wipe the data root and the audit ledger. Never read `.env` values into a conversation.
4. **Configuration governs behaviour; nothing learns at runtime.** Pipeline, review and harness code must not be able to import the configuration writer (add each new runtime package to `.importlinter`). Only the command line and `engine/admin_config.py` (the Administrator's publish from the Administration screen, F-00.6) reach it. An administrator's publish creates a new immutable version; nothing is edited in place.
5. **No wall clock in rules.** Age and window checks use the case's fixed `as_of` date.
6. **Determinism is record and replay** of model responses. The only sampling parameters sent to a model API are those named in the published configuration (`config/ingestion/llm.yaml`: `temperature` and `seed`); any other is refused. A fresh live call is not repeatable even then: only a recorded answer is.
7. **Extraction is per document and context-free.** Never normalise an identifier toward another document's value.
8. **Generated documents** never describe their own defects, never name a real company or lender in a planted finding, never imitate a government seal, emblem, QR code or security feature, and carry only the single-line footer (no watermark).
9. **Nothing on screen may read as anything other than a working system at the bank**: no references to people at the bank, to meetings or to requirement rationale, and none of the excluded terms (FRD principle 11; `npm run check:terms`). Every label comes from the terminology configuration.
10. **Licences**: no AGPL, GPL or LGPL runtime dependencies (for example PyMuPDF, Ghostscript, OCRmyPDF, img2pdf, docxtpl, python-Levenshtein).
11. **Configuration follows the existing template.** New configuration takes the shape of the existing file for the same thing: extend a file in its own shape rather than start a parallel format, and give a LAP file the structure of its business banking counterpart.
12. **Test documents run on a test copy.** Generated test documents follow rule 8, live under `workflow/` and come with an answer key of their true values. They are run on a test copy with its own data root and ports (`scripts/start.sh` with `CREDITIQ_DATA_ROOT`, `API_PORT`, `INGEST_PORT`, `ASSISTANT_PORT`, `FRONTEND_PORT` set), never on `workflow/data`. Publishing configuration to `workflow/data`, and live model calls on documents with no recorded answer, each need the user's yes: one changes the team's data, the other costs money.

## Environment

- At the start of a session, `whoami` should be the owner of the clone (`stat -c %U .`). If it reports `root`, run tools as the owner and re-own anything you wrote.
- Node >= 22.12 from nvm (`source ~/.nvm/nvm.sh && nvm use 22`); a system Node is usually too old. Use npm; there is no bun.
- Python 3.12 exactly, in three virtual environments: `.venv` (engine), `services/ingestion/.venv` (document processing) and `services/assistant/.venv` (the case assistant, an API only). Python 3.12 has no pip: dependencies are declared in each `requirements.in`, locked with `pip-compile --generate-hashes` and installed with `.venv/bin/pip-sync requirements.txt`.
- Tesseract 5 (English only so far) and poppler-utils are installed. `pdftoppm` writes to stdout only when no output prefix is given; a lone `-` is treated as a file-name prefix.

## Running and checking

- `scripts/start.sh` starts the four services: screens on 4173, engine on 8010, document processing on 3102, case assistant on 8020. The data root is `CREDITIQ_DATA_ROOT` (default `workflow/data`); model calls follow `INGEST_MODEL_MODE` and `ASSISTANT_MODEL_MODE` (`replay`, `record` or `live`). `README.md` ("Running the app", "Checks") has each command.
- `npm run check` runs every gate (contracts, typecheck, eslint, the engine, document-processing and assistant tests, import contracts, excluded terms, build, browser tests). Run it before handing work back; while working, run the suite you touched (`npm run test:py`, `test:ingestion`, `test:assistant` or `test:e2e`).
- Never run Prettier over `tests/` as a folder: it rewrites the hash-keyed fixture JSON.

## Machine care

- At most two heavy jobs at once (a full test suite, a document pack being read, a browser test run): with more, the machine has run out of memory and ended the session.
- Stop a process by its PID, never with `pkill` by pattern: a pattern can match the session's own processes.
- pdfium is not thread-safe: every pypdfium2 call, in any module, holds the one `PDFIUM` lock (`services/ingestion/ingestion/readers/pdfium_guard.py`).

## Cost discipline

Default to a smaller model for routine work. Move to a stronger model only for phase-boundary reviews, the document-intelligence design (FRD Phase 2), or a problem that has resisted two attempts. Prefer scripts to retyping large content, and targeted reads to whole-file reads.
