# Reel Research Inbox

## 1. Overview

Build a system that ingests saved Instagram Reels, extracts their useful content, identifies external technical references such as GitHub repositories, researches those references, and maintains a structured inventory of sources, projects, findings, and follow-up actions.

The system should support both:

1. A one-time backlog import of roughly 100 Instagram Reels currently saved in Google Keep.
2. An ongoing low-friction workflow where new Reels can be shared into an inbox from a phone and automatically processed.

The primary use case is technical research, particularly AI engineering, open-source software, models, agent frameworks, developer tools, GitHub repositories, papers, and related technical projects.

The system should not merely summarize social-media content. Its purpose is to turn low-signal saved content into a durable, deduplicated research knowledge base.

---

# 2. Problem

Instagram Reels are currently being saved manually to Google Keep.

There are approximately 100 existing saved Reels, with more added over time.

Problems with the current workflow:

- Saved Reels are difficult to search systematically.
- Multiple creators may discuss the same project.
- Useful GitHub repositories or URLs may only appear visually in the video rather than in the caption.
- Interesting content is saved but rarely converted into actionable research.
- Social-media claims need independent verification.
- There is no structured way to track whether a project has been researched, tested, ignored, or added to another research workflow.
- There is no clean way to feed useful discoveries into the existing AI Engineering Brief workflow.

The system should solve these problems without requiring significant manual work for each Reel.

---

# 3. Goals

## Primary goals

The system must:

- Accept Instagram Reel URLs.
- Maintain a persistent processing queue.
- Download or otherwise obtain the Reel video when possible.
- Extract Reel metadata.
- Extract captions and available Instagram transcripts.
- Extract audio from the video.
- Transcribe spoken content.
- Analyze representative video frames.
- Detect references shown visually or spoken aloud.
- Identify GitHub repositories, websites, model names, tools, papers, companies, people, commands, package names, and other relevant entities.
- Resolve those references to canonical URLs/entities.
- Research identified GitHub repositories and external websites.
- Deduplicate projects mentioned across multiple Reels.
- Store sources separately from entities/projects.
- Maintain suggested follow-up actions.
- Expose a human-readable inventory.
- Support adding selected discoveries into the AI Engineering Brief pipeline.

---

# 4. Non-goals

The initial version does not need to:

- Act as a general-purpose Instagram client.
- Replicate Instagram feeds.
- Automatically interact with, like, comment on, or follow Instagram content.
- Permanently archive every Reel video.
- Build a polished consumer-facing application.
- Support every social-media platform.
- Automatically execute arbitrary code found in repositories.
- Automatically trust claims made by Reel creators.
- Automatically install or run every discovered project.

These could be added later.

---

# 5. Core Conceptual Model

Keep three concepts separate:

## Source

A piece of content that mentions something.

Examples:

- Instagram Reel
- Blog post
- YouTube video
- Hacker News discussion
- Paper
- Tweet / post

For V1, Instagram Reels are the primary source type.

A source may reference multiple entities.

---

## Entity

A technical thing being discussed.

Examples:

- GitHub repository
- AI model
- software library
- SaaS product
- company
- paper
- framework
- developer tool

Multiple sources can reference the same entity.

Example:

```text
Source: Reel from @creator_a
Source: Reel from @creator_b
Source: Reel from @creator_c
                   │
                   ▼
Entity: github.com/foo/bar
```

The entity should only exist once.

---

## Action

Something worth doing as a result of research.

Examples:

- Test locally
- Install on MacBook
- Benchmark against another model
- Compare with competing framework
- Read a paper
- Add to AI Engineering Brief
- Watch repository
- Revisit later
- Ignore
- Investigate enterprise use case

Actions belong primarily to entities, though they may occasionally be attached to sources.

---

# 6. Desired User Workflow

## Existing backlog

Current state:

```text
Google Keep
   ↓
~100 saved Instagram Reel URLs
```

One-time migration:

```text
Google Keep export
      ↓
Extract Reel URLs
      ↓
Create source records
      ↓
Processing queue
```

Google Takeout should be considered for extracting the existing Keep notes.

The migration process should be idempotent so rerunning it does not create duplicate Reel records.

---

## Ongoing capture

The desired future workflow is:

```text
Instagram
   ↓
Share
   ↓
Reel Research Inbox
```

The capture interaction should require as few taps as practical.

