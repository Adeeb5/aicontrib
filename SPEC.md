# aicontrib specification 1.0

This document defines what an AI-contribution disclosure is, how `aicontrib`
recognises one, what each policy preset requires, and how implementations prove
conformance. Version `1.0` corresponds to `aicontrib` 1.0.0 (`SPEC_VERSION` in
`src/aicontrib/spec.py`).

The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

## 1. Scope

The specification covers three things:

1. **Detection** of AI attribution in commit messages and pull request
   descriptions (§2, §3).
2. **Policy evaluation** over a set of commits plus an optional pull request
   description (§4, §5).
3. **Reporting** of findings, audit metrics and benchmark results (§6, §7, §8).

It deliberately does not define how a project chooses its policy, nor does it
attempt to detect AI involvement that leaves no textual trace. The unit of
analysis is an explicit attribution artifact.

## 2. Attribution artifacts

An **attribution** is a record with these fields:

| field | meaning |
| --- | --- |
| `kind` | one of `assisted-by`, `co-author`, `footer` |
| `key` | the trailer key that matched, or the matched marker for `footer` |
| `value` | the trailer value after continuation unfolding, or the matched text |
| `source` | `commit` or `pr-body` |
| `well_formed` | whether the value satisfies the assisted-by grammar (§2.2) |

### 2.1 Recognised sources

**Commit messages.** `aicontrib` parses git trailers from the final paragraph
of a commit message (the trailer block). A trailer line has the form
`Key: Value`; continuation lines start with whitespace and are folded into the
previous value with a single space. Trailer keys are matched case-insensitively:

- **Assisted-by keys**: `Assisted-by`, `AI-Assisted-By`, `AI-Assistance`,
  `Generated-By`, `AI-Generated-By`, `Authored-By-AI`. These produce an
  attribution of kind `assisted-by`.
- **Co-Authored-By**: produces kind `co-author` only when the value matches a
  known AI tool or model name (for example `Copilot`, `Claude`, `Codex`,
  `Cursor`, `Gemini`); human co-authors are ignored. The e-mail part is optional
  for matching.
- **Footers**: lines outside the assisted-by keys, such as
  `Generated with Claude Code`, `🤖 Generated with Codex`,
  `This patch was AI-assisted.`, match a footer pattern and produce kind
  `footer`.

A human `Assisted-by: Jane Doe <jane@example.com>` is not an AI attribution: the
value does not name a known AI tool or model and does not use the `Tool:Model`
form.

**Pull request descriptions.** The same trailer keys are recognised anywhere in
the description, optionally preceded by markdown quote or list markers (`>`,
`-`, `*`). Footer markers and an explicit prose disclosure also count (§3).

### 2.2 Assisted-by value grammar

```
value    = name [ ":" model ]
name     = known AI tool name, e.g. ClaudeCode, Codex, Copilot, Cursor, Gemini
model    = non-empty model identifier, e.g. claude-sonnet-4-5, gpt-5.2
```

The canonical form is `Assisted-by: Tool:Model`. An assisted-by value is
`well_formed` when either both `name` and `model` are non-empty, or the value
is a bare known AI tool name (`Assisted-by: Claude`). A trailing or empty model
such as `Assisted-by: Claude:` is **malformed** (`well_formed = false`).
Policy determines whether malformed values are errors or warnings (§4).

## 3. Prose disclosure in pull request descriptions

In addition to trailer-like lines, a pull request description **discloses AI
involvement** when it contains one of:

- a first-person statement connecting the author to an AI tool or AI activity,
  e.g. `I used Claude to draft the tests.`, `I wrote this with Gemini's help.`;
- an action verb with an AI target in a sentence or after a starter word,
  e.g. `Used Codex for the migration.`;
- a passive construction, e.g. `Tests were generated with Copilot.`;
- the AI tool as the subject, e.g. `Claude helped me with the migration
  script.`;
- a help phrase, e.g. `with the help of Claude`;
- an explicit marker at the start of a line or after a colon, e.g.
  `AI-assisted`, `AI disclosure:`, `Disclosure: written with Claude`;
- a clause stating that the pull request, commit, patch, change or code was
  AI-assisted, AI-generated, AI-written, AI-drafted or AI-authored.

Descriptions of *features that involve AI* are **not** disclosures. For
example, `This PR adds an AI-powered feature with unit tests.`, `Handle
AI-generated field names from the API.` and `Checks for cursor position bounds.`
MUST NOT be treated as disclosures. Mentioning an AI tool as an implementation
detail (`Add a Claude API client`) is also not a disclosure unless tied to an
author statement or marker as above.

## 4. Policy model

A policy is a set of boolean flags plus author ignore patterns:

| flag | meaning |
| --- | --- |
| `forbid_ai` | AI-written contributions are not accepted; any AI attribution is an error |
| `forbid_attribution_trailers` | disclosure belongs in the PR description, not in commit trailers |
| `require_assisted_by` | commits that declare AI involvement must carry a well-formed `Assisted-by` trailer |
| `require_body_disclosure` | a PR description MUST disclose AI involvement when commits declare it |
| `ignore_authors` | substrings matched against author and committer identities; matching commits are skipped |

### 4.1 Presets

