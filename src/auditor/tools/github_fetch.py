"""GitHub REST API tool for parsing repo URLs, inspecting trees, and downloading files."""

import base64
import json
import re
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlparse

import httpx
from pydantic import BaseModel, Field

from auditor.failure_injection import FailureInjector
from auditor.models import ToolErrorType, ToolResult
from auditor.run_context import RunContext
from auditor.tools.base import Tool

_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_REF_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
_WIN_FORBIDDEN_RE = re.compile(r'[<>:"|?*]')


def _safe_local_rel_path(rel_path: Path) -> Path:
    """Replace OS-forbidden filename characters in path parts for local workspace writes."""
    return Path(*(_WIN_FORBIDDEN_RE.sub("_", part) for part in rel_path.parts))


def validate_git_ref(ref: str) -> str:
    """Validate a git ref against safe characters, rejecting leading '/' or '..' segments."""
    if not ref or ref.startswith("/") or not _REF_RE.match(ref):
        raise ValueError(f"Invalid git ref: {ref!r}.")
    if ".." in ref:
        raise ValueError(f"Invalid git ref (contains '..'): {ref!r}.")
    return ref


def parse_github_repo_url(url: str) -> tuple[str, str]:
    """Strictly parse `https://github.com/owner/repo[.git][/]` into `(owner, repo)`."""
    raw = url.strip()
    if not raw or any(ch.isspace() for ch in raw):
        raise ValueError("Repository URL must be a non-empty URL without whitespace.")

    parsed = urlparse(raw)
    if parsed.scheme not in ("https", "http"):
        raise ValueError("Repository URL must use http or https scheme.")
    if parsed.netloc.lower() != "github.com":
        raise ValueError("Repository URL host must be github.com.")
    if parsed.params or parsed.query or parsed.fragment:
        raise ValueError("Repository URL must not contain query parameters or fragments.")

    path = parsed.path.rstrip("/")
    parts = [part for part in path.split("/") if part]
    if len(parts) != 2:
        raise ValueError("Repository URL must have the form https://github.com/<owner>/<repo>.")

    owner, repo = parts
    if repo.endswith(".git"):
        repo = repo[:-4]

    for label, segment in (("owner", owner), ("repo", repo)):
        if not segment or segment in (".", "..") or not _SEGMENT_RE.match(segment):
            raise ValueError(f"Invalid GitHub {label} segment: {segment!r}.")

    return owner, repo


def _is_binary_bytes(raw_bytes: bytes) -> bool:
    """Return True if bytes contain NUL bytes or fail strict UTF-8 decoding."""
    if b"\x00" in raw_bytes:
        return True
    try:
        raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


class _FailureInjectingTransport(httpx.BaseTransport):
    """Wraps an httpx transport so FailureInjector fires at the real HTTP boundary."""

    def __init__(self, inner: httpx.BaseTransport, injector: FailureInjector) -> None:
        self._inner = inner
        self._injector = injector

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        injected = self._injector.intercept_http(request)
        if injected is not None:
            return injected
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


class GitHubFetchInput(BaseModel):
    """Validated input schema for the `github_fetch` tool."""

    action: Literal["parse_url", "repo_info", "list_tree", "download_file", "download_files"]
    url: str | None = Field(default=None, description="GitHub repository URL.")
    owner: str | None = Field(default=None, description="GitHub repository owner.")
    repo: str | None = Field(default=None, description="GitHub repository name.")
    ref: str | None = Field(default=None, description="Branch, tag, or commit SHA.")
    path: str | None = Field(
        default=None,
        description="File path (for download_file) or optional path prefix (for list_tree).",
    )
    paths: list[str] | None = Field(
        default=None,
        description="List of file paths for download_files (max 30).",
    )
    extensions: list[str] | None = Field(
        default=None,
        description="Optional file extensions filter for list_tree (e.g. ['.py']).",
    )
    max_entries: int = Field(default=200, ge=1, le=1000)