Preferred architecture:

```text
Phone share sheet
      ↓
HTTP endpoint
      ↓
POST /reels
      ↓
Queue
```

Initial endpoint payload:

```json
{
  "url": "https://www.instagram.com/reel/...",
  "source": "android_share",
  "notes": null
}
```

Potential Android implementation options:

- Tasker
- Shortcut/share-target application
- Minimal custom Android share receiver
- Another simple automation utility

Do not make the phone client complex.

Its main job is to send the URL.

---

# 7. High-Level Architecture

```text
                      ┌─────────────────────┐
                      │ Instagram Share     │
                      │ Google Keep Import  │
                      └──────────┬──────────┘
                                 │
                                 ▼
                      ┌─────────────────────┐
                      │ Ingestion API       │
                      │ POST /reels         │
                      └──────────┬──────────┘
                                 │
                                 ▼
                      ┌─────────────────────┐
                      │ Processing Queue    │
                      └──────────┬──────────┘
                                 │
                                 ▼
                ┌────────────────────────────────┐
                │ Reel Acquisition              │
                │ Apify primary                 │
                │ yt-dlp / local fallback       │
                └───────────────┬────────────────┘
                                │
           ┌────────────────────┼────────────────────┐
           ▼                    ▼                    ▼
      Metadata             Audio Path           Video Path
           │                    │                    │
           │                 ffmpeg               ffmpeg
           │                    │                    │
           │                Whisper         representative frames
           │                    │                    │
           └────────────────────┼────────────────────┘
                                ▼
                      ┌─────────────────────┐
                      │ Content Analysis    │
                      │ LLM + Vision        │
                      └──────────┬──────────┘
                                 │
                                 ▼
                      ┌─────────────────────┐
                      │ Entity Resolution   │
                      └──────────┬──────────┘
                                 │
               ┌─────────────────┴──────────────────┐
               ▼                                    ▼
       GitHub Research                        Web Research
               │                                    │
               └─────────────────┬──────────────────┘
                                 ▼
                      ┌─────────────────────┐
                      │ Knowledge Store     │
                      │ Sources             │
                      │ Entities            │
                      │ Mentions            │
                      │ Actions             │
                      └──────────┬──────────┘
                                 │
                     ┌───────────┴────────────┐
                     ▼                        ▼
               Human inventory        AI Engineering Brief
```

---

# 8. Reel Acquisition

## Primary approach

Use a hosted Instagram scraping service, initially Apify.

Reasons:

- easier API integration
- fewer Instagram anti-scraping maintenance problems
- batch processing
- can expose metadata
- may provide captions
- may provide transcript
- may provide video URL or downloaded media
- appropriate for a backlog of roughly 100 Reels

The acquisition layer must be abstracted behind an interface so providers can be replaced.

Example:

```python
class ReelProvider:
    def fetch(self, url: str) -> ReelArtifact:
        ...
```

Potential implementations:

```text
ApifyReelProvider
YtDlpReelProvider
ManualUploadProvider
```

---

# 9. Local Acquisition Fallback

Support `yt-dlp` as a fallback for accessible public Reels.

Do not make system correctness depend entirely on `yt-dlp`, since Instagram access can change over time.

Potential fallback order:

```text
1. Hosted provider / Apify
2. yt-dlp
3. authenticated/manual fallback
4. mark source as acquisition_failed
```

Failures should never block other queued items.

---

# 10. Media Processing

## Video

Prefer obtaining the original MP4.

The system does not need to permanently retain every MP4 after successful processing.

Default behavior:

```text
download
   ↓
process
   ↓
extract artifacts
   ↓
optionally delete MP4
```

Configurable retention may be added later.

---

## Audio extraction

Use `ffmpeg`.

Example:

```bash
ffmpeg \
  -i reel.mp4 \
  -vn \
  -ac 1 \
  -ar 16000 \
  reel.wav
```

Output:

- mono
- 16 kHz
- WAV

This is suitable for Whisper-style ASR.

---

# 11. Speech Recognition

Run Whisper or a compatible speech-to-text model.

The system should preserve both:

```text
provider_transcript
local_transcript
```

if both exist.

Do not automatically assume the Instagram/provider transcript is correct.

Possible fields:

```json
{
  "instagram_transcript": "...",
  "local_transcript": "...",
  "transcript_language": "en",
  "transcript_confidence": null
}
```

