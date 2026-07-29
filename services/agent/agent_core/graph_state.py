from __future__ import annotations

from dataclasses import dataclass
from operator import add
from typing import Annotated, Any, TypedDict

from .intents import IntentResult
from .security import AnswerabilityDecision
from .quote_flow import QuoteDecision
from .state import SessionState, UserProfile
from .verification import EvidenceRef, VerificationResult
from services.rag.query_plan import RagQueryPlan


@dataclass(frozen=True)
class ReActStep:
    thought: str
    action: str
    observation: str
    action_schema_version: int = 2
    business_action: str = ""
    reason_code: str = ""


@dataclass(frozen=True)
class AdviceDraft:
    answer: str
    citation_ids: list[str]
    mode: str
    response_kind: str = "plan_advice"


class AgentGraphState(TypedDict, total=False):
    """Per-invocation graph state; durable business state remains in StateStore."""

    session_id: str
    user_input: str
    user_id: str
    safety: Any
    answerability: AnswerabilityDecision
    response_mode: str
    decision_action: str
    business_action: str
    reason_code: str
    session: SessionState
    user: UserProfile
    remembered_before: list[str]
    slot_result: Any
    area_code_before_present: bool
    area_code_before: str
    intent: IntentResult
    quote_decision: QuoteDecision | None
    quote_transition_count: int
    quote_effect_count: int
    retrieved_rules: list[dict[str, Any]]
    rag_query_plan: RagQueryPlan
    rule_decision: Any
    retrieval_error: str
    retrieval_verification: VerificationResult
    evidence_verification: VerificationResult
    citation_verification: VerificationResult
    evidence_refs: list[EvidenceRef]
    accepted_rules: list[dict[str, Any]]
    advice_draft: AdviceDraft
    general_complete: bool
    steps: Annotated[list[ReActStep], add]
    persisted: bool
