"""Abstract base class for LLM clients."""

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel


class LLMClient(ABC):
    """Contract for language model providers used by the planner and synthesizer."""

    @abstractmethod
    def generate(
        self,
        prompt: str,
        system: str | None = None,
        json_schema: dict[str, Any] | type[BaseModel] | None = None,
    ) -> str:
        """Generate a text (or JSON) response for the given prompt.

        Args:
            prompt: User/task prompt content.
            system: Optional system instruction.
            json_schema: Optional JSON schema dict or Pydantic model class to constrain output.

        Returns:
            Raw string response from the model.
        """
