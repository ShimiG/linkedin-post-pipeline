# LinkedIn post pipeline: Project FAQ

## Overview

LinkedIn post pipeline (GitHub repository ShimiG/linkedin-post-pipeline) is an automated pipeline that drafts LinkedIn posts for one person and publishes them only after that person approves. It is meant for an individual who wants to post regularly on LinkedIn in English and Hebrew without running a server. Three times a week it picks a topic: a recent AI story from Hacker News, a computing subject from Wikipedia, a technology event from Wikipedia's "On this day" list, a topic the owner queued, or, on request, one of the owner's own GitHub repositories. A language model writes the post in the owner's voice. Rule-based checks then verify it: every number and outlet must appear in the sources, there must be no links, no more than three hashtags and a short first line. The post is translated to Hebrew and given a branded image card, an AI illustration or, for a post about a person, a freely licensed real photo. Each draft becomes a GitHub issue. The owner approves, schedules, rewrites or rejects it by commenting slash commands such as `/approve hebrew` or `/schedule english next`. GitHub issues are the only record. There is no database. The stack is Python 3.12 on GitHub Actions, using the Python standard library for HTTP, PyYAML, Pillow and python-bidi, with pytest for tests.

## Status

LinkedIn post pipeline has no release tags, no GitHub releases, no CHANGELOG and no version number in its package files (`requirements.txt` only pins dependencies). There is no downloadable release and no hosted public service. To run LinkedIn post pipeline, a user sets it up in their own GitHub repository, where it runs as GitHub Actions workflows: a scheduled drafting job (Sunday, Tuesday and Thursday), a review job triggered by issue comments, a scheduled-publishing job and a job that saves writing examples. The README describes a one-time setup of about 20 minutes: create API keys, a LinkedIn app and token, and a profile file, then store them as GitHub secrets. It can also be run locally in dry-run mode, which prints the draft instead of opening an issue. A `Tests` workflow runs the pytest suite on every push that changes code, prompts or config, and on every pull request. `config.yml` in the repository sets `publish_mode: linkedin` (live publishing), and the README says to switch to `simulated` mode while trying it out. Whether it is currently publishing to a live LinkedIn account: not documented.

## External services and integrations

LinkedIn post pipeline contacts the following services. All keys are stored as GitHub secrets, never in the repository.

- GitHub Actions: runs every job. Required.
- GitHub REST API: creates and updates draft issues, labels and comments; commits post images to a separate `post-images` branch and saved writing examples to `examples/`; turns the scheduled-publishing workflow on and off; reads repository descriptions and READMEs for project posts. Required. Private repositories other than its own need the optional `PROJECTS_TOKEN` secret.
- Groq API (hosted model `openai/gpt-oss-120b`): primary model for writing, rewriting, translating and image prompts. Required unless Gemini is used.
- Google Gemini API (`gemini-3.5-flash-lite`): fallback model. Optional.
- LinkedIn API: publishes posts and uploads images (Posts and Images APIs) with a manually generated OAuth token (scopes `openid`, `profile`, `w_member_social`). It looks up the member ID through OpenID Connect unless `LINKEDIN_PERSON_URN` is set. It comments the source link only in the optional `auto` mode, which needs LinkedIn's partner-only Community Management API. Required for live publishing, not used in simulated mode.
- Cloudflare Workers AI (`flux-1-schnell`): AI illustrations. Optional; without it every post gets a locally drawn card.
- Hacker News Algolia search API, and the article pages it links to: news posts. No key.
- Wikipedia, Wikidata and Wikimedia APIs: articles, the "On this day" feed and freely licensed photos of people from Wikimedia Commons. No key.

LinkedIn post pipeline does not use a database, a server, paid services or telemetry. It does not connect to or expose any MCP servers.

## How AI was used in development

LinkedIn post pipeline was built with AI assistance at every stage, under my direction. I started with research, using AI to explore possible approaches and tools. Based on that research I chose the build path and designed a roadmap and phased build plan together with AI. I chose GitHub issues for reviewing posts because they fit my need exactly and I already use GitHub every day; adding another app would have overcomplicated things, and it was a rather small adjustment from the n8n design. Development started only after I approved the plan. Claude Code then generated the code phase by phase, with each phase broken into many small parts so every change stayed small and reviewable. Throughout development I directed the work and tested each change manually. I configured Claude Code to always explain the reasoning behind every change, and I read its full explanation for each one. I never paste API keys, tokens or other secrets into any AI tool, and the code I work on with AI contains no credentials.

## Known limitations

LinkedIn post pipeline has the following limitations, as stated in its README and configuration comments.

- LinkedIn tokens for personal apps last 60 days and cannot be refreshed, so the owner must generate a new one by hand. A reminder issue is opened 10 days before expiry only if the expiry date has been recorded.
- LinkedIn lets only partner apps comment through its API (self-serve apps get a 403 error). By default, the owner pastes the source link as the first comment by hand.
- Scheduled posts go out with the first check after the set time. Checks run every 15 minutes and GitHub may start them late, so a post can be up to about 20 minutes late. If publishing fails at that time, the schedule is cancelled and is not retried.
- While a scheduled post is waiting, the publishing workflow uses about 100 GitHub Actions minutes per day.
- Hacker News search also matches word prefixes ("AI" finds "Airplanes"), so stories are filtered by whole words in the title.
- On a date with no matching technology event, no "On this day" post is made, and the run drafts the next post kind instead.
- Article text is fetched on a best-effort basis and is empty when a page blocks the request or is not HTML.
- The translation script check is specific to Hebrew.
