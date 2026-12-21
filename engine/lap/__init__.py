"""Loan against property (docs/lap-functional-requirements.md): a case created from its own form
(config/lap_intake.yaml), kept apart from the business-banking proposal. Runtime code: it must never
import the configuration writer (CLAUDE.md rule 4; .importlinter contract 1)."""

PRODUCT = "lap"
"""The product id of a case created from this form (config/app.yaml `products`)."""
