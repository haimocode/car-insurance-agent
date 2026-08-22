from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from services.agent.agent_core.contracts import InvocationEnvelope
from services.agent.agent_core.execution_trace import ExecutionTraceRecorder, sanitize_execution_trace
from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from services.agent.agent_core.state import StateConflict, StateSchemaMismatch, StateStore
from services.rag.hybrid import BM25Index, HybridRetriever, RetrievalUnavailable, StubHybridRetriever, RemoteHttpReranker, _bulkhead_submit, _rrf
from services.rag.ingest import KnowledgeChunk, normalize_metadata
from services.agent.agent_core.consultation import DecisionContextAssembler, QueryRewriter, build_retrieval_request
from tests.helpers.quote_test_utils import DisabledLLM, MemoryStateStore, MemoryUserStore, TestClaimEntailment


class V2ArchitectureTests(unittest.TestCase):
  def test_ingest_status_is_materialized_and_missing_is_unapproved(self) -> None:
    source = Path("knowledge-base/faq/common/example.md")
    self.assertEqual(normalize_metadata({}, source)["status"], "unapproved")
    self.assertEqual(normalize_metadata({"status": "draft"}, source)["status"], "draft")
    self.assertEqual(normalize_metadata({"status": "effective"}, source)["status"], "effective")
    chunk = KnowledgeChunk("c1", "text", 1, "faq/common/example.md", 0, {"status": "draft"})
    self.assertEqual(chunk.milvus_row([0.1])["status"], "draft")

  def test_agent_v2_manifest_uses_schema_identity_three(self) -> None:
    manifest = json.loads(Path("knowledge-base/manifests/corpus-agent-v2.json").read_text(encoding="utf-8"))
    self.assertEqual(manifest["schema_version"], 3)
    self.assertEqual(manifest["collection_name"], "insurance_knowledge_chunks_agent_v2_7b901e4dbfec")

  def test_gateway_envelope_requires_fresh_single_use_nonce(self) -> None:
    claims = {
        "request_id": "request-1", "trace_id": "trace-1", "session_id": "session-1",
        "subject_id": "subject-1", "tenant_id": "tenant-1", "authn_level": "authenticated",
        "scopes": ("quote:write",), "issued_at": 1000, "expires_at": 1100, "nonce": "nonce-1",
    }
    secret = "unit-test-secret"
    payload = repr(sorted((str(k), str(v)) for k, v in claims.items())).encode("utf-8")
    signature = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    used: set[str] = set()

    def replay_guard(nonce: str) -> bool:
      if nonce in used:
        return False
      used.add(nonce)
      return True

    envelope = InvocationEnvelope.from_gateway(
        claims, signature, secret, replay_guard=replay_guard, now_epoch=1050,
    )
    self.assertEqual(envelope.trust_source, "gateway")
    with self.assertRaisesRegex(ValueError, "gateway_replay_detected"):
      InvocationEnvelope.from_gateway(
          claims, signature, secret, replay_guard=replay_guard, now_epoch=1050,
      )

  def test_gateway_envelope_rejects_expired_or_long_lived_claims(self) -> None:
    secret = "unit-test-secret"
    for issued_at, expires_at in ((1000, 1049), (1000, 1401)):
      claims = {
          "request_id": "request-1", "trace_id": "trace-1", "session_id": "session-1",
          "subject_id": "subject-1", "tenant_id": "tenant-1", "authn_level": "authenticated",
          "scopes": (), "issued_at": issued_at, "expires_at": expires_at, "nonce": "nonce-1",
      }
      payload = repr(sorted((str(k), str(v)) for k, v in claims.items())).encode("utf-8")
      signature = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
      with self.assertRaisesRegex(ValueError, "gateway_time_claim_invalid"):
        InvocationEnvelope.from_gateway(
            claims, signature, secret, replay_guard=lambda _: True, now_epoch=1050,
        )

  def test_invocation_requires_tenant_and_builds_trusted_request(self) -> None:
    with self.assertRaisesRegex(ValueError, "tenant_id_invalid"):
        InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="")
    envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="tenant-a")
    context = DecisionContextAssembler()(envelope)
    rewrite = QueryRewriter().rewrite("三者险怎么选", context=context)
    request = build_retrieval_request(envelope, rewrite, context=context, corpus_version="c1", manifest_version="m1")
    self.assertEqual(request.hard_filters["tenant_id"], "tenant-a")
    self.assertEqual(request.hard_filters["status"], "effective")
    self.assertTrue(request.original_query_ref)
    retry_request = __import__("dataclasses").replace(request, attempt=2, fingerprint="")
    self.assertEqual(retry_request.deadline_at_monotonic, request.deadline_at_monotonic)


  def test_bm25_and_rrf_are_filter_scoped(self) -> None:
    rows = [
        {"chunk_id": "a", "text": "三者险 保额 选择", "metadata": {"tenant_id": "t", "subject_id": "u", "vehicle_ref": "common", "scope": "private", "business_type": "quote", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective"}},
        {"chunk_id": "b", "text": "车损险 保障范围", "metadata": {"tenant_id": "other", "subject_id": "u", "vehicle_ref": "common", "scope": "private", "business_type": "quote", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective"}},
    ]
    index = BM25Index(rows, manifest_version="m1")
    envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t")
    context = DecisionContextAssembler()(envelope)
    request = build_retrieval_request(envelope, QueryRewriter().rewrite("三者险 保额", context=context), context=context, corpus_version="c1", manifest_version="m1")
    sparse = index.search(request, 10)
    self.assertEqual([row["chunk_id"] for row in sparse], ["a"])
    merged = _rrf(sparse, sparse, limit=5)
    self.assertEqual(merged[0]["chunk_id"], "a")
    self.assertEqual(merged[0]["retrieval_channels"], ["bm25", "dense"])

  def test_deadline_abandons_slow_backend_without_waiting_for_thread_completion(self) -> None:
    row = {"chunk_id": "a", "text": "三者险 保额 选择", "metadata": {"tenant_id": "t", "subject_id": "u", "vehicle_ref": "common", "scope": "private", "business_type": "quote", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective", "chunk_index": 0}, "source_path": "faq/a.md"}

    class SlowBackend:
      def search(self, request, limit):
        time.sleep(0.2)
        return [dict(row)]

    envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t")
    context = DecisionContextAssembler()(envelope)
    request = build_retrieval_request(
        envelope, QueryRewriter().rewrite("三者险 保额", context=context),
        context=context, corpus_version="c1", manifest_version="m1", deadline_ms=1,
    )
    retriever = HybridRetriever(dense=SlowBackend(), sparse=BM25Index([row], manifest_version="m1", corpus_version="c1"), reranker=None)
    started = time.perf_counter()
    with self.assertRaisesRegex(RetrievalUnavailable, "retrieval_deadline_exceeded"):
      retriever.retrieve(request)
    self.assertLess((time.perf_counter() - started) * 1000, 150)

  def test_bulkhead_rejects_when_worker_and_queue_capacity_are_full(self) -> None:
    started = threading.Event()
    release = threading.Event()

    def blocking_work():
      started.set()
      release.wait(1)

    with patch.dict(os.environ, {
        "RAG_RETRIEVAL_BULKHEAD_WORKERS": "1",
        "RAG_RETRIEVAL_BULKHEAD_QUEUE_SIZE": "0",
    }, clear=False):
      first = _bulkhead_submit(blocking_work)
      self.assertTrue(started.wait(0.2))
      try:
        with self.assertRaisesRegex(RetrievalUnavailable, "bulkhead_rejected"):
          _bulkhead_submit(lambda: None)
      finally:
        release.set()
      first.result(timeout=1)

  def test_remote_reranker_requires_https_allowlisted_host_and_api_key(self) -> None:
    with self.assertRaisesRegex(ValueError, "endpoint_invalid"):
      RemoteHttpReranker(endpoint="http://rerank.internal/score", api_key="secret", model="m")
    with self.assertRaisesRegex(ValueError, "host_not_allowed"):
      RemoteHttpReranker(endpoint="https://rerank.internal/score", api_key="secret", model="m")
    with self.assertRaisesRegex(ValueError, "host_not_allowed"):
      RemoteHttpReranker(endpoint="https://rerank.internal/score", api_key="secret", model="m", allowed_hosts={"other.internal"})

  def test_production_forbids_missing_or_local_reranker_and_bad_scores(self) -> None:
    row = {"chunk_id": "a", "text": "三者险 保额 选择", "metadata": {"tenant_id": "t", "subject_id": "u", "vehicle_ref": "common", "scope": "private", "business_type": "quote", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective", "chunk_index": 0}, "source_path": "faq/a.md"}

    class Backend:
      def search(self, request, limit):
        return [dict(row)]

    class BadReranker:
      def __init__(self, scores):
        self.scores = scores
      def predict(self, pairs, show_progress_bar=False):
        return self.scores

    envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t")
    context = DecisionContextAssembler()(envelope)
    request = build_retrieval_request(
        envelope, QueryRewriter().rewrite("三者险 保额", context=context),
        context=context, corpus_version="c1", manifest_version="m1", deadline_ms=1000,
    )
    with patch.dict(os.environ, {"AGENT_RUNTIME_MODE": "production", "RERANKER_MODE": "local"}, clear=False):
      with self.assertRaisesRegex(ValueError, "local_reranker_forbidden_in_production"):
        HybridRetriever(dense=Backend(), sparse=BM25Index([row], manifest_version="m1", corpus_version="c1"))
      retriever = HybridRetriever(dense=Backend(), sparse=BM25Index([row], manifest_version="m1", corpus_version="c1"), reranker=None)
      with self.assertRaisesRegex(RetrievalUnavailable, "reranker_required_in_production"):
        retriever.retrieve(request)
    for scores in ([], [float("nan")]):
      with self.subTest(scores=scores):
        retriever = HybridRetriever(dense=Backend(), sparse=BM25Index([row], manifest_version="m1", corpus_version="c1"), reranker=BadReranker(scores))
        with self.assertRaisesRegex(RetrievalUnavailable, "reranker_schema_invalid"):
          retriever.retrieve(request)


  def test_trace_has_hashes_only_for_evidence(self) -> None:
    recorder = ExecutionTraceRecorder()
    recorder.record("run_start", status="started")
    recorder.record("subspan", node="retrieve_knowledge", component="hybrid", status="success", fingerprint="secret query")
    payload = sanitize_execution_trace(recorder.events)
    self.assertTrue(payload)
    self.assertNotIn("secret query", json.dumps(payload, ensure_ascii=False))

  def test_trace_preserves_safe_colon_delimited_deadline_reason(self) -> None:
    recorder = ExecutionTraceRecorder()
    recorder.record("run_start", status="started")
    recorder.record(
        "node_error", node="retrieve_knowledge", status="error",
        reason_code="retrieval_deadline_exceeded:q0:backend",
    )
    payload = sanitize_execution_trace(recorder.events)
    self.assertEqual(payload[-1]["reason_code"], "retrieval_deadline_exceeded:q0:backend")


  def test_old_state_is_rejected_without_projection(self) -> None:
    with tempfile.TemporaryDirectory() as directory:
      path = Path(directory) / "sessions.json"
      path.write_text(json.dumps({"u:s": {"session_id": "s", "user_id": "u", "state_schema_version": 3}}), encoding="utf-8")
      previous = os.environ.get("STATE_STORE_PATH")
      os.environ["STATE_STORE_PATH"] = str(path)
      try:
        store = StateStore()
        with self.assertRaises(StateSchemaMismatch):
          store.load("s", "u")
      finally:
        if previous is None:
          os.environ.pop("STATE_STORE_PATH", None)
        else:
          os.environ["STATE_STORE_PATH"] = previous

  def test_state_save_uses_cas_by_default(self) -> None:
    with tempfile.TemporaryDirectory() as directory:
      previous = os.environ.get("STATE_STORE_PATH")
      os.environ["STATE_STORE_PATH"] = str(Path(directory) / "sessions.json")
      try:
        store = StateStore()
        first = store.load("s", "u")
        store.save(first)
        stale = store.load("s", "u")
        current = store.load("s", "u")
        current.slots["energy_type"] = "fuel"
        store.save(current)
        with self.assertRaises(StateConflict):
          store.save(stale)
      finally:
        if previous is None:
          os.environ.pop("STATE_STORE_PATH", None)
        else:
          os.environ["STATE_STORE_PATH"] = previous


  def test_agent_without_trusted_tenant_fails_before_graph(self) -> None:
    previous = os.environ.pop("AGENT_TENANT_ID", None)
    try:
      agent = AutoInsuranceReActAgent(retriever=StubHybridRetriever())
      result = agent.run_detailed("s", "查车险", "u")
      self.assertEqual(result.status, "error")
      self.assertEqual(result.reason_code, "identity_required")
    finally:
      if previous is not None:
        os.environ["AGENT_TENANT_ID"] = previous

  def test_final_contract_distinguishes_no_evidence_from_backend_failure(self) -> None:
    def run(retriever):
      agent = AutoInsuranceReActAgent(
        store=MemoryStateStore(), user_store=MemoryUserStore(), retriever=retriever,
        advice_llm=DisabledLLM(), claim_entailment=TestClaimEntailment(),
      )
      with patch.dict(os.environ, {"INTENT_CLASSIFIER_MODE": "keyword_only"}):
        return agent.run_detailed("status-contract", "三者险应该怎么选？", "000001")

    no_evidence = run(StubHybridRetriever())
    unavailable = run(StubHybridRetriever(error=RuntimeError("offline")))
    self.assertIsNotNone(no_evidence.consultation_result)
    self.assertIsNotNone(unavailable.consultation_result)
    self.assertEqual(no_evidence.consultation_result.status.value, "no_evidence")
    self.assertEqual(no_evidence.reason_code, "no_evidence")
    self.assertEqual(unavailable.consultation_result.status.value, "retrieval_unavailable")
    self.assertEqual(unavailable.reason_code, "retrieval_unavailable")
    self.assertIn("没有足够", no_evidence.consultation_result.answer)
    self.assertIn("暂时不可用", unavailable.consultation_result.answer)
    self.assertNotEqual(no_evidence.consultation_result.answer, unavailable.consultation_result.answer)


if __name__ == "__main__":
    unittest.main()
