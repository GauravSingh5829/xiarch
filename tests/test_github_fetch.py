"""Tests for GitHubFetchTool using httpx.MockTransport and FailureInjector."""

import base64
from pathlib import Path

import httpx
import pytest

from auditor.failure_injection import FailureInjector, FailureMode
from auditor.models import ToolErrorType
from auditor.run_context import create_run_context
from auditor.tools.github_fetch import GitHubFetchTool, parse_github_repo_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/octocat/Hello-World", ("octocat", "Hello-World")),
        ("https://github.com/octocat/Hello-World/", ("octocat", "Hello-World")),
        ("https://github.com/octocat/Hello-World.git", ("octocat", "Hello-World")),
        ("https://github.com/octocat/Hello-World.git/", ("octocat", "Hello-World")),
        ("http://github.com/my_org/my.repo-1", ("my_org", "my.repo-1")),
    ],
)
def test_parse_github_repo_url_valid(url: str, expected: tuple[str, str]) -> None:
    assert parse_github_repo_url(url) == expected


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "github.com/octocat/Hello-World",
        "ftp://github.com/octocat/Hello-World",
        "https://gitlab.com/octocat/Hello-World",
        "https://github.com/octocat",
        "https://github.com/octocat/Hello-World/issues",
        "https://github.com/octocat/Hello-World?tab=readme",
        "https://github.com/octocat/Hello-World#readme",
        "https://github.com/octocat/..",
    ],
)
def test_parse_url_action_rejects_invalid_urls(tmp_path: Path, bad_url: str) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="url_test")
    tool = GitHubFetchTool(ctx)
    res = tool.run({"action": "parse_url", "url": bad_url})

    assert res.ok is False
    assert res.error is not None
    assert res.error.type == ToolErrorType.INVALID_INPUT


def test_repo_info_list_tree_and_download_file(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="gh_ok")
    py_content = base64.b64encode(b"def greet():\n    return 'hi'\n").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer test-token"
        path = request.url.path
        if path == "/repos/owner/repo":
            return httpx.Response(
                200,
                json={
                    "full_name": "owner/repo",
                    "default_branch": "main",
                    "language": "Python",
                    "stargazers_count": 7,
                    "size": 12,
                },
            )
        if path == "/repos/owner/repo/git/trees/main":
            return httpx.Response(
                200,
                json={
                    "truncated": False,
                    "tree": [
                        {"path": "README.md", "type": "blob", "size": 20},
                        {"path": "src/app.py", "type": "blob", "size": 30},
                        {"path": "src/util.py", "type": "blob", "size": 40},
                    ],
                },
            )
        if path == "/repos/owner/repo/contents/src/app.py":
            return httpx.Response(
                200,
                json={
                    "type": "file",
                    "encoding": "base64",
                    "size": 27,
                    "content": py_content,
                },
            )
        return httpx.Response(404, json={"message": "Not Found"})

    tool = GitHubFetchTool(
        ctx,
        github_token="test-token",
        transport=httpx.MockTransport(handler),
    )

    info_res = tool.run({"action": "repo_info", "url": "https://github.com/owner/repo"})
    assert info_res.ok is True
    assert info_res.data["default_branch"] == "main"

    tree_res = tool.run(
        {"action": "list_tree", "owner": "owner", "repo": "repo", "max_entries": 2}
    )
    assert tree_res.ok is True
    assert tree_res.data["truncated"] is True
    assert tree_res.data["total_entries"] == 3
    assert len(tree_res.data["entries"]) == 2

    dl_res = tool.run(
        {
            "action": "download_file",
            "owner": "owner",
            "repo": "repo",
            "path": "src/app.py",
        }
    )
    assert dl_res.ok is True
    expected_file = ctx.workspace_dir / "owner__repo" / "src" / "app.py"
    assert expected_file.is_file()
    assert expected_file.read_text(encoding="utf-8") == "def greet():\n    return 'hi'\n"


def test_download_file_refuses_oversized_and_binary(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="gh_limits")
    binary_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n\x00\x00").decode("ascii")
    big_b64 = base64.b64encode(b"a" * 500).decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/big.txt"):
            return httpx.Response(
                200,
                json={"type": "file", "encoding": "base64", "size": 500, "content": big_b64},
            )
        return httpx.Response(
            200,
            json={"type": "file", "encoding": "base64", "size": 10, "content": binary_b64},
        )

    tool = GitHubFetchTool(
        ctx,
        max_file_size_bytes=100,
        transport=httpx.MockTransport(handler),
    )

    big_res = tool.run(
        {"action": "download_file", "owner": "o", "repo": "r", "path": "big.txt"}
    )
    assert big_res.ok is False
    assert big_res.error is not None
    assert big_res.error.type == ToolErrorType.INVALID_INPUT

    bin_res = tool.run(
        {"action": "download_file", "owner": "o", "repo": "r", "path": "logo.png"}
    )
    assert bin_res.ok is False
    assert bin_res.error is not None
    assert bin_res.error.type == ToolErrorType.INVALID_INPUT


