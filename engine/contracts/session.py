"""Sign-in, session and form metadata (FRD F-03, F-04)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .lap import ProductOption


class SessionUser(BaseModel):
    id: str
    name: str
    role: str
    roleLabel: str
    email: str
    branch: str
    initials: str
    navGroups: list[str]
    permissions: list[str]


class LoginRequest(BaseModel):
    email: str
    password: str


class LoginResponse(BaseModel):
    token: str
    user: SessionUser


class Option(BaseModel):
    id: str
    label: str


class DisplayUnit(BaseModel):
    """The unit financial figures are written in, from the published configuration."""

    unit: Literal["rupee", "thousand", "lakh", "crore"]
    label: str
    """"Crore": named under a table's heading and in the Administration screen."""
    divisor: float
    decimals: int
    suffix: str
    """Written after a figure in a sentence: " cr"."""


class Features(BaseModel):
    """Features a deployment switches on or off (config/app.yaml `features:`)."""

    integrity_checks: bool = True
    """File integrity checks (F-07A) on screen."""
    model_usage: bool = True
    """The Administration's Model usage section."""


class Meta(BaseModel):
    """Choice lists the screens need, from config/app.yaml."""

    channels: list[Option]
    constitutions: list[Option]
    facilities: list[Option]
    products: list[ProductOption]
    """Every product; one with `form` set is created from its own form, never from the proposal."""
    product_default: str | None = None
    case_types: list[Option]
    branches: list[Option]
    bank_stages: list[Option]
    bank_stage_default: str | None = None
    """The stage a new case starts at (T2.1)."""
    case_create_minimum: list[str]
    features: Features = Field(default_factory=Features)
    product_case_types: dict[str, list[Option]] = Field(default_factory=dict)
    """The case types of a product created from its own form, by product id (`lap`), so a list of cases
    can label them."""
