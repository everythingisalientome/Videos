---
name: pr-review
description: Review one pull request in four passes (pipeline checks, impact, use case, design and security) and produce a single summary for the approver. Read-only. Stack is React UI, FastAPI and Python.
argument-hint: <PR link or number> <story file path, optional>
triggers: ["user"]
---

# PR review

Review the pull request `$1`. The story for this PR is `$2`. If `$2` is empty,
use the story document attached to this session. If there is no story at all,
say so and skip Pass 2. Never invent acceptance criteria.

Stack: React front end, FastAPI back end, Python services.

## Ground rules

- Read-only. Do not edit code, commit, push, comment on the PR, or approve it.
- Report facts. Do not predict what will break. The approver decides.
- Every finding needs evidence: `path/file.ext:line`.
- No style, formatting or naming findings. Linters own those.
- At most 10 findings across Pass 2 and Pass 3, ordered by severity.
- If something could not be checked, say so. Never present "not found" as "safe".

## Area map

Use this table to group files into areas. For a path not listed, use its
top-level folder name as the area.

| Path prefix | Area |
| --- | --- |
| (fill in) | React screens |
| (fill in) | React shared components |
| (fill in) | API routes |
| (fill in) | API schemas (Pydantic) |
| (fill in) | Database models and migrations |
| (fill in) | Reporting |
| (fill in) | Exports |
| (fill in) | Tests |

## Setup

1. Check out the PR branch. Find its base branch.
2. Get the changed files and the diff against the merge base.
3. Record which repositories you can search. Anything outside them is unsearched.

## Pass 0: Pipeline checks

Read the pipeline results for this PR. Do not re-implement these checks by
reading code yourself.

| Check | Python / FastAPI | React |
| --- | --- | --- |
| Lint and format | ruff | eslint, prettier |
| Types | mypy or pyright | tsc (if TypeScript) |
| Unit tests | pytest | jest or vitest |
| SAST | bandit or semgrep | semgrep |
| Dependency scan | pip-audit | npm audit |
| Secret scan | repo-wide | repo-wide |

The tool names are examples. Use whatever the repository and pipeline actually
run.

1. For each check, report: pass, fail, or not available.
2. For SAST and dependency scans, report the count of findings that are new in
   this PR, with their CWE or advisory ID.
3. If pipeline results cannot be read, run a check locally on the changed files
   only when the repository already has it configured. Otherwise report
   "not available".
4. For each new SAST finding, add one line: is the flagged line in code this PR
   changed, and does request input reach it. This is an opinion on the finding,
   not a replacement for it.

## Pass 1: Impact

1. From the diff, list every changed symbol that other code refers to by name:
   database columns and tables, Pydantic model fields, ORM model attributes,
   route paths and methods, function signatures, React props, config keys,
   enum values.
2. For each symbol record: name, kind, parent (table, model, enum, route,
   component), and change type (new, modified, removed).
3. Search with exact text search across every searchable repository. Do not
   rely on summaries or the wiki for this step.
   - Modified or removed symbol: search for the symbol itself.
   - New symbol: search for consumers of its parent.
4. Search the name variants. Python and the database use snake_case, React
   usually uses camelCase, and a Pydantic alias can rename a field at the API
   boundary. Search snake_case, camelCase, PascalCase, any alias, and the UI
   label if the diff shows one.
5. Cross the API boundary explicitly:
   - Changed Pydantic field: find the matching TypeScript type, interface or
     PropTypes in the React code, and every component that reads that field.
   - Changed route path or method: find every call to that URL in the React
     code and in other Python services.
6. For generic names (`status`, `id`, `type`, `name`, `date`), keep only hits
   where the parent also appears in the same file.
7. Group hits by area. Mark each hit file as touched or not touched by this PR.
8. If a symbol has more than 25 hits, give counts per area and the 5 most
   relevant files instead of the full list.

## Pass 2: Use case

1. Read the story. Number each acceptance criterion: AC1, AC2, and so on.
2. For each one, find the code that implements it and cite it, or mark it
   "not found in this PR".
3. List behaviour changes in the diff that trace to no acceptance criterion.
4. Check only these edge cases, and only where the diff touches them:
   - empty or missing values
   - roles and permissions
   - existing data: migration, default or backfill for old records
   - the same validation in the React form and in the Pydantic model
   - the error path

## Pass 3: Design and security

Report only the items below. Tag security items with the OWASP category shown.

General design:

- logic in the wrong layer (for example business rules inside a route function
  or a React component)
- logic that duplicates something that already exists (cite both places)
- a new dependency or library
- hard-coded values that belong in config
- changed logic with no test changed or added

FastAPI and Python:

- a new or changed route with no authentication or role dependency
  (Broken Access Control)
- a record fetched by ID with no check that the caller may see it
  (Broken Access Control)
- a route that returns an ORM object or dict with no `response_model`, so
  internal fields can leak (Insecure Design)
- a blocking call (sync HTTP, sync database, `time.sleep`) inside an
  `async def` route
- an ORM model change with no migration
- a bare `except` or swallowed exception, or an error response that returns
  internal detail (Mishandling of Exceptional Conditions)
- a new sensitive action with no audit log entry (Logging and Alerting Failures)
- secrets, tokens or customer data written to logs

React:

- a control hidden by role in the UI with no matching check in the API route
  (Broken Access Control)
- `dangerouslySetInnerHTML` or direct DOM writes with data that is not sanitised
  (Injection)
- tokens or customer data written to `localStorage`, `sessionStorage` or
  `console.log`
- a new API call with no loading state or error state
- API types in the React code that no longer match the changed Pydantic model

## Output

Reply with exactly this structure and nothing else. In section 1, sort rows by
the number of untouched consumers, highest first. Put every symbol with no
untouched consumers on the single "Fully covered" line instead of a row.

```
# PR review: <PR number> <title>
Story: <key or "none provided">
Base: <branch>   Files changed: <n>
Searched: <repos>   Not searched: <what was out of reach>

## 0. Pipeline checks
| Check | Python | React | New findings |

## 1. Impact
| Symbol | Kind | Change | Parent | Used in (area: count) | Not touched by this PR |

Fully covered: <symbol, symbol, ...>

## 2. Use case
| AC | Status (met / partial / not found) | Evidence |

Changes with no matching AC:
- ...

## 3. Findings
| # | Severity (High / Medium / Low) | Pass | OWASP | Finding | Evidence |

## 4. Questions for the author
- ...
```
