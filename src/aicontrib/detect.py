"""Detect AI attribution in commit trailers and free text."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Tool and vendor names that identify an AI assistant in a trailer value or text.
AI_NAME_PATTERN = re.compile(
    r"(?i)\b("
    r"claude|anthropic|copilot|chatgpt|openai|codex|cursor|windsurf|aider|"
    r"coderabbit|devin|gemini|gemma|llama|mistral|codewhisperer|tabnine|"
    r"sourcegraph\s+amp|amp\b|opencode|qwen|deepseek|grok|augment\s+code|"
    r"jules|lovable|bolt\.new|v0\b|zencoder|junie|kiro|cody|continue\.dev|"
    r"ai\s+assistant|ai\s+agent|large\s+language\s+model|llm\b|gpt-[0-9]|o[134]\b"
    r")\b"
)

TRAILER_RE = re.compile(r"^([A-Za-z][A-Za-z0-9-]*):\s*(.*)$")

ASSISTED_KEYS = {
    "assisted-by",
    "ai-assisted-by",
    "ai-assistance",
    "generated-by",
    "ai-generated-by",
    "authored-by-ai",
}

COAUTHOR_KEYS = {"co-authored-by"}

FOOTER_RE = re.compile(
    r"(?i)(generated\s+with\s+(claude|codex|copilot|cursor|chatgpt|ai)|"
    r"written\s+(by|with)\s+(an?\s+)?ai|"
    r"this\s+(commit|pr|pull\s+request|patch)\s+(was|is)\s+(ai[- ]?(generated|assisted|written))|"
    r"assisted[- ]by:\s*\S|"
    r"🤖\s*(generated|co[- ]?authored))"
)


@dataclass
class Trailer:
    key: str
    value: str

    @property
    def key_norm(self) -> str:
        return self.key.strip().lower()


@dataclass
class Attribution:
    """One place where AI involvement is declared."""

    kind: str  # "assisted-by", "co-author", "footer", "invalid"
    key: str
    value: str
    source: str  # e.g. "commit" or "pr-body"
    # A well-formed assisted-by value is "Tool" or "Tool:Model", e.g. "ClaudeCode:claude-sonnet-4-5".
    well_formed: bool = True


@dataclass
class Commit:
    sha: str
    author: str
    committer: str
    subject: str
    body: str
    trailers: list[Trailer] = field(default_factory=list)


def parse_trailers(message: str) -> list[Trailer]:
    """Return trailers from the last paragraph block of a commit message.

    A trailer is a trailing run of ``Key: value`` lines, possibly with
    continuation lines (RFC 822 style). Git ends that block at the first
    blank line above it.
    """
    lines = message.rstrip().splitlines()
    if not lines:
        return []

    block: list[str] = []
    i = len(lines) - 1
    while i >= 0 and lines[i].strip() != "":
        block.append(lines[i])
        i -= 1
    block.reverse()

    trailers: list[Trailer] = []
    for line in block:
        if line[:1] in (" ", "\t") and trailers:
            trailers[-1].value += " " + line.strip()
            continue
        m = TRAILER_RE.match(line.strip())
        if not m:
            # A non-trailer line means the block is prose, not trailers.
            return []
        trailers.append(Trailer(m.group(1), m.group(2).strip()))
    return trailers


def is_ai_name(value: str) -> bool:
    return bool(AI_NAME_PATTERN.search(value))


def assisted_value_ok(value: str) -> bool:
    """``Assisted-by`` should name the tool (and model): ``Tool`` or ``Tool:Model``."""
    v = value.strip()
    if not v:
        return False
    if ":" in v:
        tool, _, model = v.partition(":")
        return bool(tool.strip()) and bool(model.strip())
    # A bare tool name is acceptable if it is known; "Claude 4" is fine too.
    return is_ai_name(v) or bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.+-]*", v))


def find_attributions(commit: Commit) -> list[Attribution]:
    found: list[Attribution] = []
    for t in commit.trailers:
        k = t.key_norm
        if k in ASSISTED_KEYS:
            if not is_ai_name(t.value):
                # Assisted-by sometimes names a human reviewer; then it is not AI.
                continue
            found.append(
                Attribution("assisted-by", t.key, t.value, "commit", assisted_value_ok(t.value))
            )
        elif k in COAUTHOR_KEYS and is_ai_name(t.value):
            found.append(Attribution("co-author", t.key, t.value, "commit"))
    trailer_prefixes = tuple(f"{t.key_norm}:" for t in commit.trailers)
    for line in (commit.body or "").splitlines():
        low = line.strip().lower()
        if trailer_prefixes and low.startswith(trailer_prefixes):
            continue
        if FOOTER_RE.search(line):
            found.append(Attribution("footer", "", line.strip(), "commit"))
            break
    return found


def find_body_attributions(text: str) -> list[Attribution]:
    """Detect AI declarations or tool signatures in a PR/issue description."""
    found: list[Attribution] = []
    if not text:
        return found
    for line in text.splitlines():
        stripped = line.strip().lstrip(">-_*").strip()
        if not stripped:
            continue
        m = re.match(r"(?i)^(assisted[- ]by|ai[- ]assisted[- ]by|ai[- ]assistance)\s*:\s*(.+)$", stripped)
        if m and is_ai_name(m.group(2)):
            found.append(
                Attribution("assisted-by", m.group(1), m.group(2).strip(), "pr-body", assisted_value_ok(m.group(2)))
            )
            continue
        if FOOTER_RE.search(stripped) and "assisted-by:" not in stripped.lower().replace(" ", "-"):
            found.append(Attribution("footer", "", stripped[:200], "pr-body"))
            continue
        m = re.match(r"(?i)^co-authored-by\s*:\s*(.+)$", stripped)
        if m and is_ai_name(m.group(1)):
            found.append(Attribution("co-author", "Co-Authored-By", m.group(1).strip(), "pr-body"))
    return found


# Prose disclosure patterns. A description only counts as a disclosure when an AI
# term or tool name is tied to an author statement ("I used Claude", "drafted with
# Copilot", "Claude helped", "AI disclosure: ..."), or when an explicit AI marker
# such as "AI-assisted:" starts a line. This avoids false positives on prose like
# "adds an AI-powered feature with tests", "handle AI-generated field names" or
# "fix cursor position bounds".
_PROSE_TOOL = (
    r"claude(?:\s+code)?|anthropic|github\s+copilot|copilot|chatgpt|openai|codex|cursor|"
    r"windsurf|aider|coderabbit|devin|gemini|gemma|llama|mistral|codewhisperer|tabnine|"
    r"sourcegraph\s+amp|opencode|qwen|deepseek|grok|augment\s+code|jules|lovable|bolt\.new|"
    r"v0\b|zencoder|junie|kiro|cody|continue\.dev|gpt-[0-9][\w.-]*|o[134]\b"
)
_PROSE_AI = r"ai\b|a\.i\.|llms?\b|generative\s+ai|ai\s+(?:assistant|agent)|assistant|agent"
_PROSE_TARGET = rf"(?:{_PROSE_TOOL}|{_PROSE_AI})"
_PROSE_VERB = (
    r"used|asked|consulted|leveraged|paired|had|got|"
    r"drafted|written|wrote|writes|generated|authored|created|built|prepared|"
    r"refactored|fixed|reviewed|tested|assisted|helped|edited|translated|summarized|"
    r"produced|suggested|implemented|trained|debugged"
)

_PROSE_PATTERNS = [
    # "I used Claude ...", "We paired with Codex", "I relied on Copilot ..."
    re.compile(
        rf"(?i)\b(?:i|we)\b[^.\n]{{0,40}}\b(?:used|asked|consulted|paired|had|got|relied\s+on)\b"
        rf"[^.\n]{{0,30}}\b{_PROSE_TARGET}\b"
    ),
    # "Used an AI agent to ...", "We have used an LLM ..."
    re.compile(
        rf"(?i)(?:^|[.!?\n;:]\s*|\b(?:i|we|have|has|had|was|were)\s+)used\b[^.\n]{{0,40}}\b{_PROSE_TARGET}\b"
    ),
    # "drafted with Claude", "generated by ChatGPT", "written with an AI assistant"
    re.compile(
        rf"(?i)\b(?:{_PROSE_VERB})\b[^.\n]{{0,40}}\b(?:with|by|using|from)\b"
        rf"[^.\n]{{0,40}}\b{_PROSE_TARGET}\b"
    ),
    # "Claude helped ...", "Gemini drafted ...", "Cursor was used ..."
    re.compile(
        rf"(?i)\b(?:{_PROSE_TOOL})\b(?:\s+code)?\s+(?:helped|assisted|drafted|wrote|generated|"
        rf"suggested|fixed|refactored|implemented|reviewed|created|produced|was\s+used|has\s+been\s+used)\b"
    ),
    # "with Gemini's help", "with the help of an AI assistant", "with help from ChatGPT"
    re.compile(
        rf"(?i)\bwith\s+(?:the\s+)?help\s+(?:of|from)\s+(?:an?\s+)?{_PROSE_TARGET}\b"
    ),
    re.compile(
        rf"(?i)\bwith\s+{_PROSE_TARGET}(?:'s|\s+code's)?\s+(?:help|assistance)\b"
    ),
    # Explicit line markers: "AI-assisted: ...", "AI disclosure: ...", "AI assistance: ..."
    re.compile(
        r"(?im)^\s*(?:[-*>_]+\s*)?(?:ai[- ](?:assisted|generated|written|drafted|authored)|"
        r"ai\s+disclosure|ai\s+assistance)\b"
    ),
    # "Partially AI-generated", "AI disclosure:", "Disclosure: I used Cursor ..."
    re.compile(r"(?i)\b(?:partially|mostly|fully)\s+ai[- ](?:assisted|generated|written|drafted|authored)\b"),
    re.compile(r"(?i)\bai\s+disclosure\b"),
    re.compile(rf"(?i)\bdisclosure\s*:\s*[^.\n]{{0,80}}\b{_PROSE_TARGET}\b"),
    # "AI was used to write this", "Claude was used to draft ..."
    re.compile(
        rf"(?i)\b(?:{_PROSE_TARGET})\b[^.\n]{{0,30}}\b(?:was|were|is|are|has\s+been|have\s+been)\s+"
        rf"(?:used|assisted|generated|drafted|written|helped)\b"
    ),
    # "This PR was AI-assisted", "the patch is AI-generated"
    re.compile(
        r"(?i)\b(?:this|the)\s+(?:pr|pull\s+request|commit|patch|change|code)\b[^.\n]{0,40}"
        r"\bai[- ](?:assisted|generated|written|drafted|authored)\b"
    ),
]


def body_discloses_ai(text: str) -> bool:
    """True when the PR body discloses AI use in any accepted form."""
    if not text:
        return False
    if find_body_attributions(text):
        return True
    return any(pattern.search(text) for pattern in _PROSE_PATTERNS)