Prefer local transcription for important research when practical.

---

# 12. Frame Analysis

Audio transcription alone is insufficient.

Technical Reels frequently display:

- GitHub repository URLs
- command-line snippets
- package names
- model names
- terminal output
- diagrams
- browser URLs
- article titles
- benchmark charts

without saying them aloud.

Therefore video frame analysis is required.

---

# 13. Frame Extraction

Basic first implementation:

```bash
ffmpeg \
  -i reel.mp4 \
  -vf "fps=1/2" \
  frames/frame_%04d.jpg
```

This samples one frame every two seconds.

This is acceptable for V1.

Later optimization:

- scene-change detection
- perceptual deduplication
- keyframe selection
- OCR-assisted selection

Avoid submitting dozens of visually identical frames to a vision model.

---

# 14. Multimodal Analysis

Feed the following into the analysis model:

- caption
- provider transcript
- local transcript
- representative frames
- Reel metadata

The model should produce structured JSON.

Example:

```json
{
  "summary": "Creator demonstrates a local coding-agent framework.",
  "claims": [
    "Framework can run coding agents locally",
    "Supports multiple model providers"
  ],
  "references": [
    {
      "type": "github_repository",
      "raw_text": "foo/bar",
      "candidate_url": "https://github.com/foo/bar",
      "source": "video_frame"
    },
    {
      "type": "package",
      "raw_text": "foo-agent",
      "source": "video_frame"
    }
  ],
  "topics": [
    "coding_agents",
    "local_inference"
  ]
}
```

---

# 15. Reference Types

At minimum support:

```text
github_repository
website
model
paper
library
package
company
person
framework
command
product
unknown
```

Additional types can be introduced later.

---

# 16. Entity Resolution

Extracted references are candidates, not canonical entities.

Example:

```text
"OpenHands"
"All Hands AI OpenHands"
"github.com/All-Hands-AI/OpenHands"
```

should resolve to the same entity.

Resolution process:

```text
raw reference
      ↓
normalize
      ↓
search / resolve canonical URL
      ↓
compare with existing entities
      ↓
reuse or create entity
```

For GitHub, canonical key should generally be:

```text
github:{owner}/{repo}
```

Example:

```text
github:All-Hands-AI/OpenHands
```

This makes deduplication straightforward.

---

# 17. Source-to-Entity Mentions

Do not duplicate an entity just because multiple Reels mention it.

Create a join record.

Example:

```text
source_entity_mentions
```

Fields might include:

```text
id
source_id
entity_id
mention_type
raw_reference
confidence
timestamp_in_video
evidence
created_at
```

This permits:

```text
Entity: FooAgent

Mentioned by:
- Reel A
- Reel B
- Reel C

mention_count = 3
```

Mention frequency is useful metadata but must not be interpreted automatically as project quality.

---

# 18. GitHub Research

GitHub is a first-class entity type.

For each discovered repository, collect as much of the following as reasonable:

- canonical owner/repo
- description
- README summary
- primary language
- license
- stars
- forks
- open issues
- creation date
- latest update
- latest release
- release cadence
- recent commits
- main contributors / maintainers where useful
- installation method
- dependencies
- architecture
- model/provider compatibility
- self-hosting support
- local execution support
- hardware requirements if documented
- issue activity
- project maturity
- notable limitations
- competitors / related repos
- overlap with previously known entities

Avoid reducing this to popularity metrics.

The research system should answer:

> What does this project actually do, how does it work, and is the Reel's characterization accurate?

---

# 19. Claim Verification

Maintain a distinction between:

```text
creator claim
```

and:

```text
research finding
```

Example:

```json
{
  "claim": "Runs fully locally",
  "claim_source": "instagram_reel",
  "verification_status": "partially_supported",
  "finding": "Core runtime can run locally but default examples use hosted APIs."
}
```

Useful statuses:

```text
unverified
supported
partially_supported
contradicted
unclear
not_tested
```

---

# 20. Human-Readable Entity Summary

Each important entity should eventually have a synthesized record resembling:

```text
Project: FooAgent

Category:
Coding agent framework

Canonical URL:
https://github.com/foo/bar

What it does:
...

How it works:
...

Why people are discussing it:
...

Claims from saved Reels:
...

What the project actually supports:
...

Maturity:
...

Activity:
...

Local/self-hosting:
...

Relevant competitors:
...

Why it may matter:
...

Follow-up:
- Test locally
- Compare against OpenHands
```

