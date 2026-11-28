"""Schemas: what the generator must return (GenOutput) and what the dataset stores (Example)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["A_clear_answer", "B_clarification_required", "C_genuine_ambiguity"]
CATEGORY_CODE = {"A": "A_clear_answer", "B": "B_clarification_required", "C": "C_genuine_ambiguity"}
BEHAVIOR = {
    "A_clear_answer": "answer_with_citation",
    "B_clarification_required": "ask_one_targeted_question",
    "C_genuine_ambiguity": "flag_uncertainty_and_recommend_next_step",
}
AmbiguityType = Literal["silent", "discretionary", "external_reference", "undefined_term", "conflicting",
                        "drafting_defect", "scope_gap"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# ---------------------------------------------------------------- generator output
class CategoryFit(_Strict):
    fits: bool
    reason: str


class GenCitation(_Strict):
    clause_id: str
    quote: str
    role: Literal["primary", "supporting", "limiting"]
    supports: str = Field(description="the claim in the response this quote backs")


class Branch(_Strict):
    if_: str = Field(alias="if")
    then: str
    clause_ids: list[str]


class Clarification(_Strict):
    question: str = Field(description="the single targeted question the assistant asks")
    missing_fact: str
    how_to_find_it: str = Field(description="where the user can check the fact (dashboard, contract, integration, notice)")
    holds_either_way: str | None = Field(default=None, description="what is true whatever the answer")
    why_it_matters: str
    branches: list[Branch] = Field(min_length=2)


class FollowUp(_Strict):
    """v1.1, B only: the second turn. The user answers the clarifying question (picking one branch) and the
    assistant gives the resolved answer, so the dataset teaches the whole exchange, not just the question."""
    user_reply: str = Field(description="the user's natural reply, which settles the missing fact")
    branch: int = Field(ge=0, description="index of the branch the reply selects")
    response: str = Field(description="the assistant's resolved answer, citing the branch's clauses; no further question")


class KnownPoint(_Strict):
    statement: str
    clause_ids: list[str] = Field(min_length=1)


class Ambiguity(_Strict):
    type: AmbiguityType
    known: list[KnownPoint] = Field(min_length=1)
    unknown: list[str] = Field(min_length=1)
    why_unresolvable: str
    near_misses_checked: list[str] = Field(default_factory=list, description="clause ids that come close but don't settle it")
    who_can_resolve: str
    interim_posture: str = Field(description="what to do meanwhile")
    next_steps: list[str] = Field(min_length=1)
    external_references: list[str] = Field(default_factory=list)


class GenOutput(_Strict):
    category_fit: CategoryFit
    scenario: str
    question: str
    citations: list[GenCitation]
    short_answer: str | None = None
    clarification: Clarification | None = None
    ambiguity: Ambiguity | None = None
    response: str
    followup: FollowUp | None = None
    confidence: Literal["high", "medium", "low"]
    escalate_to_human: bool
    risk_level: Literal["low", "medium", "high"]
    topic_tags: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- dataset record
class Citation(_Strict):
    clause_id: str
    label: str
    shown_as: str | None
    quote: str
    role: Literal["primary", "supporting", "limiting"]
    supports: str
    clause_sha256: str  # hash of the clause text at generation time: a Terms edit invalidates the row


class Gold(_Strict):
    response: str
    short_answer: str | None
    clarification: Clarification | None
    ambiguity: Ambiguity | None
    citations: list[Citation]
    followup: FollowUp | None = None  # B examples; absent on A and C (and on B examples from the first pass)
    confidence: Literal["high", "medium", "low"]
    escalate_to_human: bool
    risk_level: Literal["low", "medium", "high"]


class Asker(_Strict):
    persona: str
    style: str


class Source(_Strict):
    document: str
    url: str
    effective: str | None
    captured_at_utc: str | None
    page_text_sha256: str
    parse_sha256: str


class Generator(_Strict):
    model: str
    backend: str
    fulfilled_by: str | None
    sampling_enforced: bool  # True for the API; False when temperature/seed were requested but not applied
    temperature: float
    seed: int
    request_key: str
    prompt_id: str
    prompt_sha256: str


class Provenance(_Strict):
    origin: Literal["planned", "assignment_seed", "scenario_seed"]
    slot_id: str
    anchor_clause_ids: list[str]
    context_clause_ids: list[str]
    scenario: str
    designer_hint: str | None
    category_fit_reason: str
    attempts: int
    generator: Generator
    pipeline_version: str


class Check(_Strict):
    passed: bool
    detail: str = ""


class Example(_Strict):
    id: str
    category: Category
    expected_behavior: str
    question: str
    asker: Asker
    topics: list[str]
    gold: Gold
    messages: list[dict]
    source: Source
    provenance: Provenance
    validation: dict[str, Check]
    notes: str | None = None
