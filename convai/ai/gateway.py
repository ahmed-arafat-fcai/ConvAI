"""Central LLM gateway with retries, fallback, circuit breaker and usage ledger.

No provider SDK is imported at module import time. Real provider adapters should
be passed in by composition code; tests use ``FakeLLMProvider``.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from convai.errors import ExternalServiceError, ServiceUnavailableError


class LLMUsage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    provider: str = ""
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    attempts: int = 1
    used_fallback: bool = False


class LLMRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    task: str
    messages: list[dict[str, str]] = Field(default_factory=list)
    prompt_version: str = ""
    temperature: float = 0.2
    max_output_tokens: int = 800
    timeout_seconds: float = 20.0
    response_mime_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class LLMResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text: str
    provider: str = ""
    model: str = ""
    usage: LLMUsage = Field(default_factory=LLMUsage)
    raw: Any = None


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    async def generate(self, request: LLMRequest) -> LLMResponse: ...


@dataclass
class CircuitBreaker:
    failure_threshold: int = 3
    cooldown_seconds: float = 30.0
    _failures: int = 0
    _opened_at: float | None = None

    def allow(self) -> bool:
        if self._opened_at is None:
            return True
        if (time.monotonic() - self._opened_at) >= self.cooldown_seconds:
            self._opened_at = None
            self._failures = 0
            return True
        return False

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self.failure_threshold:
            self._opened_at = time.monotonic()


class FakeLLMProvider:
    """Deterministic provider for tests."""

    def __init__(
        self,
        *,
        name: str = "fake",
        responses: list[str | Exception] | None = None,
        model: str = "fake-model",
    ) -> None:
        self.name = name
        self.model = model
        self._responses = list(responses or ["ok"])
        self.calls: list[LLMRequest] = []

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls.append(request)
        item = self._responses.pop(0) if self._responses else "ok"
        if isinstance(item, Exception):
            raise item
        text = str(item)
        usage = LLMUsage(
            provider=self.name,
            model=self.model,
            input_tokens=max(1, sum(len(m["content"].split()) for m in request.messages)),
            output_tokens=max(1, len(text.split())),
        )
        usage.total_tokens = usage.input_tokens + usage.output_tokens
        return LLMResponse(text=text, provider=self.name, model=self.model, usage=usage)


@dataclass
class LLMGateway:
    primary: LLMProvider
    fallback: LLMProvider | None = None
    max_retries: int = 2
    retry_base_delay_seconds: float = 0.0
    timeout_seconds: float = 20.0
    circuit_breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    fallback_circuit_breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    usage_ledger: list[LLMUsage] = field(default_factory=list)

    async def _call_provider(self, provider: LLMProvider, request: LLMRequest) -> LLMResponse:
        timeout = request.timeout_seconds or self.timeout_seconds
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            started = time.monotonic()
            try:
                response = await asyncio.wait_for(provider.generate(request), timeout=timeout)
                latency_ms = int((time.monotonic() - started) * 1000)
                usage = response.usage.model_copy(
                    update={
                        "provider": response.provider or provider.name,
                        "model": response.model,
                        "latency_ms": latency_ms,
                        "attempts": attempt,
                        "total_tokens": response.usage.input_tokens + response.usage.output_tokens,
                    }
                )
                return response.model_copy(update={"usage": usage})
            except Exception as exc:  # noqa: BLE001 - normalized at gateway boundary
                last_error = exc
                if attempt < self.max_retries and self.retry_base_delay_seconds > 0:
                    await asyncio.sleep(self.retry_base_delay_seconds * attempt)
        assert last_error is not None
        raise last_error

    async def generate(self, request: LLMRequest) -> LLMResponse:
        errors: list[str] = []
        if self.circuit_breaker.allow():
            try:
                response = await self._call_provider(self.primary, request)
                self.circuit_breaker.record_success()
                self.usage_ledger.append(response.usage)
                return response
            except Exception as exc:  # noqa: BLE001
                self.circuit_breaker.record_failure()
                errors.append(f"{self.primary.name}:{type(exc).__name__}")
        else:
            errors.append(f"{self.primary.name}:circuit_open")

        if self.fallback is not None and self.fallback_circuit_breaker.allow():
            try:
                response = await self._call_provider(self.fallback, request)
                self.fallback_circuit_breaker.record_success()
                usage = response.usage.model_copy(update={"used_fallback": True})
                response = response.model_copy(update={"usage": usage})
                self.usage_ledger.append(usage)
                return response
            except Exception as exc:  # noqa: BLE001
                self.fallback_circuit_breaker.record_failure()
                errors.append(f"{self.fallback.name}:{type(exc).__name__}")

        if "circuit_open" in " ".join(errors) and len(errors) == 1:
            raise ServiceUnavailableError(
                "LLM provider circuit is open",
                code="llm_circuit_open",
                details={"errors": errors, "task": request.task},
            )
        raise ExternalServiceError(
            "LLM request failed",
            code="llm_request_failed",
            details={"errors": errors, "task": request.task},
        )

    def usage_summary(self) -> dict[str, Any]:
        return {
            "calls": len(self.usage_ledger),
            "input_tokens": sum(u.input_tokens for u in self.usage_ledger),
            "output_tokens": sum(u.output_tokens for u in self.usage_ledger),
            "total_tokens": sum(u.total_tokens for u in self.usage_ledger),
            "cost_usd": round(sum(u.cost_usd for u in self.usage_ledger), 8),
            "fallback_calls": sum(1 for u in self.usage_ledger if u.used_fallback),
        }