---

# 21. Actions

Support explicit follow-up actions.

Initial action types:

```text
test_locally
benchmark
compare
read
watch_repo
add_to_brief
investigate
revisit
ignore
archive
```

Suggested schema:

```text
id
entity_id
source_id nullable
action_type
title
description
priority
status
created_at
updated_at
completed_at
```

Action statuses:

```text
open
in_progress
done
dismissed
```

Priority:

```text
low
medium
high
```

Do not require actions to be generated for every entity.

---

# 22. AI Engineering Brief Integration

Entities should include fields enabling them to become candidates for the existing AI Engineering Brief research workflow.

Suggested fields:

```text
brief_candidate
brief_status
brief_topics
brief_notes
```

Potential topics:

```text
open_source_models
local_inference
quantization
distillation
coding_agents
verifiable_agent_development
agent_frameworks
enterprise_ai
developer_tools
model_serving
post_training
```

A weekly process could query:

```text
brief_candidate = true
AND brief_status = "unreviewed"
```

and surface the best candidates for deeper coverage.

---

# 23. Storage

For V1, use a real database as the canonical backend.

Recommended:

```text
SQLite
```

for a single-machine prototype.

Design schema so PostgreSQL can replace SQLite later.

Google Sheets may be used as a human-readable view or export, but it should not become the authoritative relational data store once relationships become non-trivial.

---

# 24. Suggested Database Schema

## sources

```text
id
source_type
canonical_url
original_url
creator_handle
caption
posted_at
added_at
processing_status
provider
provider_metadata_json
instagram_transcript
local_transcript
summary
language
error
created_at
updated_at
```

---

## entities

```text
id
entity_type
canonical_key
name
canonical_url
description
research_summary
metadata_json
first_seen_at
last_seen_at
mention_count
created_at
updated_at
```

---

## source_entity_mentions

```text
id
source_id
entity_id
raw_reference
evidence_type
evidence_text
video_timestamp
confidence
created_at
```

---

## claims

```text
id
source_id
entity_id nullable
claim_text
verification_status
verification_notes
created_at
updated_at
```

---

## actions

```text
id
entity_id nullable
source_id nullable
action_type
title
description
priority
status
created_at
updated_at
completed_at
```

---

## artifacts

Tracks local processing artifacts.

```text
id
source_id
artifact_type
path
hash
metadata_json
created_at
```

Examples:

```text
video
audio
frame
transcript
provider_json
```

---

## tags

```text
id
name
```

---

## entity_tags

```text
entity_id
tag_id
```

---

# 25. Processing Status

Use explicit states.

Suggested source pipeline:

```text
new
queued
acquiring
acquired
media_processing
transcribing
frame_analysis
extracting_entities
research_pending
researching
completed
failed
```

Avoid one generic Boolean such as `processed`.

Each processing stage should be retryable.

---

# 26. Job Queue

The system should process backlog items asynchronously.

For a local V1 implementation, a heavyweight queue is unnecessary.

Possible implementation:

```text
SQLite-backed jobs table
```

or:

```text
Redis + RQ
```

SQLite is probably sufficient initially.

Each worker should claim one job at a time.

Example job types:

```text
acquire_reel
extract_audio
transcribe_audio
extract_frames
analyze_content
resolve_entities
research_github
research_web
generate_actions
```

Jobs should be:

- idempotent
- retryable
- independently failure-tolerant

---

# 27. File Layout

Suggested:

```text
data/
  reels/
    <source-id>/
      source.json
      reel.mp4
      audio.wav
      transcript.txt
      frames/
        0001.jpg
        0002.jpg
      analysis.json
```

Do not rely on the filesystem as the primary database.

---

# 28. Media Retention

Default policy:

After successful processing:

Keep:

- metadata
- transcripts
- analysis JSON
- selected representative frames
- hashes
- URLs

Delete:

- original MP4
- intermediate audio

unless:

```text
KEEP_MEDIA=true
```

This prevents creation of a large social-media archive.

---

# 29. API

Initial API endpoints:

## Submit Reel

```http
POST /api/reels
```

Body:

```json
{
  "url": "https://www.instagram.com/reel/...",
  "notes": null
}
```

Response:

