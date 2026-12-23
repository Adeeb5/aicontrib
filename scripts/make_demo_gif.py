#!/usr/bin/env python3
"""Render docs/demo.gif from a small, deterministic terminal transcript.

Requires Pillow; aicontrib itself has no dependencies. Run from the repo root:

    python scripts/make_demo_gif.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 960, 540
BG = (18, 20, 28)
BAR = (30, 33, 44)
FG = (226, 232, 240)
DIM = (148, 163, 184)
GREEN = (74, 222, 128)
RED = (248, 113, 113)
CYAN = (103, 232, 249)
YELLOW = (250, 204, 21)

MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def line_parts(text: str):
    if text.startswith("$ "):
        return [("$ ", GREEN), (text[2:], FG)]
    if text.startswith("error:"):
        return [(text, RED)]
    if text.startswith("aicontrib: ok"):
        return [(text, GREEN)]
    if text.startswith("aicontrib:"):
        return [(text, YELLOW)]
    return [(text, DIM)]


def draw(lines: list[str], cursor: bool = False) -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), BG)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((18, 14, WIDTH - 18, HEIGHT - 14), radius=18, fill=BG, outline=(51, 65, 85), width=2)
    d.rectangle((20, 16, WIDTH - 20, 62), fill=BAR)
    for i, color in enumerate([(248, 113, 113), (250, 204, 21), (74, 222, 128)]):
        d.ellipse((44 + i * 30, 33, 62 + i * 30, 51), fill=color)
    title_font = ImageFont.truetype(MONO, 15)
    title = "aicontrib — lint AI disclosures before you push"
    box = d.textbbox((0, 0), title, font=title_font)
    d.text(((WIDTH - (box[2] - box[0])) / 2, 33), title, font=title_font, fill=DIM)

    font = ImageFont.truetype(MONO, 16)
    bold = ImageFont.truetype(MONO_BOLD, 16)
    y = 88
    for line in lines:
        x = 48
        for part, color in line_parts(line):
            f = bold if part.strip() in {"error:", "aicontrib:"} else font
            d.text((x, y), part, font=f, fill=color)
            x += d.textlength(part, font=f)
        if cursor and line is lines[-1]:
            d.rectangle((x + 2, y + 1, x + 11, y + 19), fill=CYAN)
        y += 24
    return img


def main() -> None:
    script = [
        (
            "$ aicontrib init --mode assisted-by-trailer",
            ["aicontrib: wrote .aicontrib.toml (mode=assisted-by-trailer)"],
            650,
        ),
        (
            "$ aicontrib check HEAD~1..HEAD --pr-body pr.md",
            [
                "error: BODY_DISCLOSURE_MISSING: Commits declare AI involvement but the PR",
                "description does not disclose it.",
                "aicontrib: 1 error(s), 0 warning(s) in 1 commit(s), mode=assisted-by-trailer",
            ],
            1400,
        ),
        (
            "$ aicontrib check HEAD~1..HEAD --pr-body fixed.md",
            ["aicontrib: ok (1 commit(s) checked, mode=assisted-by-trailer)"],
            1800,
        ),
    ]

    frames: list[Image.Image] = []
    durations: list[int] = []
    shown: list[str] = []

    for command, output, hold in script:
        for n in range(2, len(command) + 1, 2):
            frames.append(draw(shown + [command[:n]], cursor=True))
            durations.append(35)
        shown.append(command)
        frames.append(draw(shown, cursor=True))
        durations.append(220)
        for out in output:
            shown.append(out)
            frames.append(draw(shown, cursor=False))
            durations.append(90)
        frames.append(draw(shown, cursor=False))
        durations.append(hold)

    # Hold the final frame a little longer, then loop cleanly.
    durations[-1] += 900

    out = Path(__file__).resolve().parent.parent / "docs" / "demo.gif"
    out.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(
        out,
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    print(f"wrote {out} ({out.stat().st_size / 1024:.0f} KiB, {len(frames)} frames)")


if __name__ == "__main__":
    main()
