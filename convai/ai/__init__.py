"""AI layer: gateway, prompts, retrieval, memory, and evaluation helpers.

All components are offline-testable. Provider SDKs are imported lazily by
adapters so this package has no import-time network side effects.
"""

from convai.ai.gateway import (
    CircuitBreaker,
    FakeLLMProvider,
    LLMGateway,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    LLMUsage,
)
from convai.ai.memory import ContextWindow
from convai.ai.prompts import PromptRegistry, PromptTemplate
from convai.ai.retrieval import KnowledgeChunk, KnowledgeRetriever, RetrievalResult

__all__ = [
    "CircuitBreaker",
    "ContextWindow",
    "FakeLLMProvider",
    "KnowledgeChunk",
    "KnowledgeRetriever",
    "LLMGateway",
    "LLMProvider",
    "LLMRequest",
    "LLMResponse",
    "LLMUsage",
    "PromptRegistry",
    "PromptTemplate",
    "RetrievalResult",
]
