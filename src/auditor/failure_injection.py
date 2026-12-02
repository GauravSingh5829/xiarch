"""Failure injection utility for testing tool recovery and resilience."""

import subprocess
from enum import StrEnum

import httpx


class FailureMode(StrEnum):
    """Supported failure injection modes driven by `--inject-failure`."""

    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    NOT_FOUND = "not_found"
    BAD_JSON = "bad_json"
    TOOL_CRASH = "tool_crash"


class FailureInjector:
    """Injects failures at real HTTP, subprocess, or I/O boundaries."""

    def __init__(self, mode: str | FailureMode | None = None, *, once: bool = True) -> None:
        self.mode: FailureMode | None = FailureMode(mode) if mode is not None else None
        self.once = once
        self._consumed = False

    def _consume(self) -> FailureMode | None:
        if self.mode is None:
            return None
        if self.once and self._consumed:
            return None
        self._consumed = True
        return self.mode

    def reset(self) -> None:
        """Re-arm the injector so it can fire again."""
        self._consumed = False

    def intercept_http(self, request: httpx.Request) -> httpx.Response | None:
        """Intercept an outgoing httpx request and inject a failure if armed."""
        mode = self._consume()
        if mode is None:
            return None
        if mode is FailureMode.TIMEOUT:
            raise httpx.ReadTimeout("Injected HTTP timeout", request=request)
        if mode is FailureMode.RATE_LIMIT:
            return httpx.Response(
                429,
                headers={
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": "1700000000",
                    "Retry-After": "60",
                },
                json={"message": "Injected API rate limit exceeded"},
                request=request,
            )
        if mode is FailureMode.NOT_FOUND:
            return httpx.Response(
                404,
                json={"message": "Injected Not Found"},
                request=request,
            )
        if mode is FailureMode.BAD_JSON:
            return httpx.Response(
                200,
                content=b"{malformed-json",
                headers={"content-type": "application/json"},
                request=request,
            )
        if mode is FailureMode.TOOL_CRASH:
            raise RuntimeError("Injected tool crash at HTTP boundary")
        return None

    def intercept_subprocess(
        self, cmd: list[str]
    ) -> subprocess.CompletedProcess[str] | None:
        """Intercept a subprocess invocation and inject a failure if armed."""
        mode = self._consume()
        if mode is None:
            return None
        if mode is FailureMode.TIMEOUT:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=0.1)
        if mode is FailureMode.BAD_JSON:
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=1,
                stdout="{malformed-json",
                stderr="",
            )
        if mode is FailureMode.NOT_FOUND:
            raise FileNotFoundError(f"Injected missing executable for {cmd[0]}")
        if mode is FailureMode.TOOL_CRASH:
            raise RuntimeError("Injected tool crash at subprocess boundary")
        return None

    def intercept_io(self, path: str) -> None:
        """Intercept a local file I/O operation and inject a failure if armed."""
        mode = self._consume()
        if mode is None:
            return
        if mode is FailureMode.TIMEOUT:
            raise TimeoutError(f"Injected I/O timeout for '{path}'")
        if mode is FailureMode.NOT_FOUND:
            raise FileNotFoundError(f"Injected missing file '{path}'")
        if mode is FailureMode.TOOL_CRASH:
            raise RuntimeError(f"Injected tool crash during I/O for '{path}'")
