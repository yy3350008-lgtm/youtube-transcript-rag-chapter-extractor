# YouTube Transcript, Chapters & AI RAG Markdown Chunker

Zero-browser **YouTube Video Transcript, Metadata, Timestamped Chapter Parser, and Semantic AI/RAG Markdown Chunker** built for AI Agents, n8n/Make/Zapier automations, NotebookLM/Vector DB ingestion, and content research pipelines.

## Key Capabilities

- **Triple-Engine Caption & Metadata Extraction**: Combines `youtube-transcript-api` multi-language subtitle retrieval, `ytInitialPlayerResponse` caption-track XML parsing, and YouTube oEmbed metadata fallback so batch runs never crash even on videos with disabled subtitles.
- **Chapter-Aligned Semantic RAG Chunks**: Automatically merges noisy 2-second subtitle fragments into coherent ~1,400-character chapter-aligned Markdown blocks with clickable timestamp deep-links (`&t=120s`), deterministic `SHA-256` vector IDs, and Model Context Protocol (`youtube://<videoId>#chunk-<n>`) resource URIs.
- **Multi-Language Auto-Selection**: Prioritizes manual human subtitles over auto-generated ASR captions across your ordered ISO language preferences (`en`, `zh-Hans`, `es`, `ja`, etc.).
- **Agent-Ready Key-Value Outputs**: Emits `YOUTUBE_RAG_BUNDLE.md`, `MCP_VIDEO_CHUNKS.json`, and `BILLING_TELEMETRY.json`.

## Transparent Pay-Per-Event (PPE) Pricing

| Event Name | Trigger Condition | Unit Price (USD) | Price per 1,000 Units |
| :--- | :--- | :---: | :---: |
| `video-transcript-extracted` | Charged per YouTube video extracted with metadata, chapters & transcript | `$0.0030` | `$3.00 / 1,000 videos` |
| `ai-rag-chapter-chunk` | Charged per chapter-aligned timestamped Markdown vector chunk generated | `$0.0005` | `$0.50 / 1,000 chunks` |

Built-in budget protection automatically honors Apify `maxTotalChargeUsd` limits per run.
