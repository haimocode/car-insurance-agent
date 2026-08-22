from __future__ import annotations

from dataclasses import dataclass
from operator import add
from typing import Annotated, Any, TypedDict

from .intents import IntentResult
from .security import AnswerabilityDecision
from .quote_flow import QuoteDecision
from .state import SessionState, UserProfile
from .contracts import (
    ConsultationResult,
    DecisionContext,
    InvocationEnvelope,
    RetrievalRequest,
    RiskRoute,
    SufficiencyResult,
    VerifiedEvidenceBundle,
    GateOutcome,
)


@dataclass(frozen=True)
class ReActStep:
    thought: str
    action: str
    observation: str
    action_schema_version: int = 2
    business_action: str = ""
    reason_code: str = ""


@dataclass(frozen=True)
class ConsultationDraft:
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
    retrieval_profile: Any
    rule_decision: Any
    retrieval_reason_code: str
    retrieval_verification: GateOutcome
    evidence_verification: GateOutcome
    citation_verification: GateOutcome
    citation_refs: list[Any]
    consultation_draft: ConsultationDraft
    general_complete: bool
    steps: Annotated[list[ReActStep], add]
    persisted: bool
    # Schema v2 consultation fields.  These are the authoritative boundary
    # values used by new nodes; quote state remains owned by quote_flow.
    schema_version: str
    invocation: InvocationEnvelope
    decision_context: DecisionContext
    retrieval_request: RetrievalRequest
    verified_evidence_bundle: VerifiedEvidenceBundle
    sufficiency: SufficiencyResult
    consultation_result: ConsultationResult
    risk_route: RiskRoute
    retrieval_attempt: int
    retrieval_fingerprint: str