```json
{
  "source_id": "...",
  "status": "queued"
}
```

---

## Get source

```http
GET /api/sources/{id}
```

---

## List sources

```http
GET /api/sources
```

Filters:

```text
status
creator
tag
date
entity
```

---

## List entities

```http
GET /api/entities
```

Filters:

```text
type
tag
mention_count
brief_candidate
```

---

## Get entity

```http
GET /api/entities/{id}
```

Should include:

- entity information
- research
- source mentions
- claims
- actions

---

## Actions

```http
POST /api/actions
PATCH /api/actions/{id}
GET /api/actions
```

---

# 30. User Interface

V1 does not need a sophisticated frontend.

Start with a simple local web UI.

Primary views:

## Inbox

```text
New
Processing
Failed
Completed
```

---

## Sources

Table:

```text
Added
Creator
Summary
Entities
Status
```

---

## Entities

Table:

```text
Entity
Type
Mentions
Last Seen
Research Status
Actions
Brief Candidate
```

---

## Entity detail

Show:

```text
Project summary
Canonical links
Research findings
Sources mentioning it
Claims
Suggested actions
Tags
```

---

## Actions

Simple task list.

---

# 31. Google Sheets / Drive

Google Sheets may be used as an export or lightweight human-readable inventory.

Example columns:

```text
Entity
Type
Canonical URL
Category
Summary
Mentions
First Seen
Last Seen
Research Status
Brief Candidate
Follow-up
```

Do not attempt to represent all relationships in a single flat spreadsheet.

The database should remain canonical.

---

# 32. Google Keep Migration

Need a one-time migration utility.

Preferred flow:

```text
Google Takeout export
      ↓
parse Keep export
      ↓
find instagram.com/reel URLs
      ↓
normalize URLs
      ↓
deduplicate
      ↓
POST into ingestion pipeline
```

The importer should support dry-run mode:

```bash
reel-inbox import-keep takeout.zip --dry-run
```

Output:

```text
Keep notes scanned: 87
Instagram URLs found: 112
Unique Reel URLs: 103
Existing URLs: 4
New imports: 99
```

Then:

```bash
reel-inbox import-keep takeout.zip
```

---

# 33. URL Normalization

Normalize URLs before deduplication.

For Instagram:

Strip:

- tracking query parameters
- share parameters
- fragments
- trailing irrelevant components

Canonical format:

```text
https://www.instagram.com/reel/<SHORTCODE>/
```

Use Reel shortcode as a unique external identifier where possible.

---

# 34. Deduplication

Deduplicate at multiple levels.

## Source deduplication

Same Reel URL / shortcode.

---

## Entity deduplication

Canonical external IDs.

For GitHub:

```text
owner/repository
```

case-normalized appropriately.

---

## Frame deduplication

Use perceptual image hashing or similar when optimizing frame processing.

---

# 35. GitHub Research Integration

GitHub research should eventually be implemented through GitHub API access rather than generic HTML scraping whenever practical.

Create a provider abstraction:

```python
class GitHubResearchProvider:
    def inspect_repo(self, owner: str, repo: str) -> RepoResearch:
        ...
```

Research may involve:

- repository metadata
- README
- file tree
- releases
- recent commits
- issues
- language distribution
- license

Do not download entire repositories unless necessary.

---

# 36. External Web Research

For non-GitHub URLs:

- fetch page
- identify page type
- extract useful text
- summarize
- associate with entity
- identify additional references

Prevent uncontrolled recursive crawling.

Suggested maximum reference depth:

```text
1 or 2
```

unless manually requested.

---

# 37. LLM Output Requirements

All machine-analysis stages should use structured outputs.

Avoid writing important system state based on free-form prose parsing.

Example schemas:

```text
ReelAnalysis
EntityCandidate
ClaimCandidate
ActionCandidate
RepoResearch
```

Validate responses before persistence.

---

# 38. Safety Around Code

Researching a repository must not automatically execute its code.

Separate:

```text
research
```

from:

```text
testing
```

If an action recommends testing a repository, that should create a separate explicit task.

Eventually, tests should occur inside an isolated environment/container.

---

# 39. Observability

Log every processing job.

At minimum:

```text
source_id
job_type
started_at
completed_at
status
error
attempt
duration
```

Provide a simple failure dashboard or CLI.

Example:

```bash
reel-inbox failures
```