def test_github_http_error_mappings(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="gh_errors")

    def make_tool(handler) -> GitHubFetchTool:
        return GitHubFetchTool(ctx, transport=httpx.MockTransport(handler))

    res_404 = make_tool(lambda req: httpx.Response(404, json={"message": "Not Found"})).run(
        {"action": "repo_info", "owner": "o", "repo": "missing"}
    )
    assert res_404.ok is False
    assert res_404.error is not None
    assert res_404.error.type == ToolErrorType.NOT_FOUND

    res_403_rl = make_tool(
        lambda req: httpx.Response(
            403,
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000123"},
            json={"message": "API rate limit exceeded"},
        )
    ).run({"action": "repo_info", "owner": "o", "repo": "r"})
    assert res_403_rl.ok is False
    assert res_403_rl.error is not None
    assert res_403_rl.error.type == ToolErrorType.RATE_LIMITED
    assert res_403_rl.error.details is not None
    assert res_403_rl.error.details["reset_at"] == "1700000123"

    def raise_timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    res_timeout = make_tool(raise_timeout).run(
        {"action": "repo_info", "owner": "o", "repo": "r"}
    )
    assert res_timeout.ok is False
    assert res_timeout.error is not None
    assert res_timeout.error.type == ToolErrorType.TIMEOUT

    res_bad_json = make_tool(
        lambda req: httpx.Response(200, content=b"{bad json")
    ).run({"action": "repo_info", "owner": "o", "repo": "r"})
    assert res_bad_json.ok is False
    assert res_bad_json.error is not None
    assert res_bad_json.error.type == ToolErrorType.UNEXPECTED


@pytest.mark.parametrize("bad_ref", ["../../user", "/main", "main..dev", "bad ref"])
def test_github_fetch_rejects_invalid_ref(tmp_path: Path, bad_ref: str) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="bad_ref")
    tool = GitHubFetchTool(
        ctx,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={})),
    )

    tree_res = tool.run({"action": "list_tree", "owner": "o", "repo": "r", "ref": bad_ref})
    assert tree_res.ok is False
    assert tree_res.error is not None
    assert tree_res.error.type == ToolErrorType.INVALID_INPUT

    dl_res = tool.run(
        {
            "action": "download_file",
            "owner": "o",
            "repo": "r",
            "path": "README.md",
            "ref": bad_ref,
        }
    )
    assert dl_res.ok is False
    assert dl_res.error is not None
    assert dl_res.error.type == ToolErrorType.INVALID_INPUT


def test_github_fetch_accepts_slash_ref_and_percent_encodes_path(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="encode_path")
    seen_urls: list[str] = []
    content_b64 = base64.b64encode(b"hello").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={"type": "file", "encoding": "base64", "size": 5, "content": content_b64},
        )

    tool = GitHubFetchTool(ctx, transport=httpx.MockTransport(handler))
    res = tool.run(
        {
            "action": "download_file",
            "owner": "o",
            "repo": "r",
            "ref": "feature/x",
            "path": "docs/my file #1?.md",
        }
    )

    assert res.ok is True
    assert len(seen_urls) == 1
    assert "/repos/o/r/contents/docs/my%20file%20%231%3F.md?ref=feature%2Fx" in seen_urls[0]


def test_list_tree_extensions_filter(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="tree_ext")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "truncated": False,
                "tree": [
                    {"path": "README.md", "type": "blob", "size": 10},
                    {"path": "src/a.py", "type": "blob", "size": 20},
                    {"path": "src/b.txt", "type": "blob", "size": 30},
                ],
            },
        )

    tool = GitHubFetchTool(ctx, transport=httpx.MockTransport(handler))
    res = tool.run(
        {
            "action": "list_tree",
            "owner": "o",
            "repo": "r",
            "ref": "main",
            "extensions": [".py"],
        }
    )

    assert res.ok is True
    assert res.data["total_entries"] == 1
    assert [e["path"] for e in res.data["entries"]] == ["src/a.py"]


