"""The store's schema changes, in order (engine/db.py runs them).

Each entry is appended and never edited once committed; `PRAGMA user_version` records how many have
run. An entry is a SQL script, or a function for a change that must check the tables a store really
has (a store another working copy numbered differently), run under the write lock.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable

MIGRATIONS: list[str | Callable[[sqlite3.Connection], None]] = [
    # 1: the Wave 0 schema.
    """
    CREATE TABLE cases (
        id TEXT PRIMARY KEY,
        borrower TEXT NOT NULL,
        constitution TEXT NOT NULL,
        facilities TEXT NOT NULL,          -- JSON list of facility ids
        amount_inr INTEGER NOT NULL,
        pan TEXT, gstin TEXT, cin TEXT, udyam TEXT,
        collateral_present INTEGER NOT NULL DEFAULT 0,
        channel TEXT NOT NULL,
        stage TEXT NOT NULL,
        as_of TEXT NOT NULL,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        config_version TEXT,
        header TEXT NOT NULL DEFAULT '{}'  -- JSON {field: HeaderField}
    );
    CREATE TABLE case_seq (year INTEGER PRIMARY KEY, last INTEGER NOT NULL);

    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        last_seen TEXT NOT NULL
    );

    CREATE TABLE files (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        sha256 TEXT NOT NULL,
        original_name TEXT NOT NULL,
        archive_path TEXT,
        content_type TEXT NOT NULL,
        size_bytes INTEGER NOT NULL,
        channel TEXT NOT NULL,
        uploaded_by TEXT NOT NULL,
        uploaded_at TEXT NOT NULL,
        status TEXT NOT NULL,
        reason TEXT,
        duplicate_of TEXT,
        label_hint TEXT
    );
    CREATE INDEX files_case ON files(case_id);
    CREATE INDEX files_sha ON files(case_id, sha256);

    CREATE TABLE documents (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        file_id TEXT NOT NULL REFERENCES files(id),
        page_from INTEGER NOT NULL,
        page_to INTEGER NOT NULL,
        pages TEXT NOT NULL,               -- JSON list of PageInfo
        grade TEXT NOT NULL,
        classification TEXT,               -- JSON Classification
        status TEXT NOT NULL,
        instance_key TEXT,
        party_id TEXT,
        version_of TEXT,
        duplicate_of TEXT,
        label_mismatch INTEGER NOT NULL DEFAULT 0,
        config_version TEXT
    );
    CREATE INDEX documents_case ON documents(case_id);

    CREATE TABLE field_values (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        document_id TEXT NOT NULL REFERENCES documents(id),
        field TEXT NOT NULL,
        value TEXT,                        -- JSON scalar
        raw TEXT,
        evidence TEXT,                     -- JSON Evidence
        method TEXT NOT NULL,
        confidence REAL,
        confidence_components TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL,
        missing_reason TEXT,
        corrected_value TEXT               -- JSON scalar
    );
    CREATE INDEX field_values_doc ON field_values(document_id);
    CREATE INDEX field_values_case ON field_values(case_id);

    CREATE TABLE findings (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        rule_id TEXT NOT NULL,
        title TEXT NOT NULL,
        outcome TEXT NOT NULL,
        severity TEXT NOT NULL,
        blocking INTEGER NOT NULL,
        explanation TEXT NOT NULL,
        sides TEXT NOT NULL,               -- JSON list of FindingSide
        tolerance TEXT,
        config_version TEXT,
        run_id TEXT
    );
    CREATE INDEX findings_case ON findings(case_id);

    CREATE TABLE query_items (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        grp TEXT NOT NULL,
        text TEXT NOT NULL,
        source_kind TEXT NOT NULL,
        source_ref TEXT NOT NULL,
        evidence TEXT NOT NULL DEFAULT '[]',
        resolved INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX query_items_case ON query_items(case_id);

    CREATE TABLE review_items (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        kind TEXT NOT NULL,
        ref TEXT NOT NULL,
        summary TEXT NOT NULL,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open',
        decision TEXT,
        reason TEXT,
        decided_by TEXT,
        decided_at TEXT,
        maker TEXT,
        CHECK (maker IS NULL OR decided_by IS NULL OR maker <> decided_by)
    );
    CREATE INDEX review_items_open ON review_items(status, case_id);

    CREATE TABLE jobs (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        kind TEXT NOT NULL,
        payload TEXT NOT NULL,
        status TEXT NOT NULL,              -- queued | running | done | failed
        attempts INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT
    );
    CREATE INDEX jobs_status ON jobs(status, created_at);

    CREATE TABLE stage_timings (
        case_id TEXT NOT NULL REFERENCES cases(id),
        subject TEXT NOT NULL,             -- file or document id
        stage TEXT NOT NULL,
        started_at TEXT NOT NULL,
        ms INTEGER NOT NULL
    );
    CREATE INDEX stage_timings_case ON stage_timings(case_id);

    -- Append-only decision log (F-02.5). No UPDATE or DELETE is ever issued.
    CREATE TABLE decision_log (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT NOT NULL,
        actor TEXT NOT NULL,
        case_id TEXT,
        action TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '{}'
    );
    CREATE TRIGGER decision_log_no_update BEFORE UPDATE ON decision_log
        BEGIN SELECT RAISE(ABORT, 'decision_log is append-only'); END;
    CREATE TRIGGER decision_log_no_delete BEFORE DELETE ON decision_log
        BEGIN SELECT RAISE(ABORT, 'decision_log is append-only'); END;
    """,
    # 2: Wave 1 intake and completeness (F-02, F-04, F-05, F-10, F-13, F-17).
    """
    ALTER TABLE files ADD COLUMN stored_name TEXT;      -- generated name under cases/<id>/files/
    ALTER TABLE files ADD COLUMN processed_at TEXT;     -- set once the sidecar result is stored
    ALTER TABLE files ADD COLUMN reason_code TEXT;      -- quality reason code for exceptions

    ALTER TABLE documents ADD COLUMN doc_key TEXT;      -- the sidecar's content-derived key
    ALTER TABLE documents ADD COLUMN identity TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE documents ADD COLUMN defects TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE documents ADD COLUMN split_uncertain INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE documents ADD COLUMN assigned_types TEXT;   -- JSON list: a person's type assignment (overlay)
    ALTER TABLE documents ADD COLUMN party_flag TEXT;       -- refiled | conflict | no_party
    ALTER TABLE documents ADD COLUMN party_override TEXT;   -- a person's attribution (party id, or 'none')
    ALTER TABLE documents ADD COLUMN created_at TEXT;
    CREATE UNIQUE INDEX documents_key ON documents(case_id, file_id, doc_key);

    ALTER TABLE jobs ADD COLUMN lease_until TEXT;

    ALTER TABLE review_items ADD COLUMN detail TEXT NOT NULL DEFAULT '{}';
    CREATE UNIQUE INDEX review_items_ref ON review_items(case_id, kind, ref);

    CREATE TABLE parties (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        name TEXT NOT NULL,
        role TEXT NOT NULL,
        pan TEXT,
        din TEXT,
        source TEXT NOT NULL,
        ord INTEGER NOT NULL
    );
    CREATE INDEX parties_case ON parties(case_id);

    -- F-04.8: figures the RM declared, kept for triangulation (F-19).
    CREATE TABLE declared_figures (
        case_id TEXT NOT NULL REFERENCES cases(id),
        field TEXT NOT NULL,
        value TEXT,
        proposed TEXT,
        source TEXT,
        basis TEXT NOT NULL,
        PRIMARY KEY (case_id, field)
    );

    -- F-13.1 / F-17.5: waived checklist items (non-mandatory only), with a reason.
    CREATE TABLE checklist_waivers (
        case_id TEXT NOT NULL REFERENCES cases(id),
        item_id TEXT NOT NULL,
        reason TEXT NOT NULL,
        decided_by TEXT NOT NULL,
        decided_at TEXT NOT NULL,
        review_item_id TEXT,
        PRIMARY KEY (case_id, item_id)
    );
    """,
    # 3: case stages follow the processing stages (FRD 3.1 §7). The next
    # refresh of each case recomputes its stage exactly.
    """
    UPDATE cases SET stage = 'Documents' WHERE stage = 'Readiness';
    UPDATE cases SET stage = 'CrossVerification' WHERE stage = 'Appraisal';
    """,
    # 4: a failed cross-check's question for the customer (F-19.5).
    """
    ALTER TABLE findings ADD COLUMN query TEXT;
    """,
    # 5: a finding's area and scope, its line-by-line detail, and the
    # documents it waits for (F-19.3).
    """
    ALTER TABLE findings ADD COLUMN area TEXT NOT NULL DEFAULT 'identity';
    ALTER TABLE findings ADD COLUMN scope TEXT;
    ALTER TABLE findings ADD COLUMN detail TEXT;            -- JSON FindingDetail
    ALTER TABLE findings ADD COLUMN missing TEXT NOT NULL DEFAULT '[]';  -- JSON list
    """,
    # 6: RBL's reference record for a case, deviations and approving-authority areas (F-25.1,
    # F-25.2), and the reviewer's adjudications of the comparison (F-25.4, F-25.5). Each table
    # references only cases(id), so delete_case removes them in any order. No processing
    # module reads them (.importlinter contract 2).
    """
    CREATE TABLE reference_records (
        case_id TEXT PRIMARY KEY REFERENCES cases(id),
        workbook_name TEXT NOT NULL,
        workbook_sha256 TEXT NOT NULL,
        record_date TEXT,
        deviations_recorded INTEGER NOT NULL,
        config_version TEXT,
        imported_by TEXT NOT NULL,
        imported_at TEXT NOT NULL,
        confirmed_by TEXT,
        confirmed_at TEXT,
        CHECK (confirmed_by IS NULL OR confirmed_by <> imported_by)
    );
    CREATE TABLE reference_items (
        case_id TEXT NOT NULL REFERENCES cases(id),
        area TEXT NOT NULL,          -- deviations | approving_authority
        item_key TEXT NOT NULL,      -- a norm id, REC-<row> for a row with no norm, or 'approval'
        data TEXT NOT NULL,          -- JSON ReferenceDeviation | ReferenceApproval
        source_ref TEXT NOT NULL,
        ord INTEGER NOT NULL,
        PRIMARY KEY (case_id, area, item_key)
    );
    CREATE TABLE comparison_adjudications (
        case_id TEXT NOT NULL REFERENCES cases(id),
        area TEXT NOT NULL,
        item_key TEXT NOT NULL,
        verdict TEXT NOT NULL CHECK (verdict IN ('valid', 'not_valid')),
        reason TEXT NOT NULL,
        snapshot TEXT NOT NULL,      -- JSON: status, both sides, config_version when decided
        decided_by TEXT NOT NULL,
        decided_at TEXT NOT NULL,
        PRIMARY KEY (case_id, area, item_key)
    );
    """,
    # 7: the cross-verification board (F-19). Each finding's card (its sources as columns, the
    # gap per leg, what would complete it) is kept with the finding; references stay stable
    # across runs; the latest run of each case is recorded; and a request a person adds to the
    # query list from a check that could not run is kept until the check completes. Every
    # table references only cases(id), so delete_case removes them in any order.
    """
    ALTER TABLE findings ADD COLUMN card TEXT;          -- JSON: the card fields of Finding
    CREATE TABLE finding_refs (
        case_id TEXT NOT NULL REFERENCES cases(id),
        rule_id TEXT NOT NULL,
        scope TEXT NOT NULL DEFAULT '',
        seq INTEGER NOT NULL,
        assigned_at TEXT NOT NULL,
        PRIMARY KEY (case_id, rule_id, scope)
    );
    CREATE TABLE crosscheck_runs (
        case_id TEXT PRIMARY KEY REFERENCES cases(id),
        run_no INTEGER NOT NULL,
        run_at TEXT NOT NULL,
        rules INTEGER NOT NULL,
        sources INTEGER NOT NULL
    );
    CREATE TABLE query_additions (
        case_id TEXT NOT NULL REFERENCES cases(id),
        rule_id TEXT NOT NULL,
        scope TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL,
        added_by TEXT NOT NULL,
        added_at TEXT NOT NULL,
        PRIMARY KEY (case_id, rule_id, scope)
    );
    """,
    # 8: an escalation to the Credit Manager is kept with the discrepancy's identity (case, rule,
    # scope: the key of its XV reference), where a run of the checks cannot withdraw it. A run
    # withdraws the open review item of a discrepancy that does not fail; when the discrepancy
    # fails again, the item raised for it carries the escalation still unresolved. Accepting or
    # dismissing the discrepancy resolves it. Escalations recorded before this migration are copied
    # from the open review items that carry them. References only cases(id), so delete_case
    # removes it in any order.
    """
    CREATE TABLE finding_escalations (
        case_id TEXT NOT NULL REFERENCES cases(id),
        rule_id TEXT NOT NULL,
        scope TEXT NOT NULL DEFAULT '',
        escalated_by TEXT NOT NULL,
        escalated_at TEXT NOT NULL,
        comment TEXT NOT NULL,
        resolved_by TEXT,                  -- who accepted or dismissed the discrepancy
        resolved_at TEXT,
        PRIMARY KEY (case_id, rule_id, scope)
    );
    INSERT INTO finding_escalations (case_id, rule_id, scope, escalated_by, escalated_at, comment)
    SELECT r.case_id, f.rule_id, COALESCE(f.scope, ''),
           COALESCE(json_extract(r.detail, '$.escalation.by'), ''),
           COALESCE(json_extract(r.detail, '$.escalation.at'), ''),
           COALESCE(json_extract(r.detail, '$.escalation.comment'), '')
    FROM review_items r JOIN findings f ON f.case_id = r.case_id AND r.ref = 'finding:' || f.id
    WHERE r.kind = 'finding' AND r.status = 'open'
      AND CASE WHEN json_valid(r.detail) THEN json_type(r.detail, '$.escalation') END = 'object';
    """,
    # 12: the assessment gate (F-13, F-19 to F-24). Cross-verification, policy checks and the
    # outputs open only once completeness is satisfied and a person creates the case. Written
    # once and never cleared: a late document can move the stage back, but the case stays created.
    """
    ALTER TABLE cases ADD COLUMN assessment_opened_at TEXT;
    ALTER TABLE cases ADD COLUMN assessment_opened_by TEXT;
    """,
    # 13: the draft CAM's review (F-23): a section's words in a person's hand or redrafted by the
    # copilot and kept, the figures a person overrode with the reason, and the data asked for from
    # a section (it sits on the query list). Each copilot answer is recorded by its request, so the
    # same request is answered the same way. Every row is kept with who and when.
    """
    CREATE TABLE cam_reviews (
        case_id TEXT NOT NULL REFERENCES cases(id),
        section_id TEXT NOT NULL,
        state TEXT NOT NULL,               -- edited | regenerated
        paragraphs TEXT NOT NULL,          -- JSON list of strings
        model TEXT,
        by TEXT NOT NULL,
        at TEXT NOT NULL,
        PRIMARY KEY (case_id, section_id)
    );
    CREATE TABLE cam_overrides (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        section_id TEXT NOT NULL,
        figure TEXT NOT NULL,
        original TEXT NOT NULL,
        value TEXT NOT NULL,
        reason TEXT NOT NULL,
        by TEXT NOT NULL,
        at TEXT NOT NULL
    );
    CREATE TABLE cam_requests (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        section_id TEXT NOT NULL,
        text TEXT NOT NULL,
        by TEXT NOT NULL,
        at TEXT NOT NULL
    );
    CREATE TABLE cam_model_calls (
        case_id TEXT NOT NULL REFERENCES cases(id),
        request_hash TEXT NOT NULL,
        model TEXT NOT NULL,
        response TEXT NOT NULL,            -- JSON list of paragraphs
        at TEXT NOT NULL,
        PRIMARY KEY (case_id, request_hash)
    );
    """,
    # 14: CAM templates (F-23; FRD decision C.4-12). Further layouts analysts make, bank-wide, beside
    # the configured default; never edited in place. And the template each appraisal's memo follows,
    # where one other than the default was chosen.
    """
    CREATE TABLE cam_templates (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        description TEXT NOT NULL DEFAULT '',
        sections TEXT NOT NULL,            -- JSON: [{id, title, purpose, parts: [kind]}]
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE case_cam_templates (
        case_id TEXT PRIMARY KEY REFERENCES cases(id),
        template_id TEXT NOT NULL,
        chosen_by TEXT NOT NULL,
        chosen_at TEXT NOT NULL
    );
    """,
    # 15: classified bank-statement transactions. The rows are derived from the extracted statement
    # and the case's other documents, so they are rewritten whenever that basis changes; a person's
    # decision on a row is kept apart, and survives. A row is keyed by the id of its description cell.
    """
    CREATE TABLE txn_class (
        case_id TEXT NOT NULL REFERENCES cases(id),
        txn_id TEXT NOT NULL,
        document_id TEXT NOT NULL,
        account TEXT NOT NULL,
        seq INTEGER NOT NULL,
        date TEXT,
        narration TEXT NOT NULL,
        debit REAL NOT NULL,
        credit REAL NOT NULL,
        category TEXT NOT NULL,
        status TEXT NOT NULL,              -- matched | ambiguous | unmatched
        method TEXT NOT NULL DEFAULT 'rule',
        rule_id TEXT,
        confidence REAL NOT NULL,
        channel TEXT,
        counterparty TEXT,
        counterparty_key TEXT,
        candidates TEXT NOT NULL DEFAULT '[]',
        flags TEXT NOT NULL DEFAULT '[]',
        paired_with TEXT,
        needs_model INTEGER NOT NULL DEFAULT 0,
        evidence TEXT NOT NULL DEFAULT '[]',
        PRIMARY KEY (case_id, txn_id)
    );
    CREATE INDEX txn_class_doc ON txn_class(case_id, document_id, seq);
    CREATE TABLE txn_class_basis (
        case_id TEXT PRIMARY KEY REFERENCES cases(id),
        basis TEXT NOT NULL,               -- hash of the rows, the context and the configuration version
        config_version TEXT NOT NULL,
        classified_at TEXT NOT NULL
    );
    CREATE TABLE txn_class_overrides (
        case_id TEXT NOT NULL REFERENCES cases(id),
        txn_id TEXT NOT NULL,
        category TEXT NOT NULL,
        reason TEXT NOT NULL,
        decided_by TEXT NOT NULL,
        decided_at TEXT NOT NULL,
        PRIMARY KEY (case_id, txn_id)
    );
    """,
    # 16: the model's answers for the narrations the rules could not settle. An answer is kept per case,
    # distinct narration and direction, for the configuration version it was asked under; asking again
    # after a publish is a replay of the same recording when nothing in the request changed.
    """
    ALTER TABLE txn_class ADD COLUMN model_reason TEXT;
    ALTER TABLE txn_class_basis ADD COLUMN model_error TEXT;
    CREATE TABLE txn_model_labels (
        case_id TEXT NOT NULL REFERENCES cases(id),
        cluster_key TEXT NOT NULL,
        direction TEXT NOT NULL,
        config_version TEXT NOT NULL,
        category TEXT NOT NULL,            -- a category id, or 'unknown'
        confidence TEXT NOT NULL,          -- high | medium | low
        reason TEXT NOT NULL,
        model TEXT NOT NULL,
        at TEXT NOT NULL,
        PRIMARY KEY (case_id, cluster_key, direction)
    );
    """,
    # 17: a person's edit of a figure a statement prints (or leaves out). The document's own value is kept
    # beside it, in the unit the statement prints; an earlier edit of the same figure is superseded, never
    # overwritten, so the history stays.
    """
    CREATE TABLE statement_edits (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        document_id TEXT NOT NULL REFERENCES documents(id),
        line TEXT NOT NULL,
        column_name TEXT NOT NULL,
        original REAL,                     -- as the document prints it (its own unit); NULL when unread or not printed
        value REAL NOT NULL,               -- as entered, in the document's own unit
        reason TEXT NOT NULL,
        edited_by TEXT NOT NULL,
        edited_at TEXT NOT NULL,
        superseded_at TEXT,
        superseded_by TEXT
    );
    CREATE INDEX statement_edits_case ON statement_edits(case_id);
    CREATE INDEX statement_edits_doc ON statement_edits(document_id);
    """,
    # Customer messages recorded for sending (the case assistant's send step). Rows are never edited; deleting a case removes
    # them with the rest of its rows, and the decision log keeps the `message.send` entry.
    """
    CREATE TABLE outbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        case_id TEXT NOT NULL REFERENCES cases(id),
        idempotency_key TEXT NOT NULL UNIQUE,
        to_address TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        created_by TEXT NOT NULL
    );
    CREATE INDEX outbox_case ON outbox(case_id);
    CREATE TRIGGER outbox_no_update BEFORE UPDATE ON outbox
        BEGIN SELECT RAISE(ABORT, 'outbox is append-only'); END;
    """,
    # 16: document integrity (F-07A). What a file's own bytes say about its
    # history, found before anything is extracted. Held on the file, because it
    # is a fact about the file and not about any document inside it.
    """
    ALTER TABLE files ADD COLUMN integrity TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE files ADD COLUMN integrity_recommendation TEXT;
    """,
    # 17: what a file says about itself (F-07A): its metadata, identifiers,
    # revisions and fonts as the integrity stage read them, so a reader can see
    # the records each integrity answer rests on.
    """
    ALTER TABLE files ADD COLUMN integrity_facts TEXT;
    """,
    # 18: every figure the page checks read, with its place, font and size, so a
    # reader can see each one on the page (F-07A). Kept apart from the file
    # list, which does not carry it: a statement prints thousands.
    """
    ALTER TABLE files ADD COLUMN integrity_figures TEXT;
    """,
    # 19: a person's conclusion on a file's integrity (F-07A): genuine, altered,
    # unclear or not completed, with the reason. Kept in full; the latest is shown.
    """
    CREATE TABLE integrity_reviews (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL,
        file_id TEXT NOT NULL REFERENCES files(id),
        decision TEXT NOT NULL,
        reason TEXT NOT NULL,
        decided_by TEXT NOT NULL,
        decided_at TEXT NOT NULL
    );
    CREATE INDEX integrity_reviews_file ON integrity_reviews(file_id, decided_at);
    """,
    # 20: the case's place in the bank's process (T2.1): product, case type,
    # the loan origination system's application and customer identifiers,
    # branch and bank stage. Every case before this one is a business-banking
    # case; its case type, branch and stage were never recorded and stay NULL.
    """
    ALTER TABLE cases ADD COLUMN product TEXT;
    ALTER TABLE cases ADD COLUMN case_type TEXT;
    ALTER TABLE cases ADD COLUMN application_id TEXT;
    ALTER TABLE cases ADD COLUMN customer_id TEXT;
    ALTER TABLE cases ADD COLUMN branch TEXT;
    ALTER TABLE cases ADD COLUMN bank_stage TEXT;
    UPDATE cases SET product = 'bbg';
    CREATE INDEX cases_application_id ON cases(application_id);
    """,
    # 21: the model call log (engine/model_log.py): one row per HTTP attempt and per recorded answer
    # of the CAM copilot, with tokens, latency and outcome. Append-only. Never the prompt or the answer.
    """
    CREATE TABLE model_log (
        id TEXT PRIMARY KEY,
        at TEXT NOT NULL,
        service TEXT NOT NULL,
        task TEXT,
        provider TEXT,
        model TEXT,
        mode TEXT,
        source TEXT NOT NULL,              -- live | replay_hit | replay_miss
        case_ref TEXT,
        run_id TEXT,
        request_key TEXT,
        attempt INTEGER,
        status TEXT NOT NULL,              -- ok | error
        error_code TEXT,
        http_status INTEGER,
        latency_ms REAL,
        input_tokens INTEGER,
        output_tokens INTEGER,
        total_tokens INTEGER,
        cached_tokens INTEGER,
        ratelimit_remaining_tokens INTEGER,
        ratelimit_remaining_requests INTEGER,
        retry_after_s REAL,
        message TEXT
    );
    CREATE INDEX model_log_at ON model_log(at);
    CREATE INDEX model_log_status ON model_log(status);
    CREATE TRIGGER model_log_no_update BEFORE UPDATE ON model_log
        BEGIN SELECT RAISE(ABORT, 'model_log is append-only'); END;
    CREATE TRIGGER model_log_no_delete BEFORE DELETE ON model_log
        BEGIN SELECT RAISE(ABORT, 'model_log is append-only'); END;
    """,
    # 22: what kind of failure each model call log row is (engine/model_retry.py). A store whose
    # version 21 was another change (a working copy that numbered its own migration 21 before the
    # model call log took the number) has no model_log yet: it is created here first, exactly as 21
    # creates it, so every store reaches 22 with the same table.
    """
    CREATE TABLE IF NOT EXISTS model_log (
        id TEXT PRIMARY KEY,
        at TEXT NOT NULL,
        service TEXT NOT NULL,
        task TEXT,
        provider TEXT,
        model TEXT,
        mode TEXT,
        source TEXT NOT NULL,              -- live | replay_hit | replay_miss
        case_ref TEXT,
        run_id TEXT,
        request_key TEXT,
        attempt INTEGER,
        status TEXT NOT NULL,              -- ok | error
        error_code TEXT,
        http_status INTEGER,
        latency_ms REAL,
        input_tokens INTEGER,
        output_tokens INTEGER,
        total_tokens INTEGER,
        cached_tokens INTEGER,
        ratelimit_remaining_tokens INTEGER,
        ratelimit_remaining_requests INTEGER,
        retry_after_s REAL,
        message TEXT
    );
    CREATE INDEX IF NOT EXISTS model_log_at ON model_log(at);
    CREATE INDEX IF NOT EXISTS model_log_status ON model_log(status);
    CREATE TRIGGER IF NOT EXISTS model_log_no_update BEFORE UPDATE ON model_log
        BEGIN SELECT RAISE(ABORT, 'model_log is append-only'); END;
    CREATE TRIGGER IF NOT EXISTS model_log_no_delete BEFORE DELETE ON model_log
        BEGIN SELECT RAISE(ABORT, 'model_log is append-only'); END;
    ALTER TABLE model_log ADD COLUMN kind TEXT;
    """,
    # 23: case document types (F-09.8 to F-09.10, F-15.8; decision 13). A type a person makes for one
    # case when nothing in the published list fits; never edited in place (a change is a new type that
    # names the one it replaces). A field value says where its field came from: the published schema,
    # a field the person named, or one the model proposed (with the document's own label).
    """
    CREATE TABLE IF NOT EXISTS case_document_types (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        name TEXT NOT NULL,
        description TEXT,
        fields TEXT NOT NULL DEFAULT '[]',     -- JSON list of {name, hint}
        replaces TEXT,
        made_by TEXT NOT NULL,
        made_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS case_document_types_case ON case_document_types(case_id);
    CREATE TRIGGER IF NOT EXISTS case_document_types_no_update BEFORE UPDATE ON case_document_types
        BEGIN SELECT RAISE(ABORT, 'a case document type is never edited in place'); END;

    -- F-09.9: a person maps a case document type to a checklist item. Recorded at once for an item
    -- that is not mandatory; proposed by a maker and confirmed (or refused) by a checker for one that is.
    CREATE TABLE IF NOT EXISTS case_type_mappings (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES cases(id),
        case_type_id TEXT NOT NULL REFERENCES case_document_types(id),
        item_id TEXT NOT NULL,
        status TEXT NOT NULL,                  -- proposed | confirmed | refused
        reason TEXT,
        proposed_by TEXT NOT NULL,
        proposed_at TEXT NOT NULL,
        decided_by TEXT,
        decided_at TEXT,
        CHECK (status IN ('proposed', 'confirmed', 'refused'))
    );
    CREATE INDEX IF NOT EXISTS case_type_mappings_case ON case_type_mappings(case_id, case_type_id);

    ALTER TABLE field_values ADD COLUMN origin TEXT NOT NULL DEFAULT 'configured';
    ALTER TABLE field_values ADD COLUMN label TEXT;
    """,
    # 24: the period a document covers, as the service read it from the document's own pages: its date range, whether
    # it was found, derived, in conflict or not found, and where (decision 14, Epic 4 of the classification restructure).
    """
    ALTER TABLE documents ADD COLUMN period TEXT;
    """,
    # 25: what a document prints that no field and no table claimed (Story 6.4), for the case summary and the assistant.
    """
    ALTER TABLE documents ADD COLUMN extra TEXT;
    """,
    # 26: a value the service's fill read by its rules was stored with the service's word for it ("rules"), which the
    # field contract does not know, and the case's field list could not be read; it is the engine's "deterministic".
    """
    UPDATE field_values SET method = 'deterministic' WHERE method = 'rules';
    """,
    # 27: 26 again, for the values an engine still running the code before 26 stored after 26 had run.
    """
    UPDATE field_values SET method = 'deterministic' WHERE method = 'rules';
    """,
    # 28: case numbers per product (a sequence per prefix and year, seeded from the one sequence BBG used so
    # its numbering continues), and what a loan against property or a banking case records at intake: its
    # customer type, credit program, tenure and the rows of its form (applicants, properties, facility lines).
    # Written as a function so it checks the real tables, not only the version a store reports: a store that
    # already has a column or the table (another working copy numbered a change the same way) is not stopped.
    lambda conn: _case_numbers_and_intake(conn),
    # 29: loan against property created from its own form (engine/lap; L-01 to L-04). The form's values are kept
    # as it sent them: the loan section, one row per applicant (with the PAN apart, for the duplicate check) and
    # one per property. Its case numbers come from case_seq_prefix (28). Every table carries case_id, so
    # delete_case removes them with the case. A loan against property case made before (its rows in
    # cases.intake_groups) is copied into these tables, which are left as they are; see _lap_from_intake.
    lambda conn: _lap_tables(conn),
    # 30: a loan against property form saved before the case exists (L-02.4). A draft has no case ID and no
    # checklist, belongs to the person who saved it, and holds the form's values as typed (JSON), not the files.
    """
    CREATE TABLE IF NOT EXISTS lap_drafts (
        id TEXT PRIMARY KEY,
        owner TEXT NOT NULL,
        title TEXT NOT NULL,
        form TEXT NOT NULL,                -- loan, applicants, properties and message_fields, JSON
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS lap_drafts_owner ON lap_drafts(owner, updated_at);
    """,
    # 31: the legal, technical and RCU verifications of a loan against property case (L-15; engine/lap/verifications.py).
    # One row per task the configuration proposed (config/lap_verifications.yaml), never deleted while the case is
    # kept: a task its property or the configuration no longer asks for is marked not needed. Written as a function,
    # like 28, and guarded (ensure_guarded): a store another working copy carried past 31 without it still gets it.
    lambda conn: _lap_verifications(conn),
    # 32: what the engine read from a verification's report, and who linked it (L-15.4, L-15.5): the outcome read
    # (never the outcome a person recorded), the evidence it was read from, and who linked the report to the task
    # ('system' when the engine did, else a person; NULL while nobody has), so a person's link is never overridden.
    # And the documents fixed for risk containment when it is initiated (L-15.2). Additive and idempotent, and
    # guarded like 31.
    lambda conn: _lap_verification_reading(conn),
    # 33: the fields each file's pages were asked for while filling the case's pending fields (Epic 6, engine/pending.py),
    # per stage and configuration version. A later batch asks a file only for the fields it was not asked yet under that
    # version: asking the same pages again for the same field gives the same answer. Additive, and guarded like 31.
    lambda conn: _fill_asked(conn),
]

_FILL_ASKED = """
    CREATE TABLE IF NOT EXISTS fill_asked (
        case_id TEXT NOT NULL,
        file_id TEXT NOT NULL,
        stage TEXT NOT NULL,               -- leftover | sweep
        pages TEXT NOT NULL,               -- the pages asked, as sent: "3,4,5"
        field TEXT NOT NULL,
        period_end TEXT NOT NULL,          -- '' for a field read once a case
        config_version TEXT NOT NULL,
        asked_at TEXT NOT NULL,
        PRIMARY KEY (case_id, file_id, stage, pages, field, period_end, config_version)
    )
"""


def _fill_asked(conn: sqlite3.Connection) -> None:
    conn.execute(_FILL_ASKED)


def _has_fill_asked(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'fill_asked'").fetchone() is not None

_LAP_VERIFICATIONS = """
    CREATE TABLE IF NOT EXISTS lap_verifications (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL,
        kind TEXT NOT NULL,                -- config/lap_verifications.yaml `kinds`
        scope TEXT NOT NULL,               -- a property key (p1 ...) or 'case'
        slot INTEGER NOT NULL DEFAULT 1,   -- which of the kind's tasks for the scope (the valuer's number)
        scope_label TEXT,                  -- the property as last named on the case
        not_needed TEXT,                   -- NULL while needed, else property_removed or not_proposed
        status TEXT NOT NULL,
        vendor TEXT,
        date_initiated TEXT,               -- ISO day
        date_report_received TEXT,         -- ISO day
        outcome TEXT,
        remarks TEXT,
        document_id TEXT,                  -- a document on the case
        proposed_at TEXT NOT NULL,
        changed_at TEXT,
        changed_by TEXT,
        UNIQUE (case_id, kind, scope, slot),
        CHECK (not_needed IS NULL OR not_needed IN ('property_removed', 'not_proposed'))
    );
    CREATE INDEX IF NOT EXISTS lap_verifications_case ON lap_verifications(case_id)
"""


def _lap_verifications(conn: sqlite3.Connection) -> None:
    for statement in _LAP_VERIFICATIONS.split(";"):
        if statement.strip():
            conn.execute(statement)


_VERIFICATION_READING_COLUMNS = (("outcome_read", "TEXT"), ("outcome_read_evidence", "TEXT"), ("linked_by", "TEXT"))
_LAP_VERIFICATION_PACKS = """
    CREATE TABLE IF NOT EXISTS lap_verification_packs (
        task_id TEXT PRIMARY KEY,          -- the risk containment task whose documents were fixed
        case_id TEXT NOT NULL,
        frozen_at TEXT NOT NULL,
        frozen_by TEXT NOT NULL,
        picks TEXT NOT NULL                -- JSON: each document with the reasons it was chosen
    );
    CREATE INDEX IF NOT EXISTS lap_verification_packs_case ON lap_verification_packs(case_id)
"""


def _lap_verification_reading(conn: sqlite3.Connection) -> None:
    have = {row[1] for row in conn.execute("PRAGMA table_info(lap_verifications)")}
    for column, kind in _VERIFICATION_READING_COLUMNS:
        if column not in have:
            conn.execute(f"ALTER TABLE lap_verifications ADD COLUMN {column} {kind}")
    for statement in _LAP_VERIFICATION_PACKS.split(";"):
        if statement.strip():
            conn.execute(statement)


def _has_lap_verification_reading(conn: sqlite3.Connection) -> bool:
    have = {row[1] for row in conn.execute("PRAGMA table_info(lap_verifications)")}
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return {c for c, _ in _VERIFICATION_READING_COLUMNS} <= have and "lap_verification_packs" in tables


def _has_lap_verifications(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'lap_verifications'").fetchone() \
        is not None

_LAP_TABLES = """
    CREATE TABLE IF NOT EXISTS lap_cases (
        case_id TEXT PRIMARY KEY,
        loan TEXT NOT NULL                 -- the loan section's values, JSON
    );
    CREATE TABLE IF NOT EXISTS lap_applicants (
        case_id TEXT NOT NULL,
        key TEXT NOT NULL,
        seq INTEGER NOT NULL,
        name TEXT NOT NULL,
        role TEXT NOT NULL,
        profile TEXT,
        pan TEXT,
        "values" TEXT NOT NULL,            -- the row's values, JSON
        PRIMARY KEY (case_id, key)
    );
    CREATE TABLE IF NOT EXISTS lap_properties (
        case_id TEXT NOT NULL,
        key TEXT NOT NULL,
        seq INTEGER NOT NULL,
        "values" TEXT NOT NULL,            -- the row's values, JSON
        PRIMARY KEY (case_id, key)
    );
    CREATE INDEX IF NOT EXISTS lap_applicants_pan ON lap_applicants(pan);
"""

# How the earlier loan against property form's choices (config/intake.yaml `lap`) read in the form of 29
# (config/lap_intake.yaml), as they stood when 29 was written. A choice with no single reading (a
# "residential" property is a flat or a house) is left out, for a person to give; nothing is guessed.
_LAP_CASE_TYPES = {"new": "fresh", "balance_transfer": "balance_transfer", "balance_transfer_top_up": "bt_top_up",
                   "top_up": "top_up"}
_LAP_PROFILES = {"salaried": "salaried", "self_employed_professional": "sep", "self_employed": "senp",
                 "non_individual": "non_individual"}
_LAP_ROLES = {"applicant", "co_applicant", "guarantor"}
_LAP_PROPERTY_TYPES = {"industrial": "industrial", "mixed": "mixed_use", "plot": "plot"}
_LAP_OCCUPANCIES = {"rented": "rented", "vacant": "vacant"}
_LAP_RELATIONSHIPS = {"spouse": "spouse", "other": "other"}


def _lap_tables(conn: sqlite3.Connection) -> None:
    for statement in _LAP_TABLES.split(";"):
        if statement.strip():
            conn.execute(statement)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(cases)")}
    if "intake_groups" not in columns:
        return
    for case in conn.execute(
        "SELECT id, amount_inr, case_type, customer_type, tenure_months, application_id, customer_id, branch, "
        "intake_groups FROM cases WHERE product = 'lap' AND id NOT IN (SELECT case_id FROM lap_cases)"
    ).fetchall():
        _lap_from_intake(conn, case)


def _plain(field: object) -> object:
    """A value of the earlier form: kept with where it came from ({value, proposed, source}), or bare."""
    return field.get("value") if isinstance(field, dict) and "value" in field else field


def _lap_from_intake(conn: sqlite3.Connection, case: tuple) -> None:
    """One earlier loan against property case in the tables of 29: the loan from the case's own columns,
    the applicants and properties from its form rows. The main applicant's profile is the case's customer
    type; an owner named on a property is that applicant when the names match, else an other owner."""
    import json

    case_id, amount, case_type, customer_type, tenure, application_id, customer_id, branch, groups = case
    rows = json.loads(groups or "{}")
    loan = {k: v for k, v in {
        "case_type": _LAP_CASE_TYPES.get(case_type or ""), "loan_amount_inr": amount or None,
        "tenor_months": tenure or None, "application_id": application_id, "customer_id": customer_id,
        "branch": branch,
    }.items() if v is not None}
    conn.execute("INSERT INTO lap_cases (case_id, loan) VALUES (?, ?)", (case_id, json.dumps(loan)))
    if loan.get("case_type") and loan["case_type"] != case_type:
        conn.execute("UPDATE cases SET case_type = ? WHERE id = ?", (loan["case_type"], case_id))
    keys: dict[str, str] = {}
    for seq, raw in enumerate(rows.get("applicants") or [], start=1):
        row = {k: _plain(v) for k, v in raw.items()}
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        role = row.get("role") if row.get("role") in _LAP_ROLES else ("applicant" if seq == 1 else "co_applicant")
        profile = _LAP_PROFILES.get(customer_type or "") if role == "applicant" else None
        values = {k: v for k, v in {
            "name": name, "role": role, "profile": profile, "pan": (row.get("pan") or None),
            "form60": True if row.get("form_60") is True else None,
            "aadhaar_last4": row.get("aadhaar_last4") or None,
            "relationship": _LAP_RELATIONSHIPS.get(str(row.get("relationship") or "")),
        }.items() if v is not None}
        key = f"a{seq}"
        keys[name.casefold()] = key
        conn.execute(
            'INSERT INTO lap_applicants (case_id, key, seq, name, role, profile, pan, "values") VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (case_id, key, seq, name, role, profile, values.get("pan"), json.dumps(values)),
        )
    for seq, raw in enumerate(rows.get("properties") or [], start=1):
        row = {k: _plain(v) for k, v in raw.items()}
        owners_raw = row.get("owners") or []
        names = [n.strip() for n in (re.split(r"[;,]| and ", owners_raw) if isinstance(owners_raw, str) else owners_raw)
                 if isinstance(n, str) and n.strip()]
        owners = [keys[n.casefold()] for n in names if n.casefold() in keys]
        others = [n for n in names if n.casefold() not in keys]
        values = {k: v for k, v in {
            "pin": str(row["pincode"]) if row.get("pincode") else None,
            "property_type": _LAP_PROPERTY_TYPES.get(str(row.get("property_type") or "")),
            "occupancy": _LAP_OCCUPANCIES.get(str(row.get("occupancy") or "")),
            "declared_value_inr": row.get("declared_value_inr") or None,
            "owners": owners or None, "other_owners": others or None,
        }.items() if v is not None}
        conn.execute('INSERT INTO lap_properties (case_id, key, seq, "values") VALUES (?, ?, ?, ?)',
                     (case_id, f"p{seq}", seq, json.dumps(values)))


def _case_numbers_and_intake(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS case_seq_prefix "
                 "(prefix TEXT NOT NULL, year INTEGER NOT NULL, last INTEGER NOT NULL, PRIMARY KEY (prefix, year))")
    # The numbers issued so far, from the old sequence and from the case numbers themselves (a store whose
    # sequence fell behind its cases would otherwise issue a number twice); never lowers a sequence.
    issued: dict[tuple[str, int], int] = {}
    for row in conn.execute("SELECT year, last FROM case_seq"):
        issued[("BBG", row[0])] = row[1]
    for row in conn.execute("SELECT id FROM cases"):
        found = re.fullmatch(r"([A-Z]{2,4})-(\d{4})-(\d+)", row[0])
        if found:
            key = (found[1], int(found[2]))
            issued[key] = max(issued.get(key, 0), int(found[3]))
    for (prefix, year), last in issued.items():
        conn.execute("INSERT INTO case_seq_prefix (prefix, year, last) VALUES (?, ?, ?) "
                     "ON CONFLICT(prefix, year) DO UPDATE SET last = max(last, excluded.last)", (prefix, year, last))
    have = {row[1] for row in conn.execute("PRAGMA table_info(cases)")}
    for column, kind in (("customer_type", "TEXT"), ("program", "TEXT"), ("tenure_months", "INTEGER"),
                         ("intake_groups", "TEXT NOT NULL DEFAULT '{}'")):
        if column not in have:
            conn.execute(f"ALTER TABLE cases ADD COLUMN {column} {kind}")


def _has_case_numbers_and_intake(conn: sqlite3.Connection) -> bool:
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    columns = {row[1] for row in conn.execute("PRAGMA table_info(cases)")}
    return "case_seq_prefix" in tables and {"customer_type", "program", "tenure_months", "intake_groups"} <= columns


def ensure_guarded(conn: sqlite3.Connection) -> None:
    """The guarded migrations' tables and columns, whatever version the store reports: a store another
    working copy carried past this numbering without them gets them (each step is idempotent)."""
    if "cases" not in {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}:
        return
    if (_has_case_numbers_and_intake(conn) and _has_lap_verifications(conn)
            and _has_lap_verification_reading(conn) and _has_fill_asked(conn)):
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        if not _has_case_numbers_and_intake(conn):
            _case_numbers_and_intake(conn)
        if not _has_lap_verifications(conn):
            _lap_verifications(conn)
        if _has_lap_verifications(conn) and not _has_lap_verification_reading(conn):
            _lap_verification_reading(conn)
        if not _has_fill_asked(conn):
            _fill_asked(conn)
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