Output:

```text
SOURCE       STAGE           ERROR
abc123       acquire_reel    login_required
def456       transcript      ffmpeg_failure
ghi789       research        github_not_found
```

---

# 40. Configuration

Use environment variables or a config file.

Example:

```text
DATABASE_URL=
APIFY_TOKEN=
OPENAI_API_KEY=
GITHUB_TOKEN=

KEEP_MEDIA=false
FRAME_INTERVAL_SECONDS=2
MAX_FRAMES=20
MAX_JOB_RETRIES=3
```

Provider selection:

```text
REEL_PROVIDER=apify
TRANSCRIPTION_PROVIDER=local_whisper
VISION_PROVIDER=openai
RESEARCH_PROVIDER=openai
```

Avoid hard-coding model/provider names throughout the application.

---

# 41. Suggested Technology Stack

For the initial implementation:

```text
Python 3.12+
FastAPI
SQLite
SQLAlchemy
Pydantic
ffmpeg
yt-dlp
Whisper / faster-whisper
Apify API
GitHub API
OpenAI API
```

Optional:

```text
Jinja / HTMX
```

for a simple UI.

Avoid React or a large frontend stack unless complexity warrants it.

---

# 42. Suggested Repository Structure

```text
reel-research/
  README.md
  pyproject.toml
  .env.example

  src/
    reel_research/
      api/
        app.py
        routes/
          sources.py
          entities.py
          actions.py

      db/
        models.py
        migrations/

      ingestion/
        service.py
        normalize.py
        keep_import.py

      providers/
        reels/
          base.py
          apify.py
          ytdlp.py

        transcription/
          base.py
          whisper.py

        github/
          base.py
          github_api.py

        llm/
          analysis.py
          research.py

      media/
        ffmpeg.py
        frames.py

      analysis/
        reel_analysis.py
        entity_resolution.py
        claims.py
        actions.py

      research/
        github.py
        web.py

      jobs/
        queue.py
        worker.py

      cli/
        main.py

  tests/
    unit/
    integration/

  data/
    .gitkeep
```

---

# 43. CLI

Include a useful CLI from the start.

Examples:

```bash
reel-inbox add https://instagram.com/reel/ABC/
```

```bash
reel-inbox import-keep takeout.zip
```

```bash
reel-inbox worker
```

```bash
reel-inbox retry SOURCE_ID
```

```bash
reel-inbox research ENTITY_ID
```

```bash
reel-inbox entities --tag coding-agents
```

```bash
reel-inbox export-sheet
```

---

# 44. V1 Processing Algorithm

For each submitted Reel:

```text
1. Normalize URL.
2. Check whether source already exists.
3. Create source record.
4. Acquire Reel metadata/media.
5. Save provider metadata.
6. Extract caption/transcript if provided.
7. Download MP4 if available.
8. Extract audio.
9. Run speech-to-text.
10. Extract representative frames.
11. Analyze caption + transcripts + frames.
12. Generate candidate entities.
13. Resolve entities.
14. Create source-to-entity mention records.
15. Extract Reel claims.
16. Research GitHub entities.
17. Research relevant external URLs.
18. Generate entity research summary.
19. Suggest follow-up actions.
20. Determine whether entity is a Brief candidate.
21. Mark source completed.
22. Apply media-retention policy.
```

---

# 45. V1 Acceptance Criteria

The first useful version should demonstrate the full pipeline on at least 10 real saved Reels.

It is complete enough to use when:

- A Reel URL can be submitted through an API or CLI.
- Duplicate Reel submissions do not create duplicates.
- The Reel can be acquired from at least one provider.
- Audio is extracted.
- Speech is transcribed.
- Representative frames are extracted.
- GitHub URLs shown visually can be identified in at least some test cases.
- Spoken project names can be extracted.
- GitHub repositories are resolved to canonical repositories.
- Multiple Reels referencing one repository resolve to one entity.
- Repository research is generated.
- Reel claims are stored separately from research findings.
- Follow-up actions can be generated.
- The processing state is visible.
- Failed jobs can be retried.
- Existing Google Keep Reel URLs can be imported in bulk.
- Data can be browsed through a simple UI or CLI.

---

# 46. Suggested Implementation Phases

## Phase 1 — Foundation

Implement:

- project scaffolding
- SQLite database
- models
- ingestion API
- URL normalization
- queue
- CLI
- source state machine

