# repo-auditor-agent

An agentic AI engineer project in Python 3.11+ that audits GitHub repositories, plans tool calls, self-corrects on failures, and produces structured reports.

> **Status:** Project skeleton only. Planner, executor, and concrete tools will be added in subsequent steps.

## Setup

```bash
cp .env.example .env
make install
```

## Usage

```bash
python -m auditor "Audit https://github.com/owner/repo and suggest fixes" --verbose
```

## Development

```bash
make test
make lint
```