| preset | forbid_ai | forbid_attribution_trailers | require_assisted_by | require_body_disclosure |
| --- | --- | --- | --- | --- |
| `allow` | no | no | no | no |
| `assisted-by-trailer` | no | no | yes | yes |
| `disclose` | no | no | no | yes |
| `disclose-in-body` | no | yes | no | yes |
| `forbid` | yes | no | no | no |

`assisted-by-trailer` is the default when no configuration is found.

### 4.2 Configuration discovery

`.aicontrib.toml` is searched from the current directory upward to the repository
root, then `[tool.aicontrib]` in `pyproject.toml`. Both use the same keys as the
flags above plus `mode`.

## 5. Checks

Given commits and an optional PR description, an implementation evaluates
policy and emits findings. Finding order is not significant; each finding has a
`level` (`error` or `warning`), `code`, `message` and optional `commit` SHA.

| code | level | condition |
| --- | --- | --- |
| `AI_FORBIDDEN` | error | policy forbids AI and a commit carries an AI attribution, or the PR description declares AI involvement |
| `TRAILER_NOT_ALLOWED` | error | policy forbids attribution trailers and a commit carries an `assisted-by` or `co-author` attribution |
| `ASSISTED_BY_MISSING` | error | policy requires `Assisted-by`, and either a commit declares AI involvement without an `assisted-by` attribution, or the PR description declares AI involvement while no commit has an `assisted-by` attribution |
| `ASSISTED_BY_FORMAT` | error when `require_assisted_by`, otherwise warning | an `assisted-by` attribution is malformed (§2.2) |
| `BODY_DISCLOSURE_MISSING` | error | policy requires body disclosure, a PR description is supplied, commits declare AI involvement, and the PR description does not disclose AI (§3) |

Notes:

- `AI_FORBIDDEN` per commit stops further checks for that commit.
- `ignore_authors` commits are skipped before any check, including declaration
  tracking.
- In `disclose-in-body`, commit trailer attributions produce
  `TRAILER_NOT_ALLOWED`; if the PR description still lacks a disclosure,
  `BODY_DISCLOSURE_MISSING` is emitted as well.
- `ASSISTED_BY_MISSING` fires both per commit (a footer, co-author or other
  attribution without an `Assisted-by` trailer) and at PR level (the PR
  description declares AI by trailer-like line or prose (§3) while no commit
  has an `Assisted-by` trailer).
- With `--strict`, warnings are treated as errors for the exit status.

## 6. Reports and exit codes

`aicontrib check --format json` emits:

```json
{
  "ok": true,
  "mode": "assisted-by-trailer",
  "findings": [{"level": "error", "code": "AI_FORBIDDEN", "message": "...", "commit": "..."}]
}
```

Exit codes are `0` when `ok` is true, `1` when errors are present, and `2` for
usage or input errors. `aicontrib check --format sarif` emits SARIF 2.1.0 with
rule metadata for all five codes.

## 7. Audit

`aicontrib audit [range]` reports, for commits in the range excluding
`ignore_authors` matches:

- **adoption** = AI-declared commits / eligible commits;
- **compliance** = declared commits with no error findings / AI-declared commits
  (`null` when nothing is declared);
- **clean rate** = commits with no error findings / eligible commits;
- counts by finding code, attribution kind and tool name extracted from
  `assisted-by` (`Tool` part) or `co-author` (name part);
- up to 20 violation summaries in text output (all in JSON).

The audit is commit-only: PR descriptions are unavailable to it, so
`BODY_DISCLOSURE_MISSING` is never produced.

## 8. Benchmark

`aicontrib benchmark` scores detection against the bundled corpus
`src/aicontrib/benchmark/corpus.jsonl`: 143 hand-labelled items (60 commits, 83
PR descriptions; 68 positives, 75 negatives) covering trailers, key variants,
malformed values, continuation lines, co-authors, footers, prose disclosures
and hard negatives. Each line is a JSON object with `id`, `kind` (`commit` or
`pr-body`), `text`, `ai_attribution` (bool) and `category`.

Reported metrics are precision, recall, F1 and accuracy overall, per kind, and
per category, plus a misclassified list. `--fail-on-error` returns exit code 1
when any item is misclassified.

## 9. Conformance

Conformance vectors live in `src/aicontrib/conformance.json` and are run by:

```
aicontrib conformance [--file PATH] [--json]
```

Each vector has an `id`, an `input`, and an `expect` object. `input` carries
`commit` or `commits` (git messages), optional `pr_body`, optional `author`,
optional `preset` (default `assisted-by-trailer`), and optional `policy` flag
overrides. `expect` may assert any of:

- `commit_attributions`: ordered list of `[kind, well_formed]` for commit
  attributions (concatenated across `commits`);
- `body_attributions`: ordered list of `[kind, well_formed]` for PR-body
  trailer-like attributions;
- `discloses`: whether prose disclosure (§3) is detected in `pr_body`;
- `findings`: unordered list of `[level, code]` pairs from policy checks (§5).

The runner exits `1` if any vector fails. Implementations claiming version 1.0
conformance MUST pass all bundled vectors.

## 10. Versioning

The specification version is independent of the package version but tracks
breaking changes to detection or policy semantics. Adding new vectors or
presets is backwards compatible; changing the meaning of an existing preset,
code or vector is a new major specification version.