def test_download_files_rejects_over_30_paths(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="dl_max")
    tool = GitHubFetchTool(
        ctx,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={})),
    )
    res = tool.run(
        {
            "action": "download_files",
            "owner": "o",
            "repo": "r",
            "paths": [f"f{i}.py" for i in range(31)],
        }
    )
    assert res.ok is False
    assert res.error is not None
    assert res.error.type == ToolErrorType.INVALID_INPUT


def test_download_files_partial_success_all_fail_and_rate_limit_early_stop(
    tmp_path: Path,
) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="dl_batch")
    py_b64 = base64.b64encode(b"print('ok')\n").decode("ascii")

    def partial_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/good.py"):
            return httpx.Response(
                200,
                json={"type": "file", "encoding": "base64", "size": 12, "content": py_b64},
            )
        return httpx.Response(404, json={"message": "Not Found"})

    partial_tool = GitHubFetchTool(ctx, transport=httpx.MockTransport(partial_handler))
    partial = partial_tool.run(
        {
            "action": "download_files",
            "owner": "o",
            "repo": "r",
            "paths": ["good.py", "missing.py"],
        }
    )
    assert partial.ok is True
    assert len(partial.data["downloaded"]) == 1
    assert partial.data["downloaded"][0]["path"] == "good.py"
    assert len(partial.data["failed"]) == 1
    assert partial.data["failed"][0]["error_type"] == "not_found"
    assert partial.data["not_attempted"] == []

    all_fail_tool = GitHubFetchTool(
        ctx,
        transport=httpx.MockTransport(lambda req: httpx.Response(404, json={"message": "No"})),
    )
    all_fail = all_fail_tool.run(
        {
            "action": "download_files",
            "owner": "o",
            "repo": "r",
            "paths": ["a.py", "b.py"],
        }
    )
    assert all_fail.ok is False
    assert all_fail.error is not None
    assert all_fail.error.type == ToolErrorType.NOT_FOUND
    assert len(all_fail.error.details["failed"]) == 2

    def rl_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/first.py"):
            return httpx.Response(
                200,
                json={"type": "file", "encoding": "base64", "size": 12, "content": py_b64},
            )
        return httpx.Response(
            429,
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000000"},
            json={"message": "rate limited"},
        )

    rl_tool = GitHubFetchTool(ctx, transport=httpx.MockTransport(rl_handler))
    rl_res = rl_tool.run(
        {
            "action": "download_files",
            "owner": "o",
            "repo": "r",
            "paths": ["first.py", "second.py", "third.py"],
        }
    )
    assert rl_res.ok is True
    assert [d["path"] for d in rl_res.data["downloaded"]] == ["first.py"]
    assert len(rl_res.data["failed"]) == 1
    assert rl_res.data["failed"][0]["path"] == "second.py"
    assert rl_res.data["failed"][0]["error_type"] == "rate_limited"
    assert rl_res.data["not_attempted"] == ["third.py"]
    assert rl_res.data["skipped_reason"] is not None


@pytest.mark.parametrize(
    ("mode", "expected_error"),
    [
        (FailureMode.TIMEOUT, ToolErrorType.TIMEOUT),
        (FailureMode.RATE_LIMIT, ToolErrorType.RATE_LIMITED),
        (FailureMode.NOT_FOUND, ToolErrorType.NOT_FOUND),
        (FailureMode.BAD_JSON, ToolErrorType.UNEXPECTED),
        (FailureMode.TOOL_CRASH, ToolErrorType.UNEXPECTED),
    ],
)
def test_github_fetch_failure_injection_modes(
    tmp_path: Path, mode: FailureMode, expected_error: ToolErrorType
) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id=f"inject_{mode.value}")
    injector = FailureInjector(mode, once=True)

    def ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"full_name": "octocat/Hello-World"})

    tool = GitHubFetchTool(
        ctx,
        transport=httpx.MockTransport(ok_handler),
        failure_injector=injector,
    )

    first = tool.run({"action": "repo_info", "owner": "octocat", "repo": "Hello-World"})
    assert first.ok is False
    assert first.error is not None
    assert first.error.type == expected_error

    # Because once=True, the second call recovers via the real transport
    second = tool.run({"action": "repo_info", "owner": "octocat", "repo": "Hello-World"})
    assert second.ok is True
    assert second.data["full_name"] == "octocat/Hello-World"


@pytest.mark.integration
def test_github_fetch_live_public_repo(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="live_integration")
    tool = GitHubFetchTool(ctx, timeout_seconds=15.0)
    res = tool.run(
        {"action": "repo_info", "url": "https://github.com/octocat/Hello-World"}
    )
    assert res.ok is True
    assert res.data["full_name"] == "octocat/Hello-World"
