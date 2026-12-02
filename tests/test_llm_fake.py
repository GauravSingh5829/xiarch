"""Tests for FakeLLMClient."""

import pytest

from auditor.llm.fake import FakeLLMClient


def test_fake_llm_returns_scripted_responses_and_records_calls() -> None:
    client = FakeLLMClient(
        [
            '{"steps": []}',
            lambda prompt, system, schema: f"dynamic:{prompt}",
        ]
    )

    first = client.generate("plan repo", system="be concise", json_schema={"type": "object"})
    second = client.generate("summarize")

    assert first == '{"steps": []}'
    assert second == "dynamic:summarize"
    assert len(client.calls) == 2
    assert client.calls[0].prompt == "plan repo"
    assert client.calls[0].system == "be concise"
    assert client.calls[0].json_schema == {"type": "object"}
    assert client.calls[1].system is None


def test_fake_llm_raises_scripted_exception_and_exhaustion() -> None:
    client = FakeLLMClient([TimeoutError("simulated timeout")])

    with pytest.raises(TimeoutError, match="simulated timeout"):
        client.generate("first")

    with pytest.raises(RuntimeError, match="exhausted"):
        client.generate("second")
