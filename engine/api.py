"""The engine service behind the screens (docs/functional-requirements.md).

Every data endpoint needs a session and a permission (F-03.1). Response
models come from engine/contracts (AD-4), so the OpenAPI schema, and the
TypeScript types generated from it, match exactly. The configuration writer is
reached only through engine.admin_config, for an Administrator's publish from
the Administration screen (F-00.6); nothing that runs on a case may import it
(CLAUDE.md rule 4; enforced by .importlinter).
"""

from __future__ import annotations

import json
from datetime import date
import logging
import os
import shutil
import sqlite3
from contextlib import asynccontextmanager
from typing import Literal

import anyio
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from python_multipart.exceptions import MultipartParseError

from . import (
    model_usage,
    bank_conduct,
    bank_txns,
    admin_config,
    admin_xv,
    approval,
    auth,
    cam,
    cam_copilot,
    cam_review,
    cam_templates,
    case_create,
    case_proposal,
    case_types,
    corrections,
    extra_data,
    keys,
    outbox,
    cases,
    comparison,
    dashboard,
    db,
    exports,
    facts,
    intake,
    figure_edits,
    jobs,
    pages,
    parties,
    pd_note,
    pipeline,
    policy,
    progress,
    proposal,
    queries,
    reads,
    recalculation,
    reference,
    rejections,
    review,
    spread,
    statement_edits,
    integrity_review,
    uploads,
    xv,
)
from .config import (
    branch_for_label,
    ProductConfig,
    customer_type_options,
    feature_enabled,
    find_user_by_id,
    load_app_config,
    load_roles_config,
    option_default,
    option_ids,
    option_list,
    role_label,
)
from .config import product as config_product
from .config import products as config_products
from .configstore import reader as configstore_reader
from .configstore.schema import ApprovalMatrixSection, ChecklistTaxonomySection, DocumentTypesSection, PolicySection
from .contracts.case import CreateCaseRequest
from .contracts.corrections import CorrectionQueued, DocumentTypesRequest, PeriodRequest
from .contracts.extra import AdditionalInformation, DocumentExtra
from .contracts.document_content import DocumentContent
from .contracts.ingest import IngestIntegrityFigure
from .contracts import (
    CaseDocumentType,
    CaseDocumentTypeProposal,
    NewCaseDocumentType,
    NewCaseTypeMapping,
    UserDocumentType,
    BankConduct,
    CellEdit,
    StatementEditRequest,
    StatementRevertRequest,
    TxnCategoryRequest,
    TxnPage,
    TxnRow,
    TxnSummary,
    CrossVerificationView,
    XvDecisionRequest,
    XvItem,
    AdjudicationRequest,
    ApprovingAuthority,
    CaseComparison,
    ComparisonArea,
    ComparisonItem,
    ReferenceRecord,
    AuditPage,
    CaseTrail,
    ConfigVersion,
    DirectoryUser,
    EditableSettings,
    SettingsChanges,
    SettingsPreview,
    SettingsPublished,
    SettingsPublishRequest,
    FieldCheck,
    FieldDraft,
    FieldTrial,
    FieldTrialRequest,
    VerificationCatalogue,
    CaseCreate,
    CaseDeleteRequest,
    IdentifierRecord,
    Cam,
    CaseDetail,
    CaseFacts,
    CaseProgress,
    CaseProposal,
    ChecklistPreview,
    ChecklistPreviewRequest,
    DuplicateConflict,
    DuplicateConflictResponse,
    IntakeCreated,
    IntakeRefusal,
    IntakeRefusalResponse,
    PdNote,
    PolicyAssessment,
    Spread,
    CaseSummary,
    Dashboard,
    DashboardReadiness,
    Party,
    ProposalRequest,
    ReviewDecisionRequest,
    UploadResult,
    FieldValue,
    Recalculation,
    FileRecord,
    IntegrityReviewRequest,
    Finding,
    LoginRequest,
    LoginResponse,
    LogicalDocument,
    ModelCalls,
    ModelUsageSummary,
    DisplayUnit,
    Meta,
    QueryItem,
    Readiness,
    MessageRequest,
    OutboxMessage,
    RejectionItem,
    ReviewItem,
    SessionUser,
    CamDataRequest,
    CamOverrideRequest,
    CamRegenerateRequest,
    CamRegenerateResult,
    CamWordsRequest,
    CamTemplate,
    CamTemplateChoice,
    CamTemplateCreate,
    CamTemplates,
    LapApplicantChange,
    LapCaseCreate,
    LapCaseDetail,
    LapForm,
    LapLoanChange,
    LapPropertyChange,
    LapRemoval,
)
from .deps import bearer_token, current_user, get_conn, require
from .lap import create as lap_create, edit as lap_edit, intake as lap_intake, read as lap_read
from .lap.config import load_lap_config
from .contracts.lap_extras import (
    IndicativeEligibility,
    LapDocumentType,
    LapDraft,
    LapDraftBody,
    LapDraftSummary,
    LapPrefill,
    LapPrefillRequest,
)
from .lap import (
    document_types as lap_document_types,
    drafts as lap_drafts,
    indicative as lap_indicative,
    prefill as lap_prefill,
    verifications as lap_verifications,
    verification_packs as lap_verification_packs,
)
from .contracts.lap_verifications import LapVerificationChange, LapVerifications
from .contracts.lap_income import LapIncomeAssessment, LapIncomeChoice
from .lap import income as lap_income
from .lap.income_config import authored_programs as load_lap_income_programs
from .contracts.lap_verification_packs import LapVerificationPack
from .lap.policy import authored_policy as load_lap_policy
from .lap.prefill_config import load_vocabulary as load_lap_vocabulary
from .lap.verification_config import load_verification_config as load_lap_verification_config
from .lap.required_fields import load_required_fields as load_lap_required_fields
from .store import data_root
from .units import UNITS
from .util import now_iso

_log = logging.getLogger("creditiq.api")

# Keys from git-ignored files (workflow/private/), where the environment does not carry them.
keys.load()
# The LAP form's configuration is checked now, so a mistake in config/lap_intake.yaml stops the engine at start.
load_lap_config()
# So are the words a pasted message is read with (config/lap_prefill.yaml) and the policy of the indicative
# eligibility (config/lap_grids.yaml, read at run time from the published section `lap_grids`).
load_lap_vocabulary()
load_lap_policy()
# And the income programs (config/lap_income_programs.yaml, read at run time from the published section
# `lap_income_programs`), against the form and the terminology.
load_lap_income_programs()
# And the verifications a case is checked by (config/lap_verifications.yaml), with every label it names.
load_lap_verification_config()
# And the bare minimum each applicant and property must show (config/lap_required_fields.yaml), against the
# document fields, the form and the loan against property cross-checks it names.
load_lap_required_fields()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """The processing worker runs beside the API (F-02.3); CREDITIQ_WORKER=0
    leaves jobs to `creditiq jobs run`. The products (config/app.yaml) and their forms
    (config/intake.yaml) are checked first, so a deployment file naming what is not defined stops
    the engine at start rather than at the first new appraisal. What a stopped engine left in the
    intake spool is removed."""
    intake.schema()
    uploads.clear_intake_spool(data_root())
    worker = None
    if os.environ.get("CREDITIQ_WORKER", "1") != "0":
        worker = jobs.Worker(data_root)
        worker.start()
    try:
        yield
    finally:
        if worker is not None:
            worker.stop()


app = FastAPI(title="CreditIQ engine (RBL Bank instance)", version="0.1.0", lifespan=lifespan)


@app.exception_handler(configstore_reader.NoPublishedConfig)
async def _no_published_config(_request: Request, exc: configstore_reader.NoPublishedConfig) -> Response:
    """A read of configuration the published version does not hold (none published yet, or a section added
    since the last publish) is 503 with the engine's words, so the screen says the configuration needs
    publishing. Uncaught it would be a 500 without the CORS headers, which a browser reports as the service
    being unreachable."""
    return JSONResponse(status_code=503, content={"detail": str(exc)})

# The frontend dev server and this API run as separate local processes.
# Browsers treat localhost and 127.0.0.1 as distinct origins, so both are
# listed for whichever host the frontend happens to be opened on.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        # Other frontend origins, comma separated (for a non-default dev port).
        *[o.strip() for o in os.environ.get("CREDITIQ_FRONTEND_ORIGINS", "").split(",") if o.strip()],
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _published_version() -> str | None:
    try:
        return configstore_reader.published_version(data_root())["version"]
    except configstore_reader.NoPublishedConfig:
        return None


def _case_for(conn: sqlite3.Connection, case_id: str, user: dict) -> CaseDetail:
    """The case, if it exists and this user may see it (an RM sees only
    cases they created). Otherwise 404, so existence is not disclosed."""
    case = cases.get_case(conn, case_id)
    if case is None or ("case.read.all" not in user["permissions"] and case.created_by != user["id"]):
        raise HTTPException(status_code=404, detail=f"no case {case_id!r}")
    return case


def _assessed_case(conn: sqlite3.Connection, case_id: str, user: dict) -> CaseDetail:
    """The case, refused with 409 while the assessment gate is shut (F-13). The screens
    lock these tabs; this is the same rule on the server, so the data is not reachable
    by asking for it directly."""
    case = _case_for(conn, case_id, user)
    if not case.assessment_opened_at:
        raise HTTPException(status_code=409, detail="assessment_not_open")
    return case


# --- Service ---


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "config_version": _published_version()}


# --- Session (F-03) ---


