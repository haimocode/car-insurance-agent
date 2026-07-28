"""OpenTelemetry setup and low-cardinality business-node instrumentation."""

from __future__ import annotations

import os
import logging
from contextlib import contextmanager
from time import perf_counter
from typing import Any, Iterator

try:
    from opentelemetry import metrics, trace
    from opentelemetry.trace import Status, StatusCode
except ImportError:  # Observability must never block the quote path.
    metrics = trace = None
    Status = StatusCode = None


_initialized = False
logger = logging.getLogger(__name__)


def setup_observability(service_name: str = "car-insurance-agent") -> None:
    global _initialized
    if _initialized or trace is None:
        return
    try:
        from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create({"service.name": service_name})
        endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317")
        tracer_provider = TracerProvider(resource=resource)
        tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True)))
        trace.set_tracer_provider(tracer_provider)
        metric_reader = PeriodicExportingMetricReader(
            OTLPMetricExporter(endpoint=endpoint, insecure=True),
            export_interval_millis=int(os.getenv("OTEL_METRIC_EXPORT_INTERVAL_MS", "5000")),
        )
        latency_view = View(
            instrument_name="car_insurance.agent.node.duration",
            aggregation=ExplicitBucketHistogramAggregation(
                boundaries=[0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0, 5.0]
            ),
        )
        metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[metric_reader], views=[latency_view]))
        _initialized = True
    except Exception as exc:
        _initialized = False
        logger.warning(
            "OpenTelemetry initialization failed; observability is disabled (error_type=%s)",
            type(exc).__name__,
        )


def _instruments() -> tuple[Any, Any]:
    if metrics is None:
        return None, None
    meter = metrics.get_meter("car_insurance.agent", "0.1.0")
    return (
        meter.create_histogram("car_insurance.agent.node.duration", unit="s"),
        meter.create_counter("car_insurance.agent.node.calls"),
    )


@contextmanager
def observe_node(node: str, attributes: dict[str, str] | None = None) -> Iterator[Any]:
    """Record one of the bounded business stages without PII/high-cardinality labels."""
    safe_attributes = {
        key: value for key, value in (attributes or {}).items()
        if key in {"business_type", "outcome", "route"}
    }
    attrs = {"node": node, **safe_attributes}
    tracer = trace.get_tracer("car_insurance.agent", "0.1.0") if trace else None
    duration, calls = _instruments()
    start = perf_counter()
    span_cm = tracer.start_as_current_span(node, attributes=attrs) if tracer else None
    span = span_cm.__enter__() if span_cm else None
    outcome = "success"
    try:
        yield span
    except Exception as exc:
        outcome = "error"
        if span:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
        raise
    finally:
        metric_attrs = {**attrs, "outcome": outcome}
        if duration:
            duration.record(perf_counter() - start, metric_attrs)
        if calls:
            calls.add(1, metric_attrs)
        if span_cm:
            span_cm.__exit__(None, None, None)


@contextmanager
def observe_run(trace_id: str) -> Iterator[Any]:
    """Create exactly one internal root span; the trace id is never a metric label."""
    tracer = trace.get_tracer("car_insurance.agent", "0.1.0") if trace else None
    span_cm = tracer.start_as_current_span("agent_run", attributes={"agent.trace_id": trace_id}) if tracer else None
    span = span_cm.__enter__() if span_cm else None
    try:
        yield span
    except Exception as exc:
        if span:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
        raise
    finally:
        if span_cm:
            span_cm.__exit__(None, None, None)


def add_event(name: str, attributes: dict[str, str] | None = None) -> None:
    if trace:
        trace.get_current_span().add_event(name, attributes=attributes or {})
