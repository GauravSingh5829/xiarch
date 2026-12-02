"""Deterministic fake LLM client for unit and integration tests."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from auditor.llm.base import LLMClient

ScriptedItem = str | Exception | Callable[[str, str | None, Any], str]


@dataclass(frozen=True)
class RecordedLLMCall:
    """Captured invocation arguments for test assertions."""

    prompt: str
    system: str | None
    json_schema: dict[str, Any] | type[BaseModel] | None


class FakeLLMClient(LLMClient):
    """Scripted LLMClient that returns predetermined responses and records calls."""

    def __init__(self, responses: Sequence[ScriptedItem]) -> None:
        self._responses = list(responses)
        self._index = 0
        self.calls: list[RecordedLLMCall] = []

    def generate(
        self,
        prompt: str,
        system: str | None = None,
        json_schema: dict[str, Any] | type[BaseModel] | None = None,
    ) -> str:
        """Return the next scripted response or raise if scripted with an exception."""
        self.calls.append(RecordedLLMCall(prompt=prompt, system=system, json_schema=json_schema))

        if self._index >= len(self._responses):
            raise RuntimeError(
                f"FakeLLMClient exhausted all {len(self._responses)} scripted response(s)."
            )

        item = self._responses[self._index]
        self._index += 1

        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item(prompt, system, json_schema)
        return item
