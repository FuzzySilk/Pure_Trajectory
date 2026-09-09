"""Validated contracts shared by the UI, reasoning layer, and engine."""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, constr, root_validator

Text = constr(strip_whitespace=True, min_length=1, max_length=12000)
Short = constr(strip_whitespace=True, min_length=1, max_length=240)
Key = constr(regex=r"^[a-zA-Z0-9_-]{1,80}$")


class Contract(BaseModel):
    class Config:
        extra = "forbid"
        anystr_strip_whitespace = True
        allow_inf_nan = False


class Criterion(Contract):
    id: Key
    description: Text
    evidence_required: Text
    verifier: Literal["human_acceptance", "metric_threshold"] = "human_acceptance"
    metric: Optional[Short] = None
    comparison: Literal["gte", "lte", "eq"] = "gte"
    threshold: Optional[float] = None

    @root_validator
    def metric_is_defined(cls, values):
        if values.get("verifier") == "metric_threshold":
            if not values.get("metric") or values.get("threshold") is None:
                raise ValueError("A metric criterion requires a metric and numeric threshold.")
        return values


class Question(Contract):
    id: Key
    question: Text
    answer: constr(max_length=12000) = ""


class Milestone(Contract):
    id: Key
    title: Short
    acceptance_check: Text


class Definition(Contract):
    title: Short
    outcome: Text
    current_state: Text
    desired_state: Text
    gaps: List[Short] = Field(default_factory=list, max_items=20)
    unknowns: List[Short] = Field(default_factory=list, max_items=20)
    constraints: List[Short] = Field(default_factory=list, max_items=20)
    questions: List[Question] = Field(default_factory=list, max_items=8)
    criteria: List[Criterion] = Field(..., min_items=1, max_items=12)
    milestones: List[Milestone] = Field(default_factory=list, max_items=20)
    capability_needs: List[Short] = Field(default_factory=list, max_items=20)
    human_capacity_hours: Optional[float] = Field(None, gt=0, le=168)

    @root_validator
    def unique_ids(cls, values):
        for field in ("criteria", "milestones", "questions"):
            ids = [item.id for item in values.get(field, [])]
            if len(ids) != len(set(ids)):
                raise ValueError("%s IDs must be unique." % field)
        return values


class SourceInput(Contract):
    name: Short
    content: constr(strip_whitespace=True, min_length=1, max_length=250000)


class CreateTrajectory(Contract):
    request: Text
    sources: List[SourceInput] = Field(default_factory=list, max_items=20)


class DefinitionEdit(Contract):
    definition: Definition
    expected_version: int = Field(..., ge=1)


class LessonUse(Contract):
    lesson_id: Key
    changed_decision: Text


class ActionSpec(Contract):
    title: Short
    detail: Text
    capability: Literal["human_task", "draft_document", "analyze_sources"]
    acceptance_check: Text
    prediction: Text
    prediction_kind: Literal["effect", "artifact_check"] = "effect"
    observation_days: float = Field(..., gt=0, le=3650)
    estimated_hours: float = Field(..., ge=0, le=168)
    criterion_ids: List[Key] = Field(..., min_items=1, max_items=12)
    depends_on: List[Key] = Field(default_factory=list, max_items=20)
    lessons_applied: List[LessonUse] = Field(default_factory=list, max_items=10)


class Plan(Contract):
    strategy: Text
    actions: List[ActionSpec] = Field(..., min_items=1, max_items=8)


class Critique(Contract):
    verdict: Literal["sound", "needs_revision"]
    concerns: List[Text] = Field(default_factory=list, max_items=10)


class ObservationInput(Contract):
    detail: Text
    action_id: Optional[Key] = None
    source_id: Optional[Key] = None
    metric: Optional[Short] = None
    value: Optional[float] = None
    verdict: Literal["hit", "miss", "partial", "unresolved"] = "unresolved"
    lesson: constr(max_length=12000) = ""

    @root_validator
    def metric_pair(cls, values):
        if (values.get("metric") is None) != (values.get("value") is None):
            raise ValueError("Supply both a metric name and a value.")
        if values.get("verdict") != "unresolved" and not values.get("action_id"):
            raise ValueError("A prediction verdict must identify an action.")
        return values


class Verdict(Contract):
    action_id: Key
    verdict: Literal["hit", "miss", "partial", "unresolved"]
    explanation: Text
    evidence_ids: List[Key] = Field(default_factory=list, max_items=30)


class LessonProposal(Contract):
    text: Text
    evidence_ids: List[Key] = Field(..., min_items=1, max_items=30)
    confidence: Literal["low", "medium", "high"]
    applicability: Text


class StateAssessment(Contract):
    current_state: Text
    gaps: List[Short] = Field(default_factory=list, max_items=20)
    unknowns: List[Short] = Field(default_factory=list, max_items=20)
    evidence_ids: List[Key] = Field(..., min_items=1, max_items=30)


class Evaluation(Contract):
    summary: Text
    verdicts: List[Verdict] = Field(default_factory=list, max_items=30)
    lessons: List[LessonProposal] = Field(default_factory=list, max_items=3)
    state_assessment: Optional[StateAssessment] = None


class ArtifactOutput(Contract):
    title: Short
    markdown: Text
    source_ids: List[Key] = Field(default_factory=list, max_items=30)


class AssessmentInput(Contract):
    criterion_id: Key
    evidence_ids: List[Key] = Field(..., min_items=1, max_items=30)
    satisfied: bool
    rationale: Text


class ReasonInput(Contract):
    reason: Text


class ScheduleInput(Contract):
    minutes: int = Field(..., ge=0, le=10080)


class SettingsInput(Contract):
    api_key: constr(max_length=500) = ""
    model: constr(regex=r"^[a-zA-Z0-9_.:-]{1,120}$")
    daily_call_limit: int = Field(..., ge=1, le=1000)
