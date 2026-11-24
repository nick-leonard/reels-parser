"""Claude calls: per-Reel analysis, README research, and claim checks. All outputs are validated Pydantic models."""

import base64
from functools import cache
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from .media import frame_time

Category = Literal[
    "github_repo", "agent_skill", "mcp_server", "model", "dev_tool", "technique", "resources", "paper", "news", "other"
]
EntityKind = Literal[
    "github_repo", "agent_skill", "mcp_server", "model", "library", "product", "website", "video", "article", "paper",
    "company", "other"
]
Verification = Literal["supported", "partially_supported", "contradicted", "unclear"]


class Reference(BaseModel):
    name: str = Field(description="Project, skill, model or product name as best identified")
    kind: EntityKind
    url: str | None = Field(description="Full URL if one is shown or said, e.g. https://github.com/owner/repo")
    author: str | None = Field(description="YouTube channel, author or publisher, if known")
    evidence: Literal["caption", "transcript", "frame", "keep_note"]
    evidence_text: str = Field(description="The exact text or a short description of what was seen")
    frame_seconds: int | None = Field(description="Timestamp of the frame it appeared in, if evidence is frame")


class Claim(BaseModel):
    text: str = Field(description="A specific factual claim the creator makes")
    about: str | None = Field(description="Name of the reference this claim is about, matching Reference.name")


class ReelAnalysis(BaseModel):
    summary: str = Field(description="2-3 sentences: what the Reel shows and why it matters")
    category: Category
    topics: list[str] = Field(description="3-6 short snake_case topic tags")
    references: list[Reference]
    claims: list[Claim]
    commands: list[str] = Field(description="Install or usage commands shown or spoken, verbatim")


class RepoResearch(BaseModel):
    what_it_does: str
    how_it_works: str
    install: str | None
    runs_locally: Literal["yes", "partially", "no", "unclear"]
    maturity: str = Field(description="One sentence on project maturity from the README and stats")
    limitations: list[str]
    related_projects: list[str]


class ClaimCheck(BaseModel):
    index: int
    status: Verification
    notes: str


class ClaimChecks(BaseModel):
    checks: list[ClaimCheck]


_REEL_SYSTEM = """You analyze saved Instagram Reels for a technical research inventory focused on AI engineering, \
open-source tools, GitHub repositories, Claude/agent skills, MCP servers and models.

Extract every external thing the Reel points at. Pay close attention to the video frames: repository URLs, \
`owner/repo` slugs, package names, skill names and commands often appear only on screen. Read them exactly; \
do not guess a URL that is not shown or said. Use kind "agent_skill" for Claude Code / Agent skills, plugins or \
slash commands, and "mcp_server" for MCP servers, even when they live in a GitHub repo (still give the GitHub URL).
Use "video" for YouTube or other videos the Reel recommends: give the exact title as shown or said, and the channel or \
person in author. Use "article" for blog posts and newsletters, "website" for sites and web apps. For a well-known \
product, company or site you may give its official homepage URL even if it is not shown; never invent deeper links.
Do not list the Reel itself, its creator, or Instagram links as references.

Some saves are photo posts or carousels instead of videos; then the images are the content and there is no transcript.

Choose the category for the Reel's main subject; "resources" is for Reels recommending videos, courses, articles or sites. Claims are what the creator asserts, not your assessment."""


class RefusalError(RuntimeError):
    pass


@cache
def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def _parse(model: str, system: str, content: list[dict] | str, output: type[BaseModel]):
    resp = _client().messages.parse(
        model=model,
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": content}],
        output_format=output,
        output_config={"effort": "low"},
    )
    if resp.stop_reason == "refusal":
        raise RefusalError(f"Model refused: {resp.stop_details}")
    if resp.parsed_output is None:
        raise RuntimeError(f"No parsed output (stop_reason={resp.stop_reason})")
    return resp.parsed_output


def analyze_reel(model: str, *, caption: str, transcript: str, keep_note: str, creator: str,
                 frames: list[Path]) -> ReelAnalysis:
    content: list[dict] = []
    for i, path in enumerate(frames, 1):
        t = frame_time(path)
        content.append({"type": "text", "text": f"Frame at {t}s:" if t is not None else f"Post image {i}:"})
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg",
                       "data": base64.standard_b64encode(path.read_bytes()).decode()},
        })
    content.append({"type": "text", "text": (
        f"Creator: @{creator or 'unknown'}\n\n"
        f"<caption>\n{caption or '(none)'}\n</caption>\n\n"
        f"<transcript>\n{transcript or '(no speech)'}\n</transcript>\n\n"
        f"<keep_note>\n{keep_note or '(none)'}\n</keep_note>\n\n"
        "Analyze this Reel."
    )})
    return _parse(model, _REEL_SYSTEM, content, ReelAnalysis)


def research_repo(model: str, full_name: str, description: str, readme: str) -> RepoResearch:
    system = "You summarize GitHub repositories from their README for a technical research inventory. Be concrete and skeptical."
    prompt = f"Repository: {full_name}\nDescription: {description or '(none)'}\n\n<readme>\n{readme or '(no README)'}\n</readme>"
    return _parse(model, system, prompt, RepoResearch)


def check_claims(model: str, full_name: str, readme: str, claims: list[str]) -> ClaimChecks:
    system = ("You check claims made about a project in social media videos against the project's README. "
              "Use 'unclear' when the README does not say. Notes: one sentence citing what the README says.")
    listed = "\n".join(f"{i}. {c}" for i, c in enumerate(claims))
    prompt = f"Repository: {full_name}\n\n<readme>\n{readme}\n</readme>\n\n<claims>\n{listed}\n</claims>"
    return _parse(model, system, prompt, ClaimChecks)
