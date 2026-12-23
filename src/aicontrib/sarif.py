"""SARIF 2.1.0 output for ``aicontrib check`` findings."""

from __future__ import annotations

import json
from typing import Iterable

from .policy import Finding

SARIF_VERSION = "2.1.0"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
TOOL_URI = "https://github.com/Adeeb5/aicontrib"

RULES: dict[str, dict[str, str]] = {
    "AI_FORBIDDEN": {
        "name": "AiForbidden",
        "shortDescription": "AI attribution in a project that forbids AI-written contributions",
        "help": "This project's policy does not accept AI-written contributions. Rewrite without AI help or pick another issue.",
    },
    "TRAILER_NOT_ALLOWED": {
        "name": "TrailerNotAllowed",
        "shortDescription": "AI attribution trailer found where the policy asks for PR-body disclosure only",
        "help": "Move the disclosure to the pull request description and remove the Assisted-by or AI Co-Authored-By trailer.",
    },
    "ASSISTED_BY_MISSING": {
        "name": "AssistedByMissing",
        "shortDescription": "AI involvement declared without the required Assisted-by trailer",
        "help": "Add a trailer such as 'Assisted-by: ClaudeCode:claude-sonnet-4-5' to the commit message.",
    },
    "ASSISTED_BY_FORMAT": {
        "name": "AssistedByFormat",
        "shortDescription": "Assisted-by value does not follow the Tool:Model form",
        "help": "Use 'Assisted-by: Tool:Model', for example 'Assisted-by: Codex:gpt-5.2'.",
    },
    "BODY_DISCLOSURE_MISSING": {
        "name": "BodyDisclosureMissing",
        "shortDescription": "PR description does not disclose declared AI involvement",
        "help": "Add a disclosure line such as 'Assisted-by: ClaudeCode:claude-sonnet-4-5' to the pull request description.",
    },
}


def rule_for(code: str) -> dict[str, str]:
    return RULES.get(
        code,
        {
            "name": code.title().replace("_", ""),
            "shortDescription": f"aicontrib finding {code}",
            "help": "See https://github.com/Adeeb5/aicontrib#checks",
        },
    )


def to_sarif(
    findings: Iterable[Finding],
    *,
    mode: str,
    version: str,
    range_spec: str = "",
) -> dict:
    """Return a SARIF 2.1.0 log dict for ``findings``."""
    findings = list(findings)
    used_codes = sorted({f.code for f in findings})
    rules = []
    for code in used_codes:
        meta = rule_for(code)
        rules.append(
            {
                "id": code,
                "name": meta["name"],
                "shortDescription": {"text": meta["shortDescription"]},
                "fullDescription": {"text": meta["help"]},
                "helpUri": f"{TOOL_URI}#checks",
                "defaultConfiguration": {"level": "error"},
            }
        )
    results = []
    for f in findings:
        locations = []
        if f.sha:
            locations.append(
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": f"commit/{f.sha}", "description": {"text": "git commit"}},
                        "region": {"startLine": 1},
                    },
                    "message": {"text": f"commit {f.sha}"},
                }
            )
        result: dict = {
            "ruleId": f.code,
            "level": "error" if f.level == "error" else "warning",
            "message": {"text": f.message},
            "properties": {"aicontribCode": f.code, "commit": f.sha or None},
        }
        if locations:
            result["locations"] = locations
        results.append(result)
    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "aicontrib",
                        "version": version,
                        "informationUri": TOOL_URI,
                        "rules": rules,
                    }
                },
                "automationDetails": {"id": f"aicontrib/{mode}"},
                "properties": {"mode": mode, "range": range_spec},
                "results": results,
            }
        ],
    }


def dumps(log: dict) -> str:
    return json.dumps(log, indent=2)