@app.post("/api/auth/login", response_model=LoginResponse)
def login(body: LoginRequest, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    result = auth.login(conn, body.email, body.password)
    if result is None:
        raise HTTPException(status_code=401, detail="invalid email or password")
    return result


@app.get("/api/auth/session", response_model=SessionUser)
def session(user: dict = Depends(current_user)) -> dict:
    return user


@app.post("/api/auth/logout", status_code=204)
def logout(token: str = Depends(bearer_token), conn: sqlite3.Connection = Depends(get_conn)) -> None:
    auth.logout(conn, token)


def _options(items: list[dict], ids: tuple[str, ...] | None = None) -> list[dict]:
    """Option lists as the screens take them, in the configured order; `ids` keeps only those named."""
    return [{"id": o["id"], "label": o["label"]} for o in items if ids is None or o["id"] in ids]


def _product_meta(p: ProductConfig) -> dict:
    """A product with the lists a case of it may carry (config/app.yaml `products`)."""
    return {
        "id": p.id, "label": p.label, "prefix": p.prefix,
        "case_types": _options(option_list("case_types"), (*p.case_types, "unknown")),
        "stages": _options(option_list("bank_stages"), p.stages),
        "customer_types": _options(customer_type_options(), p.customer_types),
        "programs": _options(load_app_config().get("programs", []), p.programs),
        "minimum": list(p.minimum),
        "form": _raw_product(p.id).get("form"),
        "tabs": _raw_product(p.id).get("tabs"),
    }


def _raw_product(product_id: str) -> dict:
    """A product's entry in config/app.yaml as written (its `form` and `tabs`)."""
    return next((o for o in option_list("products") if o["id"] == product_id), {})


@app.get("/api/meta", response_model=Meta)
def meta(_: dict = Depends(current_user)) -> dict:
    cfg = load_app_config()
    return {
        "channels": [{"id": c["id"], "label": c["label"]} for c in cfg["channels"]],
        "constitutions": [{"id": c["id"], "label": c["label"]} for c in cfg["constitutions"]],
        "facilities": [{"id": f["id"], "label": f["label"]} for f in cfg["facilities"]],
        "products": [_product_meta(p) for p in config_products()],
        "product_default": option_default("products"),
        "customer_types": _options(customer_type_options()),
        "programs": _options(cfg.get("programs", [])),
        "intake": intake.schema(),
        "form_field_max_kb": uploads.limits().max_case_part // 1024,
        "case_types": [{"id": o["id"], "label": o["label"]} for o in option_list("case_types")],
        "branches": [{"id": o["id"], "label": o["label"]} for o in option_list("branches")],
        "bank_stages": [{"id": o["id"], "label": o["label"]} for o in option_list("bank_stages")],
        "bank_stage_default": option_default("bank_stages"),
        "case_create_minimum": cfg["case_create_minimum"],
        "features": {"integrity_checks": feature_enabled("integrity_checks"),
                     "model_usage": feature_enabled("model_usage")},
        # A product created from the LAP form labels its cases with the form's case types.
        "product_case_types": {o["id"]: [c.model_dump() for c in load_lap_config().options["case_types"]]
                               for o in option_list("products") if o.get("form") == "lap"},
    }


# --- Cases (F-01) ---


@app.get("/api/cases", response_model=list[CaseSummary])
def list_cases(user: dict = Depends(require("case.read")), conn: sqlite3.Connection = Depends(get_conn)):
    only = None if "case.read.all" in user["permissions"] else user["id"]
    return cases.list_cases(conn, only_created_by=only)


@app.get("/api/dashboard", response_model=Dashboard)
def workbench(
    limit: int = Query(dashboard.DEFAULT_LIMIT, ge=1, le=dashboard.MAX_LIMIT),
    offset: int = Query(0, ge=0),
    stage: str = "",
    mine: bool = False,
    review: bool = False,
    user: dict = Depends(require("case.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """The opening Workbench: one page of the cases in flight, filtered, with the counts over every case."""
    only = None if "case.read.all" in user["permissions"] else user["id"]
    return dashboard.page(conn, only_created_by=only, user_id=user["id"], limit=limit, offset=offset, stage=stage,
                          mine=mine, review=review)


@app.get("/api/dashboard/readiness", response_model=DashboardReadiness)
def workbench_readiness(
    user: dict = Depends(require("case.read")),
    _: dict = Depends(require("checklist.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """How many cases in progress are ready for credit, and the blocking items still open across them."""
    only = None if "case.read.all" in user["permissions"] else user["id"]
    try:
        return dashboard.readiness(conn, data_root(), only_created_by=only)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.post(
    "/api/cases",
    response_model=CaseDetail,
    status_code=201,
    responses={409: {"model": DuplicateConflictResponse,
                     "description": "A matching case exists; give duplicate_override_reason to create anyway."}},
)
def create_case(
    body: CaseCreate, user: dict = Depends(require("case.create")), conn: sqlite3.Connection = Depends(get_conn)
):
    root = data_root()
    try:
        created = case_create.create_case(
            conn,
            body,
            created_by=user["id"],
            config_version=_published_version(),
            root=root,
            name_threshold=parties.name_tolerance(root),
        )
    except cases.DuplicateCase as e:
        # F-04.5: offer "Open it" or "Create anyway" (with a reason).
        raise _duplicate_conflict(e, user) from e
    except cases.CaseError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    _refresh_after_create(conn, root, created.id)
    return cases.get_case(conn, created.id) or created


def _duplicate_conflict(e: cases.DuplicateCase, user: dict) -> HTTPException:
    """409 for a duplicate (F-04.5): the matching cases this user may open in full, and of any other RM's
    only the number and the RM, so the check does not disclose what the user may not read."""
    visible, elsewhere = cases.split_duplicates(e.duplicates, e.owners, user)
    detail = DuplicateConflict(message=str(e), duplicates=visible, duplicates_elsewhere=elsewhere)
    return HTTPException(status_code=409, detail=detail.model_dump())


def _refresh_after_create(conn: sqlite3.Connection, root, case_id: str) -> None:
    """The created case's derived state (checklist, parties, ...). The case is committed whatever happens
    here: a failure is logged and the next refresh builds it."""
    try:
        pipeline.refresh_case(conn, root, case_id)
    except configstore_reader.NoPublishedConfig:
        pass  # derived state is built once configuration is published
    except Exception:
        _log.exception("case %s was created; its derived state was not rebuilt", case_id)


_INTAKE_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["case", "files"],
                    "properties": {
                        "case": {
                            "type": "string",
                            "description": "The case to create: a CaseCreate as JSON, at most "
                                           "uploads.max_form_field_kb (Meta.form_field_max_kb).",
                        },
                        "files": {"type": "array", "items": {"type": "string", "format": "binary"}},
                        "channel": {"type": "string", "description": "How the files arrived; default upload."},
                    },
                },
                "encoding": {"case": {"contentType": "application/json"}},
            }
        },
    }
}


def _refuse(code: str, message: str, **extra) -> HTTPException:
    """422 with an IntakeRefusal: nothing was created."""
    return HTTPException(status_code=422, detail=IntakeRefusal(code=code, message=message, **extra).model_dump())


def _intake_refusal(e: cases.CaseError) -> HTTPException:
    """The IntakeRefusal for a case the engine would not create."""
    if isinstance(e, case_create.MinimumMissing):
        return _refuse("minimum_missing", str(e), missing=e.missing)
    if isinstance(e, case_create.TooFewFiles):
        return _refuse("too_few_files", str(e), min_files=e.min_files, registered=e.registered)
    if isinstance(e, case_create.IdentifierInvalid):
        return _refuse("identifier_invalid", str(e))
    return _refuse("case_invalid", str(e))


def _intake_case(receiver: uploads.MultipartReceiver) -> CaseCreate:
    """The `case` part of the one-request create, refused whole when it is missing, larger than the
    configured limit (never cut short) or not a valid CaseCreate."""
    if "case" in receiver.oversize_fields:
        kb = receiver.limits.max_case_part // 1024
        raise _refuse("case_part", f"the case part is larger than the {kb} KB limit")
    text = receiver.fields.get("case")
    if text is None or not text.strip():
        raise _refuse("case_part", "no case in the request (multipart field 'case')")
    try:
        return CaseCreate.model_validate_json(text)
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(str(p) for p in err['loc']) or 'case'}: {err['msg']}" for err in e.errors())
        raise _refuse("case_part", f"the case part is not a valid case: {problems}") from None


def _upload_channel(receiver: uploads.MultipartReceiver) -> str:
    """How the files arrived: a configured channel, or "upload" when the request names none."""
    if "channel" in receiver.oversize_fields:
        raise uploads.UploadError(f"the channel field is larger than the {receiver.limits.max_form_field // 1024} KB limit")
    channel = (receiver.fields.get("channel") or "").strip() or "upload"
    if channel != "upload" and channel not in option_ids("channels"):
        raise uploads.UploadError(f"unknown channel {channel!r}")
    return channel


async def _receive(request: Request, spool, lim: uploads.Limits, text_fields: dict[str, int] | None = None):
    """The multipart body streamed to the spool under the request limits (UploadError, MultipartParseError);
    on a refusal the files spooled so far are removed."""
    uploads.check_content_length(request.headers.get("content-length"), lim)
    receiver = uploads.MultipartReceiver(request.headers.get("content-type", ""), spool, lim, text_fields)
    try:
        async for chunk in request.stream():
            await run_in_threadpool(receiver.write, chunk)
        receiver.finish()
    except BaseException:
        receiver.discard()
        raise
    return receiver


def _create_with_files(root, body: CaseCreate, user: dict, channel: str, receiver: uploads.MultipartReceiver,
                       staging) -> tuple[CaseDetail, UploadResult]:
    conn = db.connect(root)
    try:
        created, result = case_create.create_case_with_files(
            conn, root, body, created_by=user["id"], config_version=_published_version(),
            name_threshold=parties.name_tolerance(root), channel=channel, parts=receiver.parts, staging=staging,
        )
        _refresh_after_create(conn, root, created.id)
        return cases.get_case(conn, created.id) or created, result
    finally:
        conn.close()


async def _remove_staging(staging) -> None:
    """The request's staging folder removed even when the request is cancelled part-way."""
    with anyio.CancelScope(shield=True):
        await run_in_threadpool(shutil.rmtree, staging, True)


@app.post(
    "/api/cases/intake",
    response_model=IntakeCreated,
    status_code=201,
    openapi_extra=_INTAKE_BODY,
    responses={409: {"model": DuplicateConflictResponse,
                     "description": "A matching case exists; give duplicate_override_reason to create anyway."},
               422: {"model": IntakeRefusalResponse, "description": "Nothing was created."}},
)
async def create_case_with_files(request: Request, user: dict = Depends(require("case.create"))):
    """The New appraisal screen's Create: the case (multipart field `case`, a CaseCreate as JSON) and its
    files (field `files`, repeatable; single files or ZIP archives) in one request, stored together or not
    at all. Refused (422, an IntakeRefusal) when the body is over the request limits, the case part is
    missing, too large or invalid, the product's minimum is not met, an identifier is not valid for its
    box, or fewer files than the product needs are received as new documents; 409 on a duplicate without
    an override reason. Needs document.upload as well as case.create."""
    if "document.upload" not in user["permissions"]:
        raise HTTPException(status_code=403, detail=f"role {user['role']!r} lacks 'document.upload'")
    root, lim = data_root(), uploads.limits()
    staging = await run_in_threadpool(uploads.intake_staging, root)
    try:
        try:
            receiver = await _receive(request, staging / "incoming", lim,
                                      {"case": lim.max_case_part, "channel": lim.max_form_field})
            channel = _upload_channel(receiver)
        except (uploads.UploadError, MultipartParseError) as e:
            raise _refuse("bad_body", str(e)) from e
        body = _intake_case(receiver)
        try:
            created, result = await run_in_threadpool(_create_with_files, root, body, user, channel, receiver, staging)
        except cases.DuplicateCase as e:
            raise _duplicate_conflict(e, user) from e
        except cases.CaseError as e:
            raise _intake_refusal(e) from e
    finally:
        await _remove_staging(staging)
    return {"case": created, "upload": result}


@app.get("/api/cases/{case_id}", response_model=CaseDetail)
def get_case(case_id: str, user: dict = Depends(require("case.read")), conn: sqlite3.Connection = Depends(get_conn)):
    return _case_for(conn, case_id, user)


@app.get("/api/cases/{case_id}/progress", response_model=CaseProgress)
def case_progress(
    case_id: str, user: dict = Depends(require("case.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """FRD §6: each processing stage's status and counts, for the stage
    progress in the case workspace. Counts only, so every role may read it."""
    case = _case_for(conn, case_id, user)
    try:
        return progress.compute(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.post("/api/cases/{case_id}/assessment", response_model=CaseDetail)
def open_assessment(
    case_id: str,
    body: CreateCaseRequest | None = None,
    user: dict = Depends(require("review.decide")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-13: create the case, opening cross-verification, policy checks and the outputs.

    `review.decide`, because it is the decision that intake is complete: the analyst and the
    credit manager hold it, the RM does not.

    Refused with 409 while completeness is not satisfied; the body names the blockers so the
    screen can say which one. With a `reason`, the case is created anyway and the reason, the
    person and what was still open are recorded (F-04.10). Pressing it twice is harmless: the
    case is returned unchanged.
    """
    case = _case_for(conn, case_id, user)
    try:
        return cases.open_assessment(conn, data_root(), case, user["id"], body.reason if body else None)
    except cases.GateNotMet as e:
        raise HTTPException(status_code=409, detail={"error": "assessment_not_open", "blockers": e.blockers}) from e
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.post("/api/cases/{case_id}/identifiers/{field}", response_model=CaseDetail)
def record_identifier(case_id: str, field: str, body: IdentifierRecord, user: dict = Depends(require("review.decide")),
                      conn: sqlite3.Connection = Depends(get_conn)) -> CaseDetail:
    """F-10: take the PAN, GSTIN or CIN every document agrees on onto the case, then re-run the case's
    checks against it."""
    _case_for(conn, case_id, user)
    try:
        cases.record_identifier(conn, case_id, field, body.value, actor=user["id"])
    except cases.IdentifierError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    pipeline.refresh_case(conn, data_root(), case_id)
    case = cases.get_case(conn, case_id)
    assert case is not None
    return case


@app.delete("/api/cases/{case_id}", status_code=204)
def delete_case(
    case_id: str,
    body: CaseDeleteRequest,
    user: dict = Depends(require("case.delete")),
    conn: sqlite3.Connection = Depends(get_conn),
) -> None:
    """F-01.5: delete a case and everything it owns, so testing can start
    again. An RM may delete only their own cases. The decision log keeps a
    record of the deletion; the case ID is not reused."""
    _case_for(conn, case_id, user)
    try:
        cases.delete_case(conn, case_id, actor=user["id"], reason=body.reason.strip(), root=data_root())
    except cases.CaseBusy as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except cases.CaseError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# --- Loan against property (L-01 to L-04): cases created from their own form ---


@app.get("/api/lap/form", response_model=LapForm)
def lap_form(user: dict = Depends(require("case.create"))) -> LapForm:
    """L-02: the form a LAP case is created from (config/lap_intake.yaml): its sections, the lists its
    fields offer, and the signed-in user's branch, which the loan takes when none is chosen."""
    config = load_lap_config()
    return LapForm(options=config.options, sections=list(config.sections),
                   branch_default=branch_for_label(user.get("branch")))


@app.post("/api/lap/cases", response_model=CaseDetail, status_code=201)
def create_lap_case(
    body: LapCaseCreate, user: dict = Depends(require("case.create")), conn: sqlite3.Connection = Depends(get_conn)
):
    """L-02: create a LAP case from its form. 422 names each value missing and each value refused (with
    its reason); 409 lists the cases with an applicant's PAN or the application ID (L-02.3), as the
    business-banking create does, until a duplicate_override_reason is given."""
    root = data_root()
    try:
        created = lap_create.create_lap_case(conn, body, created_by=user["id"], config_version=_published_version())
    except lap_intake.LapRefused as e:
        raise HTTPException(
            status_code=422,
            detail={"code": e.code, "message": e.message, "missing": e.missing, "invalid": e.invalid},
        ) from e
    except lap_create.DuplicateLapCase as e:
        raise HTTPException(
            status_code=409,
            detail={"message": str(e), "duplicates": [d.model_dump() for d in e.duplicates]},
        ) from e
    try:
        pipeline.refresh_case(conn, root, created.id)
    except configstore_reader.NoPublishedConfig:
        pass  # derived state is built once configuration is published
    return created


@app.get("/api/lap/cases/{case_id}", response_model=LapCaseDetail)
def get_lap_case(
    case_id: str, user: dict = Depends(require("case.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """What a LAP case's form stored: the loan, the applicants and the properties. 404 for a case this
    user may not see, and for a case not created from the form."""
    _case_for(conn, case_id, user)
    lap = lap_read.lap_case(conn, case_id)
    if lap is None:
        raise HTTPException(status_code=404, detail=f"case {case_id!r} has no loan against property form")
    return lap


def _lap_change(conn: sqlite3.Connection, case_id: str, user: dict, make) -> LapCaseDetail:
    """A change to a LAP case after creation (L-03.7): needs the permission to create cases and sight of
    this case (404 otherwise). 422 names each value missing or refused, as creation does; 404 for a row
    the case does not have; 409 for a change that is not allowed. The query list follows the change."""
    _case_for(conn, case_id, user)
    try:
        detail = make()
    except lap_intake.LapRefused as e:
        raise HTTPException(
            status_code=422,
            detail={"code": e.code, "message": e.message, "missing": e.missing, "invalid": e.invalid},
        ) from e
    except lap_edit.LapEditError as e:
        raise HTTPException(status_code=404 if e.missing else 409, detail=str(e)) from e
    try:
        pipeline.refresh_case(conn, data_root(), case_id)
    except configstore_reader.NoPublishedConfig:
        pass  # derived state is built once configuration is published
    return detail


@app.put("/api/lap/cases/{case_id}/applicants/{key}", response_model=LapCaseDetail)
def change_lap_applicant(
    case_id: str, key: str, body: LapApplicantChange, user: dict = Depends(require("case.create")),
    conn: sqlite3.Connection = Depends(get_conn),
) -> LapCaseDetail:
    """L-03.7: change an applicant's profile, role, other income or any value of the row, with a reason."""
    return _lap_change(conn, case_id, user, lambda: lap_edit.change_applicant(
        conn, case_id, key, body.values, actor=user["id"], reason=body.reason))


@app.post("/api/lap/cases/{case_id}/applicants", response_model=LapCaseDetail, status_code=201)
def add_lap_applicant(
    case_id: str, body: LapApplicantChange, user: dict = Depends(require("case.create")),
    conn: sqlite3.Connection = Depends(get_conn),
) -> LapCaseDetail:
    """L-03.7: add a co-applicant or guarantor, under the next key, with a reason."""
    return _lap_change(conn, case_id, user, lambda: lap_edit.add_applicant(
        conn, case_id, body.values, actor=user["id"], reason=body.reason))


@app.post("/api/lap/cases/{case_id}/applicants/{key}/removal", response_model=LapCaseDetail)
def remove_lap_applicant(
    case_id: str, key: str, body: LapRemoval, user: dict = Depends(require("case.create")),
    conn: sqlite3.Connection = Depends(get_conn),
) -> LapCaseDetail:
    """L-03.7: take a co-applicant or guarantor off the case, with a reason. The applicant cannot be
    removed. Documents on file stay, unattributed where they matched this person."""
    return _lap_change(conn, case_id, user, lambda: lap_edit.remove_applicant(
        conn, case_id, key, actor=user["id"], reason=body.reason))


@app.put("/api/lap/cases/{case_id}/properties/{key}", response_model=LapCaseDetail)
def change_lap_property(
    case_id: str, key: str, body: LapPropertyChange, user: dict = Depends(require("case.create")),
    conn: sqlite3.Connection = Depends(get_conn),
) -> LapCaseDetail:
    """L-04: change a property's values and its owners, with a reason."""
    return _lap_change(conn, case_id, user, lambda: lap_edit.change_property(
        conn, case_id, key, body.values, actor=user["id"], reason=body.reason))


@app.put("/api/lap/cases/{case_id}/loan", response_model=LapCaseDetail)
def change_lap_loan(
    case_id: str, body: LapLoanChange, user: dict = Depends(require("case.create")),
    conn: sqlite3.Connection = Depends(get_conn),
) -> LapCaseDetail:
    """L-01.3: change the loan's values, the case type among them, with a reason."""
    return _lap_change(conn, case_id, user, lambda: lap_edit.change_loan(
        conn, case_id, body.loan, actor=user["id"], reason=body.reason))


# --- Loan against property: intake extras (L-02.1, L-02.4, L-05, TC-L14) ---


@app.post("/api/lap/proposals", response_model=LapPrefill)
def propose_lap_values(body: LapPrefillRequest, _: dict = Depends(require("case.create"))) -> LapPrefill:
    """L-02.1: read a pasted RM message into proposed values for the LAP form, each with where in the message
    it was read. Stores nothing; the person reviews and applies."""
    return lap_prefill.propose(body.text)


def _draft_call(make):
    try:
        return make()
    except lap_drafts.DraftRefused as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except lap_drafts.DraftNotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get("/api/lap/drafts", response_model=list[LapDraftSummary])
def list_lap_drafts(user: dict = Depends(require("case.create")), conn: sqlite3.Connection = Depends(get_conn)):
    """L-02.4: this person's saved forms, the latest first."""
    return lap_drafts.list_mine(conn, user["id"])


@app.post("/api/lap/drafts", response_model=LapDraft, status_code=201)
def save_lap_draft(body: LapDraftBody, user: dict = Depends(require("case.create")),
                   conn: sqlite3.Connection = Depends(get_conn)):
    """L-02.4: save the form as a draft. A draft has no case ID and no checklist, and holds no files."""
    return _draft_call(lambda: lap_drafts.save(conn, user["id"], body))


@app.get("/api/lap/drafts/{draft_id}", response_model=LapDraft)
def get_lap_draft(draft_id: str, user: dict = Depends(require("case.create")),
                  conn: sqlite3.Connection = Depends(get_conn)):
    return _draft_call(lambda: lap_drafts.get(conn, user["id"], draft_id))


@app.put("/api/lap/drafts/{draft_id}", response_model=LapDraft)
def replace_lap_draft(draft_id: str, body: LapDraftBody, user: dict = Depends(require("case.create")),
                      conn: sqlite3.Connection = Depends(get_conn)):
    return _draft_call(lambda: lap_drafts.save(conn, user["id"], body, draft_id))


@app.delete("/api/lap/drafts/{draft_id}", status_code=204)
def delete_lap_draft(draft_id: str, user: dict = Depends(require("case.create")),
                     conn: sqlite3.Connection = Depends(get_conn)) -> Response:
    _draft_call(lambda: lap_drafts.delete(conn, user["id"], draft_id))
    return Response(status_code=204)


@app.get("/api/lap/cases/{case_id}/indicative-eligibility", response_model=IndicativeEligibility)
def lap_indicative_eligibility(case_id: str, user: dict = Depends(require("case.read")),
                               conn: sqlite3.Connection = Depends(get_conn)):
    """L-05: what the values declared on the form allow (the calculator of L-23). Indicative, never part of
    the CAM. 404 for a case this user may not see, and for a case not created from the form."""
    _case_for(conn, case_id, user)
    result = lap_indicative.indicative(conn, case_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"case {case_id!r} has no loan against property form")
    return result


# --- Loan against property: verifications (L-15) ---


def _verification_call(conn: sqlite3.Connection, case_id: str, user: dict, make) -> LapVerifications:
    """404 for a case this user may not see, for a case not created from the form and for a task the case
    does not have; 409 for an outcome before the report is received; 422 for a value refused."""
    _case_for(conn, case_id, user)
    try:
        return make()
    except lap_verifications.VerificationError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


@app.get("/api/lap/cases/{case_id}/verifications", response_model=LapVerifications)
def lap_verification_list(case_id: str, user: dict = Depends(require("case.read")),
                          conn: sqlite3.Connection = Depends(get_conn)) -> LapVerifications:
    """L-15: the case's legal and technical verifications of each property and its RCU, proposed from
    config/lap_verifications.yaml as the case now stands, each with where it stands."""
    return _verification_call(conn, case_id, user, lambda: lap_verifications.list_tasks(conn, case_id))


@app.patch("/api/lap/cases/{case_id}/verifications/{task_id}", response_model=LapVerifications)
def change_lap_verification(
    case_id: str, task_id: str, body: LapVerificationChange, user: dict = Depends(require("case.create")),
    conn: sqlite3.Connection = Depends(get_conn),
) -> LapVerifications:
    """L-15.3, L-15.4: change a verification (its status, vendor, dates, outcome, remarks or linked
    document), with a reason kept in the decision log. Only the fields sent change."""
    return _verification_call(conn, case_id, user, lambda: lap_verifications.change(
        conn, case_id, task_id, body, actor=user["id"]))


@app.get("/api/lap/cases/{case_id}/verifications/{task_id}/pack", response_model=LapVerificationPack)
def lap_verification_pack(case_id: str, task_id: str, user: dict = Depends(require("case.read")),
                          conn: sqlite3.Connection = Depends(get_conn)) -> LapVerificationPack:
    """L-15.3: what goes to the agency for one verification: the loan and the property or applicant, the contacts
    masked, and the documents with why each was chosen. Nothing is sent."""
    return _verification_call(conn, case_id, user, lambda: lap_verification_packs.build(conn, case_id, task_id))


@app.get("/api/lap/cases/{case_id}/verifications/{task_id}/pack.pdf", response_class=Response)
def lap_verification_pack_pdf(case_id: str, task_id: str, user: dict = Depends(require("case.read")),
                              conn: sqlite3.Connection = Depends(get_conn)) -> Response:
    """The same pack as a PDF."""
    pack = _verification_call(conn, case_id, user, lambda: lap_verification_packs.build(conn, case_id, task_id))
    return Response(content=lap_verification_packs.render_pdf(pack), media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{case_id}-{pack.kind}-pack.pdf"'})


# --- Loan against property: income by program (L-20) ---


def _income_call(make) -> LapIncomeAssessment:
    """404 for a case not created from the form and for an applicant whose income does not count; 422 for a
    program or line the applicant does not have; 409 for one that cannot be worked out yet. A version published
    before the income programs existed is 503 (the NoPublishedConfig handler)."""
    try:
        return make()
    except lap_income.IncomeError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


@app.get("/api/lap/cases/{case_id}/income", response_model=LapIncomeAssessment)
def lap_income_assessment(case_id: str, user: dict = Depends(require("finding.read")),
                          conn: sqlite3.Connection = Depends(get_conn)) -> LapIncomeAssessment:
    """L-20: each applicant's income under every program their documents support, with its working, the program
    applied (chosen, or proposed until someone chooses), the other income and the combined eligible income."""
    case = _assessed_case(conn, case_id, user)
    return _income_call(lambda: lap_income.assess(conn, data_root(), case))


@app.put("/api/lap/cases/{case_id}/income/{key}", response_model=LapIncomeAssessment)
def choose_lap_income(case_id: str, key: str, body: LapIncomeChoice, user: dict = Depends(require("review.decide")),
                      conn: sqlite3.Connection = Depends(get_conn)) -> LapIncomeAssessment:
    """L-20.4, L-20.1a: apply a program to an applicant (or set their income aside), or include or leave out one
    of their other-income lines, with a reason kept in the decision log."""
    case = _assessed_case(conn, case_id, user)
    return _income_call(lambda: lap_income.choose(conn, data_root(), case, key, body, actor=user["id"]))


@app.get("/api/lap/document-types", response_model=list[LapDocumentType])
def lap_document_type_list(_: dict = Depends(require("case.read"))):
    """TC-L14: the document types a person may assign by hand on a loan against property case, beyond the
    published ones."""
    try:
        return lap_document_types.pending_types(data_root())
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


# --- Documents and data (F-05, F-07 to F-09, F-15) ---


@app.get("/api/cases/{case_id}/files", response_model=list[FileRecord])
def case_files(case_id: str, user: dict = Depends(require("case.read")), conn: sqlite3.Connection = Depends(get_conn)):
    _case_for(conn, case_id, user)
    return reads.files(conn, case_id, data_root())


@app.get("/api/cases/{case_id}/documents", response_model=list[LogicalDocument])
def case_documents(
    case_id: str, user: dict = Depends(require("case.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    _case_for(conn, case_id, user)
    return reads.documents(conn, case_id)


@app.get("/api/cases/{case_id}/rejections", response_model=list[RejectionItem])
def case_rejections(
    case_id: str,
    document_type: str | None = None,
    user: dict = Depends(require("case.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """Files and documents that did not pass intake, each with its reason and rule (read-only)."""
    _case_for(conn, case_id, user)
    try:
        return rejections.build(conn, data_root(), case_id, document_type)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cases/{case_id}/additional-information", response_model=list[AdditionalInformation])
def case_additional_information(
    case_id: str,
    document_type: str | None = None,
    user: dict = Depends(require("case.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """What the case's documents print that no field and no table claimed, each item with its page (Story 6.5).
    For the assistant; no screen shows it."""
    _case_for(conn, case_id, user)
    try:
        return extra_data.build(conn, data_root(), case_id, document_type)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cases/{case_id}/extra-data", response_model=list[DocumentExtra])
def case_extra_data(
    case_id: str, user: dict = Depends(require("case.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """Each document's extra data as it was read: the label-and-value lines and the tables no field claimed, with
    their pages. Shown folded under the document on Extracted data."""
    _case_for(conn, case_id, user)
    return extra_data.by_document(conn, case_id)


@app.get("/api/cases/{case_id}/documents/{document_id}/content", response_model=DocumentContent)
def case_document_content(
    case_id: str, document_id: str, user: dict = Depends(require("data.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """One document's content, for the case assistant: what it is (or that it is not identified), its fields and extra
    data with their pages and whether each is confirmed, its figures as statement lines, and its page text from the
    document service's page store, cut to config/app.yaml `document_content`. A bank statement's months count its
    returned cheques only for a reader who may see the bank conduct analysis (output.read, assessment open). Read-only."""
    from . import document_content

    case = _case_for(conn, case_id, user)
    returns = "output.read" in user["permissions"] and bool(case.assessment_opened_at)
    try:
        found = document_content.build(conn, data_root(), case_id, document_id, returns=returns)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    if found is None:
        raise HTTPException(status_code=404, detail=f"no document {document_id!r} on case {case_id!r}")
    return found


@app.post("/api/cases/{case_id}/messages", response_model=OutboxMessage)
def send_case_message(
    case_id: str,
    body: MessageRequest,
    user: dict = Depends(require("message.send")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """Record a customer message for sending. The same idempotency key returns the message already recorded."""
    _case_for(conn, case_id, user)
    try:
        return outbox.record(conn, case_id, user["id"], body)
    except outbox.MessageError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@app.get("/api/cases/{case_id}/messages", response_model=list[OutboxMessage])
def case_messages(
    case_id: str, user: dict = Depends(require("case.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    _case_for(conn, case_id, user)
    return outbox.listing(conn, case_id)


@app.get("/api/cases/{case_id}/fields", response_model=list[FieldValue])
def case_fields(
    case_id: str,
    document_id: str | None = None,
    user: dict = Depends(require("data.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    _case_for(conn, case_id, user)
    return reads.field_values(conn, case_id, document_id)


@app.get("/api/cases/{case_id}/recalculations", response_model=list[Recalculation])
def case_recalculations(
    case_id: str, user: dict = Depends(require("data.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """Each recalculation an approved change on the Extractions tab set off, the latest first: the change,
    who made and approved it, and every figure, norm, cross-check, readiness and authority it moved."""
    _case_for(conn, case_id, user)
    return recalculation.history(conn, case_id)


# --- Completeness (F-12 to F-14) ---


@app.get("/api/cases/{case_id}/checklist", response_model=Readiness)
def case_checklist(
    case_id: str, user: dict = Depends(require("checklist.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    case = _case_for(conn, case_id, user)
    try:
        return reads.readiness(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cases/{case_id}/queries", response_model=list[QueryItem])
def case_queries(
    case_id: str, user: dict = Depends(require("query.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    _case_for(conn, case_id, user)
    try:
        queries.refresh(conn, data_root(), case_id)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return reads.query_items(conn, case_id)


# --- Cross-checks (F-19) and review (F-17) ---


@app.get("/api/cases/{case_id}/facts", response_model=CaseFacts)
def case_facts(
    case_id: str, user: dict = Depends(require("data.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """F-18: the aligned facts the cross-checks compare, each with its evidence."""
    case = _case_for(conn, case_id, user)
    try:
        return facts.compute(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cases/{case_id}/policy", response_model=PolicyAssessment)
def case_policy(
    case_id: str, user: dict = Depends(require("finding.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """F-20: every norm with its required and actual value, source figures and outcome."""
    case = _assessed_case(conn, case_id, user)
    try:
        return policy.assess(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cases/{case_id}/cross-verification", response_model=CrossVerificationView)
def case_cross_verification(
    case_id: str, user: dict = Depends(require("finding.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """F-19: the cross-verification board: every finding of the latest run, the discrepancies ranked
    by credit impact with their sources side by side, and whether submission is blocked."""
    case = _assessed_case(conn, case_id, user)
    try:
        return xv.view(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.post("/api/cases/{case_id}/cross-verification/findings/{finding_id}/decision", response_model=XvItem)
def decide_cross_verification(
    case_id: str,
    finding_id: str,
    body: XvDecisionRequest,
    user: dict = Depends(require("review.decide")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-19, F-17.4: accept, dismiss or escalate a discrepancy, with a comment."""
    case = _case_for(conn, case_id, user)
    try:
        return xv.decide(conn, data_root(), case, finding_id, body, user)
    except xv.XvError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.post("/api/cases/{case_id}/cross-verification/findings/{finding_id}/query", response_model=XvItem)
def query_cross_verification(
    case_id: str,
    finding_id: str,
    user: dict = Depends(require("review.decide")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-14: put what would complete a check that could not run on the pre-login query list."""
    case = _case_for(conn, case_id, user)
    try:
        return xv.add_query(conn, data_root(), case, finding_id, user)
    except xv.XvError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cases/{case_id}/approving-authority", response_model=ApprovingAuthority)
def case_approving_authority(
    case_id: str, user: dict = Depends(require("finding.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """F-21: the authority the case needs under the published matrix, and the rules that set it."""
    case = _case_for(conn, case_id, user)
    try:
        return approval.required(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail="approval matrix not published") from e


@app.get("/api/cases/{case_id}/comparison", response_model=CaseComparison)
def case_comparison(
    case_id: str, user: dict = Depends(require("comparison.adjudicate")), conn: sqlite3.Connection = Depends(get_conn)
):
    """F-25: CreditIQ against RBL's confirmed reference record, deviations and approving authority."""
    case = _case_for(conn, case_id, user)
    try:
        return comparison.compare(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.post("/api/cases/{case_id}/reference/confirm", response_model=ReferenceRecord)
def confirm_reference(
    case_id: str, user: dict = Depends(require("comparison.adjudicate")), conn: sqlite3.Connection = Depends(get_conn)
):
    """F-25.1: the RBL reviewer confirms the imported record (never the person who imported it)."""
    _case_for(conn, case_id, user)
    try:
        return reference.confirm(conn, case_id, user)
    except reference.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except reference.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@app.put("/api/cases/{case_id}/comparison/{area}/{key}/adjudication", response_model=ComparisonItem)
def adjudicate_comparison_item(
    case_id: str,
    area: ComparisonArea,
    key: str,
    body: AdjudicationRequest,
    user: dict = Depends(require("comparison.adjudicate")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-25.4: the reviewer's verdict on a difference or a new deviation, with a reason."""
    case = _case_for(conn, case_id, user)
    try:
        return comparison.adjudicate(conn, data_root(), case, area, key, body, user)
    except comparison.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except comparison.NotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except comparison.Conflict as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cases/{case_id}/spread", response_model=Spread)
def case_spread(
    case_id: str, user: dict = Depends(require("output.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """F-22: the spread (interim layout) with ratios and the working-capital assessment."""
    case = _assessed_case(conn, case_id, user)
    try:
        return spread.build(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.post("/api/cases/{case_id}/statement-edits", response_model=CellEdit, status_code=201)
def edit_statement_line(
    case_id: str,
    body: StatementEditRequest,
    user: dict = Depends(require("review.decide")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-22.3: set a statement line to a person's figure, in the unit the statement prints, with a
    reason. The document's own figure is kept beside it; the norms, the memo and the spread all follow."""
    case = _assessed_case(conn, case_id, user)
    try:
        return statement_edits.edit(conn, data_root(), case, body, user)
    except statement_edits.EditError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.post("/api/cases/{case_id}/statement-edits/{edit_id}/revert", status_code=204)
def revert_statement_edit(
    case_id: str,
    edit_id: str,
    body: StatementRevertRequest,
    user: dict = Depends(require("review.decide")),
    conn: sqlite3.Connection = Depends(get_conn),
) -> None:
    """Put the statement's own figure back; the edit stays in the history."""
    case = _assessed_case(conn, case_id, user)
    try:
        statement_edits.revert(conn, data_root(), case, edit_id, body.reason, user)
    except statement_edits.EditError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


# --- Bank-statement transactions (the Banking view of the Financials section) ---


@app.get("/api/cases/{case_id}/transactions", response_model=TxnPage)
def case_transactions(
    case_id: str,
    category: str | None = None,
    account: str | None = None,
    status: str | None = None,
    month: str | None = None,
    counterparty: str | None = None,
    flag: str | None = None,
    q: str | None = None,
    needs_review: bool | None = None,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    user: dict = Depends(require("output.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """The case's statement transactions with their categories, filtered; behind the assessment gate."""
    case = _assessed_case(conn, case_id, user)
    try:
        bank_txns.ensure_current(conn, data_root(), case)
        return bank_txns.list_rows(conn, data_root(), case_id, category=category, account=account, status=status,
                                   month=month, counterparty=counterparty, flag=flag, q=q, needs_review=needs_review,
                                   limit=limit, offset=offset)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cases/{case_id}/transactions/summary", response_model=TxnSummary)
def case_transactions_summary(
    case_id: str, user: dict = Depends(require("output.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """Totals by category and by month, and how many rows the rules settled, a person settled, or nothing has."""
    case = _assessed_case(conn, case_id, user)
    try:
        bank_txns.ensure_current(conn, data_root(), case)
        return bank_txns.summary(conn, data_root(), case_id)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cases/{case_id}/transactions/conduct", response_model=BankConduct)
def case_bank_conduct(
    case_id: str, user: dict = Depends(require("output.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """Cash, returns, concentration, round trips, balances, salary and statutory payments, promoter flows,
    unusual entries and the integrity of the statements, with thresholds from configuration."""
    case = _assessed_case(conn, case_id, user)
    try:
        return bank_conduct.compute(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.put("/api/cases/{case_id}/transactions/{txn_id}/category", response_model=TxnRow)
def case_transaction_categorise(
    case_id: str, txn_id: str, body: TxnCategoryRequest, user: dict = Depends(require("review.decide")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """A person files one transaction under a category, with the reason. The rules are not changed."""
    case = _assessed_case(conn, case_id, user)
    try:
        bank_txns.ensure_current(conn, data_root(), case)
        return bank_txns.set_category(conn, data_root(), case, txn_id, body.category, body.reason, actor=user["id"])
    except bank_txns.TxnError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


@app.delete("/api/cases/{case_id}/transactions/{txn_id}/category", response_model=TxnRow)
def case_transaction_clear(
    case_id: str, txn_id: str, user: dict = Depends(require("review.decide")), conn: sqlite3.Connection = Depends(get_conn)
):
    """Take a person's decision off a transaction; it returns to how the rules (or the model) read it."""
    case = _assessed_case(conn, case_id, user)
    try:
        return bank_txns.clear_category(conn, data_root(), case, txn_id, actor=user["id"])
    except bank_txns.TxnError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


@app.get("/api/cases/{case_id}/pd-note", response_model=PdNote)
def case_pd_note(
    case_id: str, user: dict = Depends(require("output.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """F-24: questions for the personal discussion, ranked, each tied to its source."""
    case = _assessed_case(conn, case_id, user)
    try:
        return pd_note.build(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cases/{case_id}/cam", response_model=Cam)
def case_cam(
    case_id: str, user: dict = Depends(require("output.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    """F-23: the draft CAM, every figure cited, ending in the structured summary."""
    case = _assessed_case(conn, case_id, user)
    try:
        return cam.build(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


# --- The draft CAM's review (F-23): a section in a person's words, a copilot redraft, a figure
# overridden, data asked for. Each answers the memo as it now reads.


def _review_cam(conn: sqlite3.Connection, case_id: str, user: dict) -> Cam:
    case = _assessed_case(conn, case_id, user)
    try:
        return cam.build(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


def _reviewed(conn: sqlite3.Connection, case_id: str, user: dict, change) -> Cam:
    memo = _review_cam(conn, case_id, user)
    try:
        change(memo)
    except cam_review.ReviewError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return _review_cam(conn, case_id, user)


@app.put("/api/cases/{case_id}/cam/sections/{section_id}/words", response_model=Cam)
def cam_words(case_id: str, section_id: str, body: CamWordsRequest, user: dict = Depends(require("review.decide")),
              conn: sqlite3.Connection = Depends(get_conn)):
    """A section in a person's words, or a copilot redraft a person keeps."""
    state = "regenerated" if body.source == "copilot" else "edited"
    return _reviewed(conn, case_id, user, lambda memo: cam_review.save_words(
        conn, memo, section_id, body.paragraphs, user, state=state, model=body.model if state == "regenerated" else None))


@app.delete("/api/cases/{case_id}/cam/sections/{section_id}/words", response_model=Cam)
def cam_restore(case_id: str, section_id: str, user: dict = Depends(require("review.decide")),
                conn: sqlite3.Connection = Depends(get_conn)):
    """Back to the engine's draft of the section."""
    return _reviewed(conn, case_id, user, lambda memo: cam_review.restore(conn, memo, section_id, user))


@app.post("/api/cases/{case_id}/cam/sections/{section_id}/regenerate", response_model=CamRegenerateResult)
def cam_regenerate(case_id: str, section_id: str, body: CamRegenerateRequest,
                   user: dict = Depends(require("review.decide")), conn: sqlite3.Connection = Depends(get_conn)):
    """The copilot's redraft of a section, for a person to keep or discard; nothing is kept yet."""
    memo = _review_cam(conn, case_id, user)
    cfg = configstore_reader.load_cam(data_root()).copilot
    try:
        paragraphs, recorded = cam_copilot.regenerate(conn, memo, section_id, body.instruction, cfg)
    except cam_copilot.CopilotError as e:
        # The kind of failure, for the screen to word it (terminology/rbl.yaml); the engine's words beside it.
        detail = {"message": str(e), "kind": e.kind} if e.kind else str(e)
        raise HTTPException(status_code=e.status, detail=detail) from e
    except cam_review.ReviewError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return CamRegenerateResult(paragraphs=paragraphs, model=cfg.model, recorded=recorded)


@app.post("/api/cases/{case_id}/cam/sections/{section_id}/overrides", response_model=Cam)
def cam_override(case_id: str, section_id: str, body: CamOverrideRequest,
                 user: dict = Depends(require("review.decide")), conn: sqlite3.Connection = Depends(get_conn)):
    """A figure overridden, with the value drafted and the reason, kept with who and when."""
    return _reviewed(conn, case_id, user, lambda memo: cam_review.add_override(
        conn, memo, section_id, body.figure, body.original, body.value, body.reason, user))


@app.post("/api/cases/{case_id}/cam/sections/{section_id}/requests", response_model=Cam)
def cam_request(case_id: str, section_id: str, body: CamDataRequest,
                user: dict = Depends(require("review.decide")), conn: sqlite3.Connection = Depends(get_conn)):
    """More data asked for from a section; it goes on the query list."""
    def change(memo: Cam) -> None:
        cam_review.add_request(conn, memo, section_id, body.text, user)
        queries.refresh(conn, data_root(), case_id)
    return _reviewed(conn, case_id, user, change)


# --- CAM templates (F-23; FRD decision C.4-12): the layouts a memo can follow, and each case's.


def _cam_config():
    try:
        return configstore_reader.load_cam(data_root())
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/cam/templates", response_model=CamTemplates)
def cam_template_list(user: dict = Depends(require("output.read")), conn: sqlite3.Connection = Depends(get_conn)):
    """Every template, the default first, with the parts a new one may draw on."""
    config = _cam_config()
    return CamTemplates(
        templates=[cam_templates.view(t) for t in cam_templates.templates(conn, config)],
        parts=[{"kind": p.kind, "id": p.id, "title": p.title} for p in cam_templates.catalogue(config)],
        closing=[config.summary_title, config.recommendation_title],
    )


@app.post("/api/cam/templates", response_model=CamTemplate, status_code=201)
def cam_template_create(body: CamTemplateCreate, user: dict = Depends(require("review.decide")),
                        conn: sqlite3.Connection = Depends(get_conn)):
    """A new template, kept bank-wide with who made it and when; never edited in place."""
    try:
        made = cam_templates.create(conn, _cam_config(), body.name, body.description,
                                    [s.model_dump() for s in body.sections], user)
    except cam_templates.TemplateError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return cam_templates.view(made)


@app.put("/api/cases/{case_id}/cam/template", response_model=Cam)
def cam_template_choose(case_id: str, body: CamTemplateChoice, user: dict = Depends(require("review.decide")),
                        conn: sqlite3.Connection = Depends(get_conn)):
    """The template this case's memo follows; edits stay with their sections across a switch."""
    _assessed_case(conn, case_id, user)
    try:
        cam_templates.choose(conn, _cam_config(), case_id, body.template_id, user)
    except cam_templates.TemplateError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return _review_cam(conn, case_id, user)


_DOWNLOAD = {200: {"description": "The file, as an attachment.",
                   "content": {media: {"schema": {"type": "string", "format": "binary"}}
                               for media in exports.MEDIA_TYPES.values()}}}
_OUTPUTS = {"cam": "draft CAM", "pd_note": "PD note"}
_FORMATS = {"docx": "Word", "pdf": "PDF", "xlsx": "Excel"}


def _download(conn: sqlite3.Connection, user: dict, case: CaseDetail, output: str, fmt: str,
              draft: Cam | PdNote) -> Response:
    """The file as an attachment; the decision log records the download. A file that cannot be written
    is a 500 with its reason in words, which reaches the screens as any error does."""
    try:
        if fmt == "xlsx":
            content = exports.cam_workbook(draft, exports.logo())
        else:
            document = exports.cam_document(draft) if output == "cam" else exports.pd_note_document(draft)
            content = exports.render(document, fmt)
    except Exception as e:  # any writer's fault: logged, and answered rather than left to the server
        _log.exception("%s %s file for %s failed", output, fmt, case.id)
        raise HTTPException(status_code=500, detail=f"The {_OUTPUTS[output]} could not be written as a "
                                                    f"{_FORMATS[fmt]} file ({type(e).__name__}).") from e
    db.log_decision(conn, at=now_iso(), actor=user["id"], case_id=case.id, action="output.downloaded",
                    detail=json.dumps({"output": output, "format": fmt}))
    return Response(content=content, media_type=exports.MEDIA_TYPES[fmt], headers={
        "Content-Disposition": f'attachment; filename="{exports.file_name(output, case.id, fmt)}"',
        # The screens call from another origin and name the saved file from this header.
        "Access-Control-Expose-Headers": "Content-Disposition",
        "Cache-Control": "no-store",
    })


@app.get("/api/cases/{case_id}/pd-note/download", response_class=Response, responses=_DOWNLOAD)
def case_pd_note_download(
    case_id: str,
    fmt: Literal["docx", "pdf"] = Query(alias="format"),
    user: dict = Depends(require("output.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-24.3: the PD question note as a Word or PDF file, the same content as the screen, with room
    under each question for the response and the follow-up."""
    case = _case_for(conn, case_id, user)
    try:
        note = pd_note.build(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return _download(conn, user, case, "pd_note", fmt, note)


@app.get("/api/cases/{case_id}/cam/download", response_class=Response, responses=_DOWNLOAD)
def case_cam_download(
    case_id: str,
    fmt: Literal["docx", "pdf", "xlsx"] = Query(alias="format"),
    user: dict = Depends(require("output.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-23.5: the draft CAM as a Word, PDF or Excel file, the same content as the screen, with numbered
    citations and the sources; the recommendation is left blank for credit. The workbook has a sheet a
    section, the figures a person overrode in their cells, noted."""
    case = _case_for(conn, case_id, user)
    try:
        draft = cam.build(conn, data_root(), case)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return _download(conn, user, case, "cam", fmt, draft)


@app.get("/api/cases/{case_id}/findings", response_model=list[Finding])
def case_findings(
    case_id: str, user: dict = Depends(require("finding.read")), conn: sqlite3.Connection = Depends(get_conn)
):
    _case_for(conn, case_id, user)
    return reads.findings(conn, case_id)


@app.get("/api/review", response_model=list[ReviewItem])
def review_queue(
    case_id: str | None = None,
    include_decided: bool = False,
    _: dict = Depends(require("review.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    return reads.review_items(conn, case_id=case_id, open_only=not include_decided)


# --- Wave 1 contract: declared here so screens and engine build against one
# OpenAPI; each returns 501 until its feature lands (stream B). ---


@app.post("/api/cases/proposals", response_model=CaseProposal)
def propose_case(
    body: ProposalRequest, user: dict = Depends(require("case.create")), conn: sqlite3.Connection = Depends(get_conn)
):
    """F-04: what the start screen has so far, as a proposed case: a pasted message read into fields (when
    there is one), the values typed so far (they win), the duplicate check and the product's minimum still
    missing. Stores nothing."""
    if body.channel not in option_ids("channels"):
        raise HTTPException(status_code=422, detail=f"unknown channel {body.channel!r}")
    if body.product is not None and body.product not in option_ids("products"):
        raise HTTPException(status_code=422, detail=f"unknown product {body.product!r}")
    if case_create.has_own_form(body.product):
        # Its own form reads a message (POST /api/lap/proposals) and says what it requires.
        raise HTTPException(status_code=422, detail=f"product {body.product!r} is created from its own form")
    try:
        proposed = case_proposal.propose(conn, data_root(), body.text, product=body.product, typed=body.fields,
                                    groups=body.groups)
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    # F-03: of another RM's matching case, an RM sees only its number and RM.
    visible, elsewhere = cases.split_duplicates(proposed.duplicates, cases.owners_of(conn, proposed.duplicates), user)
    return proposed.model_copy(update={"duplicates": visible, "duplicates_elsewhere": elsewhere})


@app.post("/api/cases/checklist-preview", response_model=ChecklistPreview)
def checklist_preview(body: ChecklistPreviewRequest, _: dict = Depends(require("case.create"))):
    """F-12 at intake: the documents the proposed application will need, from the
    values on the New appraisal screen (its product, customer and case type, and what
    its form declares). Stores nothing; no case is needed."""
    from .checklist import declared_names, row_sections
    from .completeness import items_for

    if body.product is not None and body.product not in option_ids("products"):
        raise HTTPException(status_code=422, detail=f"unknown product {body.product!r}")
    chosen = config_product(body.product)
    if body.constitution not in option_ids("constitutions"):
        raise HTTPException(status_code=422, detail=f"unknown constitution {body.constitution!r}")
    for value, allowed, label in ((body.case_type, (*chosen.case_types, "unknown"), "case type"),
                                  (body.customer_type, chosen.customer_types, "customer type")):
        if value is not None and value not in allowed:
            raise HTTPException(status_code=422, detail=f"unknown {label} {value!r} for {chosen.label}")
    if case_create.has_own_form(body.product):
        # A product created from its own form has no business-banking checklist to preview.
        raise HTTPException(status_code=422, detail=f"product {body.product!r} is created from its own form")
    unknown = set(body.facilities) - option_ids("facilities")
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown facilities {sorted(unknown)}")
    root = data_root()
    try:
        items, provisional = items_for(
            root,
            constitution=body.constitution,
            facilities=body.facilities,
            amount_inr=body.amount_inr,
            collateral_present=body.collateral_present,
            product=chosen.id,
            case_type=body.case_type,
            customer_type=body.customer_type,
            declared=declared_names(body.fields),
            rows=row_sections(body.groups),
        )
        taxonomy = configstore_reader.load_checklist_taxonomy(root)
        types = configstore_reader.load_document_types(root).types
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {
        "provisional": provisional,
        "sections": taxonomy.sections,
        "items": [
            {
                "id": i.id, "name": i.name, "category": i.category, "why": i.why, "blocking": i.blocking,
                "request": i.request, "document_types": [t.name for t in types if i.id in t.satisfies],
            }
            for i in items
        ],
    }


_UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["files"],
                    "properties": {
                        "files": {"type": "array", "items": {"type": "string", "format": "binary"}},
                        "channel": {"type": "string"},
                    },
                }
            }
        },
    }
}


@app.post(
    "/api/cases/{case_id}/files", response_model=UploadResult, status_code=202, openapi_extra=_UPLOAD_BODY
)
async def upload_files(case_id: str, request: Request, user: dict = Depends(require("document.upload"))):
    """F-05: multipart upload, field name "files" (repeatable): single files,
    several files or ZIP archives. Registers every file and queues processing.
    The body is parsed as it streams, so size limits apply before a file is
    held in full."""
    root, receiver, channel = await _receive_upload(case_id, request, user)

    def register() -> UploadResult:
        conn = db.connect(root)
        try:
            result = uploads.register_parts(
                conn, root, case_id=case_id, user_id=user["id"], channel=channel, parts=receiver.parts
            )
            pipeline.refresh_case(conn, root, case_id)
            return result
        finally:
            conn.close()

    return await run_in_threadpool(register)


async def _receive_upload(case_id: str, request: Request, user: dict):
    """The case checked, then the multipart body streamed to the spool: (data root, receiver, channel)."""
    root = data_root()

    def check_case() -> None:
        conn = db.connect(root)
        try:
            _case_for(conn, case_id, user)
        finally:
            conn.close()

    await run_in_threadpool(check_case)
    try:
        receiver = await _receive(request, uploads.spool_dir(root, case_id), uploads.limits())
        channel = _upload_channel(receiver)
    except (uploads.UploadError, MultipartParseError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    if not receiver.parts:
        raise HTTPException(status_code=422, detail="no files in the upload (multipart field 'files')")
    return root, receiver, channel


@app.delete("/api/cases/{case_id}/files/{file_id}", status_code=204)
def remove_file(
    case_id: str,
    file_id: str,
    user: dict = Depends(require("document.upload")),
    conn: sqlite3.Connection = Depends(get_conn),
) -> Response:
    """Take a file off the case, whatever its outcome (audited). Its documents leave the case, and
    its content no longer counts as received, so uploading it again is not taken as a duplicate."""
    _case_for(conn, case_id, user)
    try:
        uploads.remove_file(conn, data_root(), case_id=case_id, file_id=file_id, user_id=user["id"])
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except uploads.RemoveError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    pipeline.refresh_case(conn, data_root(), case_id)
    return Response(status_code=204)


@app.post(
    "/api/cases/{case_id}/files/{file_id}/replace",
    response_model=UploadResult,
    status_code=202,
    openapi_extra=_UPLOAD_BODY,
)
async def replace_file(
    case_id: str, file_id: str, request: Request, user: dict = Depends(require("document.upload"))
):
    """A new upload in a file's place: the file is removed (as DELETE does), then the upload is
    registered and queued like any other. The same content may be sent again; it is read afresh."""
    root, receiver, channel = await _receive_upload(case_id, request, user)

    def register() -> UploadResult:
        conn = db.connect(root)
        try:
            result = uploads.replace_file(
                conn, root, case_id=case_id, file_id=file_id, user_id=user["id"], channel=channel,
                parts=receiver.parts,
            )
            pipeline.refresh_case(conn, root, case_id)
            return result
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except uploads.RemoveError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        finally:
            conn.close()

    return await run_in_threadpool(register)


@app.put("/api/cases/{case_id}/documents/{document_id}/types", response_model=CorrectionQueued)
def set_document_types(
    case_id: str,
    document_id: str,
    body: DocumentTypesRequest,
    user: dict = Depends(require("review.decide")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """Story 7.2: the types a document's pages are read as, one or more, each a document of its own over the same
    pages. A type added is read from those pages again; a type removed is set aside. Recorded with the reason; the
    reading runs as a job."""
    _case_for(conn, case_id, user)
    try:
        return CorrectionQueued(job_id=corrections.set_types(conn, data_root(), case_id, document_id, body.type_ids,
                                                             body.reason, user["id"]))
    except corrections.CorrectionError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


@app.put("/api/cases/{case_id}/documents/{document_id}/period", response_model=CorrectionQueued)
def set_document_period(
    case_id: str,
    document_id: str,
    body: PeriodRequest,
    user: dict = Depends(require("review.decide")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """Story 7.2: the period a document covers, as a person reads it from the document, where none was found or its
    title and its columns disagree. Recorded with the reason and what was there before; the checks run again."""
    _case_for(conn, case_id, user)
    try:
        corrections.set_period(conn, data_root(), case_id, document_id, body.start, body.end, body.reason, user["id"])
    except corrections.CorrectionError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return CorrectionQueued()


@app.get("/api/cases/{case_id}/documents/{document_id}/pages/{page}", response_class=Response)
def document_page(
    case_id: str,
    document_id: str,
    page: int,
    user: dict = Depends(require("case.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-05.6, F-16: the rendered page image (PNG) of a document's source
    file; `page` is the absolute page in the file, as in Evidence."""
    _case_for(conn, case_id, user)
    try:
        data, media_type = pages.page_image(conn, data_root(), case_id, document_id, page)
    except pages.PageError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return Response(content=data, media_type=media_type, headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/cases/{case_id}/files/{file_id}/pages/{page}", response_class=Response)
def file_page(
    case_id: str,
    file_id: str,
    page: int,
    user: dict = Depends(require("case.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-07A: the rendered page image (PNG) of a received file, for its
    integrity view; `page` is the page in the file."""
    _case_for(conn, case_id, user)
    try:
        data, media_type = pages.file_page_image(conn, data_root(), case_id, file_id, page)
    except pages.PageError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return Response(content=data, media_type=media_type, headers={"Cache-Control": "private, max-age=3600"})


@app.post("/api/cases/{case_id}/files/{file_id}/read-again", response_model=FileRecord)
def read_file_again(
    case_id: str,
    file_id: str,
    user: dict = Depends(require("document.upload")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """A file in exception sent through processing again, as received (its
    earlier outcome cleared, audited). Uploading it again would be a duplicate."""
    _case_for(conn, case_id, user)
    try:
        uploads.read_again(conn, data_root(), case_id=case_id, file_id=file_id, user_id=user["id"])
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except uploads.ReadAgainError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    pipeline.refresh_case(conn, data_root(), case_id)
    return next(f for f in reads.files(conn, case_id, data_root()) if f.id == file_id)


@app.post("/api/cases/{case_id}/files/{file_id}/integrity/recheck", status_code=202)
def recheck_file_integrity(
    case_id: str,
    file_id: str,
    user: dict = Depends(require("document.upload")),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict:
    """F-07A: run a file's integrity checks again under the published
    configuration, its documents and values untouched (audited)."""
    _case_for(conn, case_id, user)
    try:
        uploads.recheck_integrity(conn, data_root(), case_id=case_id, file_id=file_id, user_id=user["id"])
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except uploads.ReadAgainError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return {"queued": True}


@app.post("/api/cases/{case_id}/files/{file_id}/integrity/review", response_model=FileRecord)
def review_file_integrity(
    case_id: str,
    file_id: str,
    body: IntegrityReviewRequest,
    user: dict = Depends(require("review.decide")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-07A: a person's conclusion on a file's integrity (genuine, altered, unclear or not
    completed) with the reason; kept in full and audited. Never set by the checks."""
    _case_for(conn, case_id, user)
    try:
        integrity_review.record(conn, case_id=case_id, file_id=file_id, decision=body.decision,
                                reason=body.reason, user_id=user["id"])
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except integrity_review.IntegrityReviewError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    pipeline.refresh_case(conn, data_root(), case_id)
    return next(f for f in reads.files(conn, case_id, data_root()) if f.id == file_id)


@app.get("/api/cases/{case_id}/files/{file_id}/figures", response_model=list[IngestIntegrityFigure])
def file_figures(
    case_id: str,
    file_id: str,
    user: dict = Depends(require("case.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-07A: every figure the page checks read in a file, with its place on
    the page, its font and size, and the column it is set in."""
    _case_for(conn, case_id, user)
    found = reads.file_figures(conn, case_id, file_id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"no file {file_id!r} in case {case_id!r}")
    return found


@app.get("/api/cases/{case_id}/parties", response_model=list[Party])
def case_parties(case_id: str, user: dict = Depends(require("case.read")), conn: sqlite3.Connection = Depends(get_conn)):
    """F-10.2: the case's party set with sources and attributed KYC."""
    _case_for(conn, case_id, user)
    if not conn.execute("SELECT 1 FROM parties WHERE case_id = ? LIMIT 1", (case_id,)).fetchone():
        try:
            parties.refresh(conn, data_root(), case_id)
        except configstore_reader.NoPublishedConfig as e:
            raise HTTPException(status_code=503, detail=str(e)) from e
    return parties.list_parties(conn, case_id)


@app.post("/api/review/{item_id}/decision", response_model=ReviewItem)
def decide_review(
    item_id: str,
    body: ReviewDecisionRequest,
    user: dict = Depends(require("review.decide")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """F-17.5: confirm, correct, waive or assign, with a reason. Recorded as
    an overlay; never changes configuration."""
    row = conn.execute("SELECT case_id FROM review_items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"no review item {item_id!r}")
    _case_for(conn, row["case_id"], user)
    try:
        return review.decide(conn, data_root(), item_id, body, user)
    except review.ReviewError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


_EDIT_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["value", "reason"],
                    "properties": {
                        "value": {"type": "string"},
                        "reason": {"type": "string"},
                        "files": {"type": "array", "items": {"type": "string", "format": "binary"}},
                    },
                }
            }
        },
    }
}


@app.post(
    "/api/cases/{case_id}/fields/{field_id}/edit", response_model=ReviewItem, openapi_extra=_EDIT_BODY
)
async def edit_field(case_id: str, field_id: str, request: Request,
                     user: dict = Depends(require("manual.make"))) -> ReviewItem:
    """A Credit Analyst changes an extracted figure with the reason and, optionally, the paper it rests
    on (multipart: value, reason, files); the change waits for the Credit Manager's check."""
    root = data_root()

    def check_case() -> None:
        conn = db.connect(root)
        try:
            _case_for(conn, case_id, user)
        finally:
            conn.close()

    await run_in_threadpool(check_case)
    lim = uploads.limits()
    try:
        receiver = await _receive(request, uploads.spool_dir(root, case_id), lim,
                                  {"value": lim.max_form_field, "reason": lim.max_form_field})
    except (uploads.UploadError, MultipartParseError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    if receiver.oversize_fields:
        receiver.discard()
        raise HTTPException(status_code=422, detail=f"{', '.join(sorted(receiver.oversize_fields))} larger than "
                                                    f"the {lim.max_form_field // 1024} KB limit")
    if len(receiver.parts) > 1:
        receiver.discard()
        raise HTTPException(status_code=422, detail="attach one file to a change")
    part = receiver.parts[0] if receiver.parts else None

    def record() -> ReviewItem:
        conn = db.connect(root)
        try:
            item_id = figure_edits.edit_figure(
                conn, root, case_id=case_id, field_id=field_id, value=receiver.fields.get("value", ""),
                reason=receiver.fields.get("reason", ""), user=user,
                attachment=(part.original_name, part.path) if part else None,
            )
            pipeline.refresh_case(conn, root, case_id)
            row = conn.execute("SELECT * FROM review_items WHERE id = ?", (item_id,)).fetchone()
            return reads.review_item(row)
        except figure_edits.EditError as e:
            raise HTTPException(status_code=e.status, detail=str(e)) from e
        finally:
            conn.close()
            if part is not None:
                part.path.unlink(missing_ok=True)

    return await run_in_threadpool(record)


@app.get("/api/review/{item_id}/attachment", response_class=Response)
def edit_attachment(item_id: str, user: dict = Depends(require("data.read")),
                    conn: sqlite3.Connection = Depends(get_conn)) -> Response:
    """The paper a changed figure rests on, as attached."""
    row = conn.execute("SELECT case_id, detail FROM review_items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"no review item {item_id!r}")
    _case_for(conn, row["case_id"], user)
    a = json.loads(row["detail"] or "{}").get("attachment")
    if not a:
        raise HTTPException(status_code=404, detail="no file is attached to this change")
    path = figure_edits.attachments_dir(data_root(), row["case_id"]) / a["file"]
    if not path.is_file():
        raise HTTPException(status_code=404, detail="the attached file is missing")
    return Response(content=path.read_bytes(), media_type=a["content_type"], headers={
        "Content-Disposition": f'inline; filename="{a["name"]}"', "Cache-Control": "private, no-store"})


# --- Published configuration (F-00) ---


def _config(loader):
    try:
        return loader(data_root())
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get("/api/config/version")
def config_version(_: dict = Depends(current_user)) -> dict:
    return _config(configstore_reader.published_version)


@app.get("/api/config/versions", response_model=list[ConfigVersion])
def config_versions(_: dict = Depends(require("config.read"))):
    return _config(configstore_reader.publish_history)


@app.get("/api/users", response_model=list[DirectoryUser])
def user_directory(_: dict = Depends(require("config.read"))):
    roles = load_roles_config()
    return [
        {
            "id": u["id"],
            "name": u["name"],
            "role": u["role"],
            "roleLabel": role_label(u["role"]),
            "email": u["email"],
            "branch": u["branch"],
            "permissions": list(roles.get("permissions", {}).get(u["role"], [])),
        }
        for u in roles["users"]
    ]


def _audit_entry(r: sqlite3.Row, reviewer: bool) -> dict:
    """One decision-log row as it is shown. RBL's reference record and the reviewer's decisions on it are for
    the reviewer only (F-25): anyone else sees that the import, confirmation or decision happened, never what it said."""
    actor = find_user_by_id(r["actor"])
    detail: dict = {}
    if reviewer or not r["action"].startswith(("reference.", "comparison.")):
        try:
            value = json.loads(r["detail"])
        except ValueError:
            value = {}
        detail = value if isinstance(value, dict) else {}
    return {
        "seq": r["seq"],
        "at": r["at"],
        "actor": r["actor"],
        "actor_name": actor["name"] if actor else r["actor"],
        "case_id": r["case_id"],
        "action": r["action"],
        "detail": detail,
    }


@app.get("/api/cases/{case_id}/trail", response_model=CaseTrail)
def case_trail(
    case_id: str,
    before: int | None = None,
    limit: int = 60,
    user: dict = Depends(require("case.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """What happened on this appraisal, newest first: files received, processing, decisions, edits and messages
    sent, each with who and when. Anyone who may open the case may read it; it is the decision log scoped to the
    case, with the same rule on what a reference or comparison entry shows. An entry that lists files also carries
    their names (`detail.file_names`)."""
    _case_for(conn, case_id, user)
    limit = max(1, min(limit, 500))
    args: list = [case_id]
    clause = "case_id = ? AND action != 'session.signed_in'"
    if before is not None:
        clause += " AND seq < ?"
        args.append(before)
    rows = conn.execute(
        f"SELECT seq, at, actor, case_id, action, detail FROM decision_log WHERE {clause} ORDER BY seq DESC LIMIT ?",
        (*args, limit + 1),
    ).fetchall()
    page = rows[:limit]
    reviewer = "comparison.adjudicate" in user["permissions"]
    entries = [_audit_entry(r, reviewer) for r in page]
    # The files an entry lists are named as the person uploaded them, so the trail can say which files they were.
    ids = {f for e in entries for f in (e["detail"].get("files") or []) if isinstance(f, str)}
    if ids:
        marks = ",".join("?" * len(ids))
        names = dict(conn.execute(
            f"SELECT id, COALESCE(archive_path, original_name) FROM files WHERE case_id = ? AND id IN ({marks})",
            (case_id, *ids),
        ).fetchall())
        for e in entries:
            files = e["detail"].get("files")
            if isinstance(files, list):
                e["detail"]["file_names"] = [names.get(f, f) for f in files]
    return {"entries": entries, "next_before": page[-1]["seq"] if len(rows) > limit and page else None}


@app.get("/api/audit", response_model=AuditPage)
def audit_trail(
    case_id: str | None = None,
    actor: str | None = None,
    action: str | None = None,
    before: int | None = None,
    limit: int = 100,
    user: dict = Depends(require("audit.read")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """The append-only decision log, newest first, filtered and paged. RBL's reference record
    and the reviewer's decisions on it are for the reviewer only (F-25): anyone else sees that
    the import, confirmation or decision happened, never what it said."""
    limit = max(1, min(limit, 500))
    where, args = [], []
    for column, value in (("case_id", case_id), ("actor", actor), ("action", action)):
        if value:
            where.append(f"{column} = ?")
            args.append(value)
    if before is not None:
        where.append("seq < ?")
        args.append(before)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    rows = conn.execute(
        f"SELECT seq, at, actor, case_id, action, detail FROM decision_log {clause} ORDER BY seq DESC LIMIT ?",
        (*args, limit + 1),
    ).fetchall()
    page = rows[:limit]

    reviewer = "comparison.adjudicate" in user["permissions"]
    return {
        "entries": [_audit_entry(r, reviewer) for r in page],
        "next_before": page[-1]["seq"] if len(rows) > limit and page else None,
        "actors": [r[0] for r in conn.execute("SELECT DISTINCT actor FROM decision_log ORDER BY actor")],
        "actions": [r[0] for r in conn.execute("SELECT DISTINCT action FROM decision_log ORDER BY action")],
    }


@app.get("/api/admin/settings", response_model=EditableSettings)
def admin_settings(_: dict = Depends(require("config.read"))):
    """The tolerances, norm thresholds, cross-check rules and approval matrix an Administrator
    edits (F-00.6), as the version now published has them."""
    return _config(admin_config.editable)


@app.post("/api/admin/settings/preview", response_model=SettingsPreview)
def admin_settings_preview(body: SettingsChanges, _: dict = Depends(require("config.publish"))):
    """What the changes would change and why they could not be published; nothing is published."""
    return _config(lambda root: admin_config.preview(root, body))


@app.post("/api/admin/settings/publish", response_model=SettingsPublished)
def admin_settings_publish(
    body: SettingsPublishRequest,
    user: dict = Depends(require("config.publish")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """Publish the changes as a new configuration version, with the Administrator's note, and
    re-run every case's checks (F-00.6). 422 with the problems when they cannot be published."""
    try:
        return admin_config.publish(conn, data_root(), user, body.note, body.changes)
    except admin_config.SettingsInvalid as e:
        raise HTTPException(status_code=422, detail={"problems": e.problems}) from e
    except configstore_reader.NoPublishedConfig as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.get("/api/admin/verification-fields", response_model=VerificationCatalogue)
def admin_verification_fields(_: dict = Depends(require("config.read"))):
    """The verification fields as published, and every document field, statement line, computed value,
    tolerance and choice a field may be built from (the Settings screen's editor)."""
    return _config(admin_xv.catalogue)


@app.post("/api/admin/verification-fields/check", response_model=FieldCheck)
def admin_verification_field_check(body: FieldDraft, _: dict = Depends(require("config.publish"))):
    """Why a draft verification field could not be published, checked as a publish is; nothing is kept."""
    return {"problems": _config(lambda root: admin_xv.check(root, body))}


@app.post("/api/admin/verification-fields/try", response_model=FieldTrial)
def admin_verification_field_try(
    body: FieldTrialRequest,
    user: dict = Depends(require("config.publish")),
    conn: sqlite3.Connection = Depends(get_conn),
):
    """What a draft verification field makes of one case the user may read: the values each source
    read, what was compared for each period, and the finding it would give. Nothing is recorded."""
    if "data.read" not in user["permissions"]:
        raise HTTPException(status_code=403, detail=f"role {user['role']!r} lacks 'data.read'")
    case = _case_for(conn, body.case_id, user)
    root = data_root()
    return _config(lambda _root: admin_xv.try_on_case(root, case, facts.compute(conn, root, case),
                                                      facts.load_documents(conn, root, case.id), body))


@app.get("/api/config/display-unit", response_model=DisplayUnit)
def config_display_unit(_: dict = Depends(current_user)):
    """The unit financial figures are written in (config/statements.yaml)."""
    unit = _config(configstore_reader.load_statements).display_unit
    spec = UNITS[unit]
    return {"unit": unit, "label": spec.label, "divisor": spec.divisor, "decimals": spec.decimals, "suffix": spec.suffix}


@app.get("/api/config/policy", response_model=PolicySection)
def config_policy(_: dict = Depends(current_user)):
    return _config(configstore_reader.load_policy)


@app.get("/api/config/approval-matrix", response_model=ApprovalMatrixSection)
def config_approval_matrix(_: dict = Depends(require("config.read"))):
    return _config(configstore_reader.load_approval_matrix)


@app.get("/api/config/checklist-taxonomy", response_model=ChecklistTaxonomySection)
def config_checklist_taxonomy(_: dict = Depends(current_user)):
    return _config(configstore_reader.load_checklist_taxonomy)


def _model_usage_on() -> None:
    if not feature_enabled("model_usage"):
        raise HTTPException(status_code=404, detail="model usage is not part of this deployment")


@app.get("/api/admin/model-usage/summary", response_model=ModelUsageSummary)
def model_usage_summary(request: Request, start: date | None = Query(None, alias="from"),
                        end: date | None = Query(None, alias="to"), service: str | None = None, task: str | None = None,
                        _: dict = Depends(require("model_usage.read")), conn: sqlite3.Connection = Depends(get_conn)):
    """Tokens, cost, calls, errors and latency by day, service, task and model, from the three model call logs.
    A source that cannot be read is named in `unavailable`; the rest is still shown."""
    _model_usage_on()
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or None
    return model_usage.read_summary(conn, start=start, end=end, service=service, task=task, token=token)


@app.get("/api/admin/model-usage/calls", response_model=ModelCalls)
def model_usage_calls(request: Request, start: date | None = Query(None, alias="from"),
                      end: date | None = Query(None, alias="to"), service: str | None = None, task: str | None = None,
                      status: str | None = None, kind: str | None = None, case_ref: str | None = None,
                      limit: int = 50, offset: int = 0,
                      _: dict = Depends(require("model_usage.read")), conn: sqlite3.Connection = Depends(get_conn)):
    """The model calls that match, newest first, paged across the three logs."""
    _model_usage_on()
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or None
    return model_usage.read_calls(conn, start=start, end=end, service=service, task=task, status=status, kind=kind,
                                  case_ref=case_ref, limit=limit, offset=offset, token=token)


@app.get("/api/config/document-types", response_model=DocumentTypesSection)
def config_document_types(_: dict = Depends(current_user)):
    return _config(configstore_reader.load_document_types)


@app.get("/api/cases/{case_id}/document-types", response_model=list[CaseDocumentType])
def case_document_types(case_id: str, user: dict = Depends(require("case.read")),
                        conn: sqlite3.Connection = Depends(get_conn)):
    """F-09.8: the document types made for this case, oldest first."""
    _case_for(conn, case_id, user)
    return case_types.list_for_case(conn, case_id)


@app.post("/api/cases/{case_id}/document-types", response_model=CaseDocumentType, status_code=201)
def make_case_document_type(case_id: str, body: NewCaseDocumentType, user: dict = Depends(require("review.decide")),
                            conn: sqlite3.Connection = Depends(get_conn)):
    """F-09.8: make a document type for this case when nothing in the published list fits. It is
    assigned to a document by the review decision `assign`, like a published type. F-09.11: it is also saved for
    every appraisal of the case's product, with no step of a person's (`_save_for_product`), with the name of the
    file of the document it is made on (`document_id`), if any."""
    case = _case_for(conn, case_id, user)
    published = {t.name for t in _config(configstore_reader.load_document_types).types}
    try:
        made_from_file = case_types.file_name_of(conn, case_id, body.document_id)
        made = case_types.create(conn, case_id, body, user, published)
    except case_types.CaseTypeError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    _save_for_product(conn, user, case_id, case.product, made, made_from_file)
    return made


def _save_for_product(conn: sqlite3.Connection, user: dict, case_id: str, product: str, made: CaseDocumentType,
                      made_from_file: str | None) -> None:
    """F-09.11: the type just made, saved as a user-defined type for the product (nothing when one of that name is
    saved already). The appraisal's type is made whatever happens here: a save that fails is logged, never answered."""
    try:
        admin_config.save_user_document_type(conn, data_root(), user, case_id, product, made, made_from_file)
    except admin_config.UserTypeRefused as e:
        conn.rollback()
        _log.warning("document type %s of %s not saved for %s: %s", made.id, case_id, product, e)
    except Exception:  # any other fault (the version store, the types file): logged, the type still returned
        conn.rollback()
        _log.exception("document type %s of %s not saved for %s", made.id, case_id, product)


@app.post("/api/cases/{case_id}/document-types/{type_id}/mappings", response_model=CaseDocumentType, status_code=201)
def map_case_document_type(case_id: str, type_id: str, body: NewCaseTypeMapping,
                           user: dict = Depends(require("review.decide")), conn: sqlite3.Connection = Depends(get_conn)):
    """F-09.9: map a case document type to a checklist item; a mandatory item waits for a checker."""
    _case_for(conn, case_id, user)
    try:
        out = case_types.map_to_item(conn, data_root(), case_id, type_id, body, user)
    except case_types.CaseTypeError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    pipeline.refresh_case(conn, data_root(), case_id)
    return out


@app.get("/api/user-document-types", response_model=list[UserDocumentType])
def user_document_types(product: str | None = None, _: dict = Depends(current_user)):
    """F-09.11: the user-defined document types, of one product when asked (Administration lists them all)."""
    return _config(lambda root: case_types.saved_types(root, product))


@app.get("/api/cases/{case_id}/user-document-types", response_model=list[UserDocumentType])
def case_user_document_types(case_id: str, user: dict = Depends(require("case.read")),
                             conn: sqlite3.Connection = Depends(get_conn)):
    """F-09.11: the user-defined document types offered on this appraisal: those of its product."""
    case = _case_for(conn, case_id, user)
    return _config(lambda root: case_types.saved_types(root, case.product))


@app.post("/api/cases/{case_id}/user-document-types/{type_id}/use", response_model=CaseDocumentType, status_code=201)
def use_user_document_type(case_id: str, type_id: str, user: dict = Depends(require("review.decide")),
                           conn: sqlite3.Connection = Depends(get_conn)):
    """F-09.11: this appraisal's own type made from a user-defined one (or the one of that name it has already), to
    assign by the review decision `assign` like any case document type."""
    case = _case_for(conn, case_id, user)
    saved = next((t for t in _config(lambda root: case_types.saved_types(root, case.product)) if t.id == type_id), None)
    if saved is None:
        raise HTTPException(status_code=404, detail=f"no user-defined document type {type_id!r} for this product")
    published = {t.name for t in _config(configstore_reader.load_document_types).types}
    try:
        return case_types.from_saved(conn, case_id, saved, user, published)
    except case_types.CaseTypeError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


@app.get("/api/admin/case-document-types", response_model=list[CaseDocumentTypeProposal])
def admin_case_document_types(_: dict = Depends(require("config.read")), conn: sqlite3.Connection = Depends(get_conn)):
    """F-09.10: the types people made on appraisals, for the Administrator to consider publishing."""
    return case_types.proposals(conn)
