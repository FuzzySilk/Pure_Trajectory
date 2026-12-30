"""Validated contracts shared by the UI, reasoning layer, and engine."""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, StrictBool, conint, constr, root_validator

from .capabilities import REGISTRY, Tool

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
    capability: Tool
    acceptance_check: Text
    prediction: Text
    prediction_kind: Literal["effect", "artifact_check"] = "effect"
    observation_days: float = Field(..., gt=0, le=3650)
    estimated_hours: float = Field(..., ge=0, le=168)
    criterion_ids: List[Key] = Field(..., min_items=1, max_items=12)
    depends_on: List[Key] = Field(default_factory=list, max_items=20)
    lessons_applied: List[LessonUse] = Field(default_factory=list, max_items=10)

    input_id: Optional[Key] = None
    output_of: Optional[Key] = None
    input_step: Optional[conint(strict=True, ge=1, le=7)] = None
    query: Optional[Short] = None
    max_words: Optional[conint(strict=True, gt=0, le=250000)] = None
    required_phrases: List[Short] = Field(default_factory=list, max_items=20)

    @root_validator(skip_on_failure=True)
    def tool_arguments(cls, values):
        tool = REGISTRY[values["capability"]]
        refs = sum(values.get(name) is not None for name in ("input_id", "output_of", "input_step"))
        if refs != int("input_id" in tool.fields):
            if "input_id" in tool.fields:
                raise ValueError(f"{tool.name} needs exactly one input reference.")
            raise ValueError(f"{tool.name} takes no input_id, input_step or output_of.")
        if values["capability"] == Tool.WEB and len((values.get("query") or "").split()) > 75:
            raise ValueError("Search queries must be at most 75 words.")
        for arg in ("input_id", "query", "max_words", "required_phrases"):
            if values.get(arg) and arg not in tool.fields:
                raise ValueError(f"{arg} is not supported by {tool.name}.")
        if "query" in tool.fields and not values.get("query"):
            raise ValueError(f"{tool.name} requires a query.")
        if values["capability"] == Tool.CHECK:
            if not (values["max_words"] or values["required_phrases"]):
                raise ValueError("Specify a word limit or at least one required phrase.")
            # A reproducible check can evaluate only its exact predicate.
            rules = []
            if values["max_words"]:
                rules.append(f"at most {values['max_words']} whitespace-separated words")
            if values["required_phrases"]:
                rules.append("all of these phrases occur (case insensitive): " + ", ".join(values["required_phrases"]))
            values["prediction"] = "The selected text will pass: " + " and ".join(rules) + "."
            values["prediction_kind"] = "artifact_check"
        return values


class ExecutionPolicy(Contract):
    tools: List[Tool] = Field(default_factory=list, max_items=10)
    max_actions: conint(strict=True, ge=1, le=5) = 2
    scheduled: StrictBool = False
    review_with_ai: StrictBool = False
    search_queries: List[Short] = Field(default_factory=list, max_items=10)
    max_words: Optional[conint(strict=True, gt=0, le=250000)] = None
    required_phrases: List[Short] = Field(default_factory=list, max_items=20)

    @root_validator(skip_on_failure=True)
    def program_tools_only(cls, values):
        tools = values["tools"]
        if Tool.HUMAN in tools or len(tools) != len(set(tools)):
            raise ValueError("Choose distinct program tools only.")
        if Tool.WEB in tools and not values["search_queries"]:
            raise ValueError("List the exact public queries approved for automatic search.")
        if any(len(q.split()) > 75 for q in values["search_queries"]):
            raise ValueError("A search query cannot exceed 75 words.")
        if values["scheduled"] and not tools:
            raise ValueError("Choose at least one tool for scheduled execution.")
        return values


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


class ConflictInput(Contract):
    source_a: Key
    source_b: Key
    issue: Text


class SourceReview(Contract):
    conflicts: List[ConflictInput] = Field(default_factory=list, max_items=3)
    summary: Text


class EvidenceReview(SourceReview):
    lessons: List[LessonProposal] = Field(default_factory=list, max_items=3)
    state_assessment: Optional[StateAssessment] = None


class Evaluation(EvidenceReview):
    verdicts: List[Verdict] = Field(default_factory=list, max_items=30)


class ArtifactOutput(Contract):
    title: Short
    markdown: Text
    review_notes: Optional[Text] = None
    source_ids: List[Key] = Field(default_factory=list, max_items=30)


class AssessmentInput(Contract):
    criterion_id: Key
    evidence_ids: List[Key] = Field(..., min_items=1, max_items=30)
    satisfied: bool
    rationale: Text


class ReasonInput(Contract):
    reason: Text


class ScheduleInput(Contract):
    review_with_ai: Optional[StrictBool] = None
    minutes: int = Field(..., ge=0, le=10080)


class PDFInput(Contract):
    name: Short
    encoded: constr(min_length=4, max_length=5600000)


class ResearchNote(Contract):
    url: constr(strip_whitespace=True, min_length=1, max_length=2048)
    note: Text


class RestoreInput(Contract):
    preview: Key
    confirmation: Literal["RESTORE"]


class UsageReport(Contract):
    day: constr(regex=r"^\d{4}-\d{2}-\d{2}$")
    model: conint(strict=True, ge=0, le=100000000)
    search: conint(strict=True, ge=0, le=100000000)


class SettingsInput(Contract):
    api_key: constr(max_length=500) = ""
    model: constr(regex=r"^[a-zA-Z0-9_.:-]{1,120}$")
    daily_call_limit: int = Field(..., ge=1, le=1000)