Goal:

```text
URL → persistent queued source
```

---

## Phase 2 — Reel Acquisition

Implement:

- Apify provider
- yt-dlp fallback
- metadata persistence
- media download
- retry handling

Goal:

```text
URL → metadata + MP4
```

---

## Phase 3 — Media Intelligence

Implement:

- ffmpeg integration
- audio extraction
- Whisper transcription
- frame extraction
- frame deduplication if needed

Goal:

```text
MP4 → transcript + representative frames
```

---

## Phase 4 — LLM Analysis

Implement:

- structured ReelAnalysis schema
- multimodal analysis
- entity candidate extraction
- claim extraction
- tags

Goal:

```text
Reel → structured understanding
```

---

## Phase 5 — Entity Resolution

Implement:

- canonical entity keys
- GitHub repository resolution
- source/entity join table
- duplicate prevention

Goal:

```text
many Reels → one canonical project
```

---

## Phase 6 — Research

Implement:

- GitHub API integration
- README/file/release/issue inspection
- research summary
- claim verification
- external website research

Goal:

```text
social-media mention → independently researched entity
```

---

## Phase 7 — Actions and Briefing

Implement:

- Action model
- suggested follow-ups
- Brief candidate classification
- topic tags

Goal:

```text
research → useful next step
```

---

## Phase 8 — Backlog Migration

Implement:

- Google Takeout / Keep parser
- Reel URL extraction
- dry run
- duplicate handling
- bulk queueing

Goal:

```text
~100 saved Reels → processing pipeline
```

---

## Phase 9 — Mobile Capture

Implement or configure:

```text
Instagram → Android Share → POST /api/reels
```

Keep this intentionally lightweight.

---

# 47. Important Design Principles

## Source content is not ground truth

A Reel is a discovery mechanism.

Research should independently inspect referenced projects.

---

## Preserve provenance

Every extracted claim or reference should retain enough information to answer:

> Where did this come from?

---

## Deduplicate aggressively

The unit of research is the entity, not the Reel.

---

## Keep processing restartable

A failure in transcription or acquisition must not corrupt the source record.

---

## Prefer structured data

Use typed schemas and JSON outputs rather than parsing generated prose.

---

## Avoid premature infrastructure

This begins with roughly 100 Reels.

SQLite, Python, FastAPI, and simple workers are sufficient.

Do not introduce Kubernetes, distributed queues, or a complex frontend.

---

## Build provider abstractions

Instagram scraping, transcription, LLMs, and research providers may change.

Keep them replaceable.

---

# 48. First Codex Task

Begin with Phase 1.

Create a Python repository implementing:

1. FastAPI application.
2. SQLAlchemy + SQLite database.
3. Pydantic schemas.
4. `Source`, `Entity`, `SourceEntityMention`, `Claim`, `Action`, and `Job` database models.
5. Instagram Reel URL normalization.
6. `POST /api/reels`.
7. `GET /api/sources`.
8. `GET /api/sources/{id}`.
9. A simple SQLite-backed job queue.
10. CLI commands:

```text
reel-inbox add
reel-inbox worker
reel-inbox sources
```

11. Unit tests for URL normalization and duplicate ingestion.
12. `.env.example`.
13. README with local setup instructions.

Do not implement Instagram scraping, Whisper, or LLM integration during this first task.

The goal of Phase 1 is to establish a clean, testable backbone into which those capabilities can subsequently plug.

---

# 49. Future Possibilities

Potential later extensions:

- YouTube Shorts
- TikTok
- X/Twitter videos
- browser extension
- automatic GitHub watchlists
- repository-change notifications
- semantic search over research
- embeddings
- weekly research digest
- automatic comparison pages
- local testing sandbox
- benchmark runner
- knowledge graph visualization
- direct integration with AI Engineering Brief generation
- ChatGPT-connected interface for querying the inventory

These should not complicate the initial implementation.

---

# 50. Product Success Definition

The system succeeds when saving an interesting technical Reel becomes effectively equivalent to saying:

> Research this for me and remember what matters.

The user should be able to save a Reel in seconds and later find a durable record containing:

- what the Reel claimed
- what project it referenced
- what that project actually does
- how active/mature it is
- where else it has appeared
- whether it is relevant
- what to do next

The result should be a research system, not merely a Reel archive.