class GitHubFetchTool(Tool):
    """Fetches repository metadata, file trees, and text files from GitHub."""

    name = "github_fetch"
    description = (
        "Inspect a GitHub repository: parse_url, repo_info, list_tree, or download_file "
        "into the run workspace."
    )
    input_schema = GitHubFetchInput

    def __init__(
        self,
        run_context: RunContext,
        *,
        github_token: str | None = None,
        timeout_seconds: float = 15.0,
        max_file_size_bytes: int = 200 * 1024,
        transport: httpx.BaseTransport | None = None,
        failure_injector: FailureInjector | None = None,
    ) -> None:
        self._run_context = run_context
        self._github_token = github_token
        self._timeout_seconds = timeout_seconds
        self._max_file_size_bytes = max_file_size_bytes
        self._base_transport = transport
        self._failure_injector = failure_injector

    def _build_client(self) -> httpx.Client:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "repo-auditor-agent",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._github_token:
            headers["Authorization"] = f"Bearer {self._github_token}"

        transport = self._base_transport or httpx.HTTPTransport()
        if self._failure_injector is not None:
            transport = _FailureInjectingTransport(transport, self._failure_injector)

        return httpx.Client(
            base_url="https://api.github.com",
            headers=headers,
            timeout=httpx.Timeout(self._timeout_seconds),
            transport=transport,
        )

    def _resolve_owner_repo(self, params: GitHubFetchInput) -> tuple[str, str]:
        if params.url:
            return parse_github_repo_url(params.url)
        if params.owner and params.repo:
            for label, segment in (("owner", params.owner), ("repo", params.repo)):
                if not segment or segment in (".", "..") or not _SEGMENT_RE.match(segment):
                    raise ValueError(f"Invalid GitHub {label} segment: {segment!r}.")
            return params.owner, params.repo
        raise ValueError("Provide either `url` or both `owner` and `repo`.")

    def _request_json(
        self, client: httpx.Client, method: str, endpoint: str, **kwargs: Any
    ) -> dict[str, Any] | ToolResult:
        try:
            response = client.request(method, endpoint, **kwargs)
        except httpx.TimeoutException as exc:
            return ToolResult.failure(
                ToolErrorType.TIMEOUT,
                f"GitHub API request timed out: {exc}",
            )
        except httpx.HTTPError as exc:
            return ToolResult.failure(
                ToolErrorType.UNEXPECTED,
                f"GitHub API transport error: {exc}",
            )

        if response.status_code == 404:
            return ToolResult.failure(
                ToolErrorType.NOT_FOUND,
                f"GitHub resource not found ({endpoint}).",
                details={"status_code": 404, "endpoint": endpoint},
            )

        if response.status_code == 429 or (
            response.status_code == 403 and self._has_rate_limit_signal(response)
        ):
            reset_raw = response.headers.get("X-RateLimit-Reset")
            retry_after = response.headers.get("Retry-After")
            remaining = response.headers.get("X-RateLimit-Remaining")
            return ToolResult.failure(
                ToolErrorType.RATE_LIMITED,
                "GitHub API rate limit exceeded.",
                details={
                    "status_code": response.status_code,
                    "reset_at": reset_raw,
                    "retry_after": retry_after,
                    "remaining": remaining,
                },
            )

        if response.status_code >= 400:
            return ToolResult.failure(
                ToolErrorType.UNEXPECTED,
                f"GitHub API returned HTTP {response.status_code}.",
                details={"status_code": response.status_code, "endpoint": endpoint},
            )

        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError) as exc:
            return ToolResult.failure(
                ToolErrorType.UNEXPECTED,
                f"Malformed JSON from GitHub API: {exc}",
                details={"endpoint": endpoint},
            )

        if not isinstance(data, dict):
            return ToolResult.failure(
                ToolErrorType.UNEXPECTED,
                "Unexpected non-object JSON payload from GitHub API.",
                details={"endpoint": endpoint},
            )
        return data

    @staticmethod
    def _has_rate_limit_signal(response: httpx.Response) -> bool:
        remaining = response.headers.get("X-RateLimit-Remaining")
        if remaining == "0":
            return True
        if "Retry-After" in response.headers or "X-RateLimit-Reset" in response.headers:
            return True
        return "rate limit" in response.text.lower()

    def _run(self, params: GitHubFetchInput) -> ToolResult | dict[str, Any]:
        if params.action == "parse_url":
            if not params.url:
                return ToolResult.failure(
                    ToolErrorType.INVALID_INPUT,
                    "`url` is required for action='parse_url'.",
                )
            try:
                owner, repo = parse_github_repo_url(params.url)
            except ValueError as exc:
                return ToolResult.failure(ToolErrorType.INVALID_INPUT, str(exc))
            return {
                "owner": owner,
                "repo": repo,
                "canonical_url": f"https://github.com/{owner}/{repo}",
            }

        try:
            owner, repo = self._resolve_owner_repo(params)
        except ValueError as exc:
            return ToolResult.failure(ToolErrorType.INVALID_INPUT, str(exc))

        with self._build_client() as client:
            if params.action == "repo_info":
                return self._handle_repo_info(client, owner, repo)
            if params.action == "list_tree":
                return self._handle_list_tree(client, owner, repo, params)
            if params.action == "download_file":
                return self._handle_download_file(client, owner, repo, params)
            if params.action == "download_files":
                return self._handle_download_files(client, owner, repo, params)

        return ToolResult.failure(
            ToolErrorType.INVALID_INPUT, f"Unsupported action: {params.action!r}"
        )

    def _handle_repo_info(
        self, client: httpx.Client, owner: str, repo: str
    ) -> ToolResult | dict[str, Any]:
        payload = self._request_json(client, "GET", f"/repos/{owner}/{repo}")
        if isinstance(payload, ToolResult):
            return payload
        return {
            "owner": owner,
            "repo": repo,
            "full_name": payload.get("full_name", f"{owner}/{repo}"),
            "description": payload.get("description"),
            "default_branch": payload.get("default_branch", "main"),
            "language": payload.get("language"),
            "stargazers_count": payload.get("stargazers_count", 0),
            "size_kb": payload.get("size", 0),
            "html_url": payload.get("html_url", f"https://github.com/{owner}/{repo}"),
        }

    def _handle_list_tree(
        self, client: httpx.Client, owner: str, repo: str, params: GitHubFetchInput
    ) -> ToolResult | dict[str, Any]:
        ref = params.ref
        if ref is not None:
            try:
                ref = validate_git_ref(ref)
            except ValueError as exc:
                return ToolResult.failure(ToolErrorType.INVALID_INPUT, str(exc))
        else:
            info = self._request_json(client, "GET", f"/repos/{owner}/{repo}")
            if isinstance(info, ToolResult):
                return info
            ref = str(info.get("default_branch") or "HEAD")

        encoded_ref = quote(ref, safe="/")
        tree_payload = self._request_json(
            client,
            "GET",
            f"/repos/{owner}/{repo}/git/trees/{encoded_ref}",
            params={"recursive": "1"},
        )
        if isinstance(tree_payload, ToolResult):
            return tree_payload

        raw_tree = tree_payload.get("tree", [])
        if not isinstance(raw_tree, list):
            return ToolResult.failure(
                ToolErrorType.UNEXPECTED,
                "GitHub tree response missing `tree` list.",
            )

        prefix = (params.path or "").strip("/")
        norm_exts = (
            tuple(ext if ext.startswith(".") else f".{ext}" for ext in params.extensions)
            if params.extensions
            else None
        )
        filtered: list[dict[str, Any]] = []
        for item in raw_tree:
            if not isinstance(item, dict):
                continue
            item_path = str(item.get("path", ""))
            if prefix and not (item_path == prefix or item_path.startswith(f"{prefix}/")):
                continue
            if norm_exts is not None and not item_path.endswith(norm_exts):
                continue
            filtered.append(
                {
                    "path": item_path,
                    "type": item.get("type", "blob"),
                    "size": item.get("size"),
                }
            )

        capped = filtered[: params.max_entries]
        truncated = bool(tree_payload.get("truncated", False)) or len(filtered) > params.max_entries
        return {
            "owner": owner,
            "repo": repo,
            "ref": ref,
            "total_entries": len(filtered),
            "returned_entries": len(capped),
            "truncated": truncated,
            "entries": capped,
        }

    def _handle_download_file(
        self, client: httpx.Client, owner: str, repo: str, params: GitHubFetchInput
    ) -> ToolResult | dict[str, Any]:
        if not params.path or not params.path.strip():
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                "`path` is required for action='download_file'.",
            )

        rel_path = Path(params.path.strip().lstrip("/"))
        if rel_path.is_absolute() or ".." in rel_path.parts or not rel_path.parts:
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"Invalid repository file path: {params.path!r}.",
            )

        if params.ref is not None:
            try:
                validate_git_ref(params.ref)
            except ValueError as exc:
                return ToolResult.failure(ToolErrorType.INVALID_INPUT, str(exc))

        query = {"ref": params.ref} if params.ref else None
        encoded_path = quote(rel_path.as_posix(), safe="/")
        payload = self._request_json(
            client,
            "GET",
            f"/repos/{owner}/{repo}/contents/{encoded_path}",
            params=query,
        )
        if isinstance(payload, ToolResult):
            return payload

        if payload.get("type") != "file":
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"Path '{rel_path.as_posix()}' is not a regular file.",
            )

        reported_size = payload.get("size")
        if isinstance(reported_size, int) and reported_size > self._max_file_size_bytes:
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"File '{rel_path.as_posix()}' ({reported_size} bytes) exceeds "
                f"max_file_size_bytes ({self._max_file_size_bytes}).",
            )

        encoded = payload.get("content")
        encoding = payload.get("encoding")
        if not isinstance(encoded, str) or encoding != "base64":
            return ToolResult.failure(
                ToolErrorType.UNEXPECTED,
                f"Unsupported or missing file content encoding ({encoding!r}).",
            )

        try:
            raw_bytes = base64.b64decode(encoded, validate=False)
        except Exception as exc:
            return ToolResult.failure(
                ToolErrorType.UNEXPECTED,
                f"Failed to decode base64 file content: {exc}",
            )

        if len(raw_bytes) > self._max_file_size_bytes:
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"Decoded file '{rel_path.as_posix()}' ({len(raw_bytes)} bytes) exceeds "
                f"max_file_size_bytes ({self._max_file_size_bytes}).",
            )

        if _is_binary_bytes(raw_bytes):
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"Refusing binary file '{rel_path.as_posix()}'.",
            )

        repo_dir = (self._run_context.workspace_dir / f"{owner}__{repo}").resolve()
        local_rel = _safe_local_rel_path(rel_path)
        target_path = (repo_dir / local_rel).resolve()
        if not target_path.is_relative_to(repo_dir):
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"Resolved path escapes workspace repository directory: {params.path!r}.",
            )

        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(raw_bytes)

        return {
            "owner": owner,
            "repo": repo,
            "path": rel_path.as_posix(),
            "relative_path": f"{owner}__{repo}/{local_rel.as_posix()}",
            "saved_path": str(target_path),
            "size_bytes": len(raw_bytes),
        }

    def _handle_download_files(
        self, client: httpx.Client, owner: str, repo: str, params: GitHubFetchInput
    ) -> ToolResult | dict[str, Any]:
        if not params.paths:
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                "`paths` is required and must be non-empty for action='download_files'.",
            )
        if len(params.paths) > 30:
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"Too many paths ({len(params.paths)}); maximum allowed is 30.",
            )

        downloaded: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        not_attempted: list[str] = []
        skipped_reason: str | None = None
        first_error: ToolResult | None = None

        for idx, file_path in enumerate(params.paths):
            single_params = params.model_copy(
                update={"action": "download_file", "path": file_path, "paths": None}
            )
            outcome = self._handle_download_file(client, owner, repo, single_params)
            if isinstance(outcome, ToolResult):
                assert outcome.error is not None
                if first_error is None:
                    first_error = outcome
                failed.append(
                    {
                        "path": file_path,
                        "error_type": outcome.error.type.value,
                        "message": outcome.error.message,
                    }
                )
                if outcome.error.type == ToolErrorType.RATE_LIMITED:
                    not_attempted = list(params.paths[idx + 1 :])
                    skipped_reason = "Stopped early due to GitHub API rate_limited error."
                    break
            else:
                downloaded.append(outcome)

        if not downloaded:
            assert first_error is not None and first_error.error is not None
            return ToolResult.failure(
                first_error.error.type,
                first_error.error.message,
                details={
                    "downloaded": downloaded,
                    "failed": failed,
                    "not_attempted": not_attempted,
                    "skipped_reason": skipped_reason,
                },
            )

        return {
            "downloaded": downloaded,
            "failed": failed,
            "not_attempted": not_attempted,
            "skipped_reason": skipped_reason,
        }
