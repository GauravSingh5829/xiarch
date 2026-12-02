"""Registry for discovering tools and formatting schemas for the planner."""

import json

from auditor.tools.base import Tool


class ToolRegistry:
    """Stores tools by name and exposes their metadata for planning."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool, *, overwrite: bool = False) -> None:
        """Register a tool instance under its `name`."""
        if not overwrite and tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered.")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        """Return a registered tool by name or raise KeyError."""
        if name not in self._tools:
            raise KeyError(f"Tool '{name}' is not registered.")
        return self._tools[name]

    def has(self, name: str) -> bool:
        """Return True if a tool with `name` is registered."""
        return name in self._tools

    def list_tools(self) -> list[Tool]:
        """Return all registered tools in insertion order."""
        return list(self._tools.values())

    def describe_for_planner(self) -> str:
        """Render registered tools and their JSON input schemas for the planner prompt."""
        if not self._tools:
            return "No tools registered."

        sections: list[str] = []
        for tool in self._tools.values():
            schema_json = json.dumps(tool.input_schema.model_json_schema(), indent=2)
            sections.append(
                f"### {tool.name}\n"
                f"Description: {tool.description}\n"
                f"Input schema:\n```json\n{schema_json}\n```"
            )
        return "\n\n".join(sections)
