# YouTube Transcript, Chapters & AI Markdown Scraper

Extract **multi-language YouTube video transcripts, metadata, timestamped chapter timelines, clickable `youtu.be/<id>?t=<sec>` deep-links, and vector-ready AI/RAG Markdown chunks** at **$3.00 per 1,000 videos** (`+$0.50/1K` timestamped RAG chunks) — using pure async HTTP (`128–256 MB` RAM, **zero headless browser overhead**).

> **Free Tier Calculator**: Apify's **$5.00/mo free Starter credit** processes **1,660+ YouTube videos/month** with multi-language transcripts, chapter timelines, and clickable timestamped RAG chunks (the 1-Click test costs **<$0.01**, zero headless browser).

> **Zero-Config 1-Click Test**: Click **Start** with the default 3Blue1Brown & Andrej Karpathy video URLs to extract full subtitles, timestamped chapters, and semantic RAG/MCP chunks immediately.

## Real Output Sample (Dataset Row + Preview Table)

| Video ID | Video Title | Channel | Duration | Views | Lang | Caption Source | Words | Chapters | RAG Chunks |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `aircAruvnKk` | But what is a neural network? | `3Blue1Brown` | `19:13` | `18,940,000` | `en` | `manual` | `3,142` | `6` | `14` |
| `kCc8FmEb1nY` | Let's build GPT: from scratch, in code | `Andrej Karpathy` | `1:56:20` | `5,820,000` | `en` | `manual` | `19,480` | `12` | `78` |

```json
{
  "videoId": "aircAruvnKk",
  "videoUrl": "https://www.youtube.com/watch?v=aircAruvnKk",
  "title": "But what is a neural network? | Deep learning chapter 1",
  "channelName": "3Blue1Brown",
  "durationSeconds": 1153,
  "durationFormatted": "19:13",
  "viewCount": 18940000,
  "publishDate": "2017-10-05",
  "transcriptLanguage": "en",
  "transcriptSource": "manual",
  "wordCount": 3142,
  "chaptersCount": 6,
  "ragChunksCount": 14,
  "sampleRagChunk": {
    "chunkIndex": 0,
    "chapterTitle": "Introduction & Digit Recognition",
    "startSec": 0,
    "deepLink": "https://youtu.be/aircAruvnKk?t=0",
    "mcpUri": "youtube://aircAruvnKk/chunk/0",
    "markdown": "### [00:00] Introduction & Digit Recognition\nThis is a 3, right? It's sloppily written and rendered at an extremely low resolution of 28x28 pixels..."
  }
}
```

## What It Extracts Per Video
1. **Multi-Language Subtitles & Auto-Caption Fallback**: Resolves manual captions first across your ordered `preferredLanguages` (`en`, `zh-Hans`, `es`, `ja`, etc.) and automatically falls back to YouTube's auto-generated speech-to-text tracks.
2. **Timestamped Chapter Breakdown**: Parses author-defined video chapters (`00:00`, `03:45`, etc.) or synthesizes clean topic windows with direct clickable `https://youtu.be/<id>?t=<sec>` deep-links.
3. **Channel & Engagement Telemetry**: Captures video title, channel name, channel URL, duration in seconds, publish date, view count, keywords, and thumbnail URLs.
4. **Deterministic AI / RAG / MCP Chunks**:
   - Splits transcripts along chapter and sentence boundaries up to `targetChunkChars` (default `1,400` chars).
   - Tags every chunk with `startSec`, `endSec`, `deepLinkUrl`, `estimatedTokens`, deterministic `sha256VectorId`, and an MCP `youtube://<videoId>#t=<startSec>` resource URI.

## Typical Use Cases
- **Video Knowledge Bases & Podcast RAG**: Index hundreds of technical talks, lectures, earnings webcasts, or product tutorials into Pinecone, Qdrant, Weaviate, pgvector, or LlamaIndex with exact timestamp citations.
- **AI Research & Content Repurposing Agents**: Feed clean chapter-segmented Markdown directly into Claude, GPT, Gemini, Cursor, or n8n workflows to generate executive summaries, blog posts, and study notes.
- **Competitor Webinar & Product Launch Monitoring**: Track competitor YouTube channels and trigger alerts whenever specific product keywords appear in spoken transcripts.

## Transparent Pay-Per-Event (PPE) Pricing

| Event | Unit Price | Per 1,000 Units | When Charged |
| --- | --- | --- | --- |
| `video-transcript-extracted` | `$0.003` | `$3.00` | Per YouTube video processed with metadata, chapter timeline & transcript |
| `ai-rag-chapter-chunk` | `$0.0005` | `$0.50` | Per timestamped Markdown RAG vector chunk emitted with SHA-256 ID & MCP URI |

Platform compute is included — zero hidden proxy or browser memory surcharges, and runs strictly honor your Apify `Maximum cost per run` cap.

## Quick Start: API & MCP Agent Integration

### 1. Call via Python (`apify-client`)
```python
from apify_client import ApifyClient

client = ApifyClient("YOUR_APIFY_API_TOKEN")
run = client.actor("ponderable_zeitgeist/youtube-transcript-rag-chapter-extractor").call(run_input={
    "videoUrls": [
        "https://www.youtube.com/watch?v=aircAruvnKk",
        "https://www.youtube.com/watch?v=kCc8FmEb1nY"
    ],
    "preferredLanguages": ["en", "zh-Hans"],
    "targetChunkChars": 1400,
    "includeFullTranscriptText": True
})

for item in client.dataset(run["defaultDatasetId"]).iterate_items():
    print(item["title"], item["ragChunksCount"], "RAG chunks")
```

### 2. Connect directly to Claude Desktop, Cursor, or Windsurf via Apify MCP
```json
{
  "mcpServers": {
    "youtube-transcript-rag": {
      "url": "https://mcp.apify.com/sse?actors=ponderable_zeitgeist/youtube-transcript-rag-chapter-extractor",
      "headers": {
        "Authorization": "Bearer YOUR_APIFY_API_TOKEN"
      }
    }
  }
}
```

### 3. Open-Source 10-in-1 B2B & RAG MCP Server
Also supported out of the box via `apify-b2b-rag-mcp-server` (`extract_youtube_transcript_and_rag_chapters`) for multi-tool AI agent pipelines in LangGraph, CrewAI, n8n, Make, and Zapier.

### 1-Command Claude Code CLI Setup
```bash
claude mcp add --transport sse apify-youtube-transcript-rag-chapter-extractor "https://mcp.apify.com/sse?actors=ponderable_zeitgeist/youtube-transcript-rag-chapter-extractor" --header "Authorization: Bearer YOUR_APIFY_API_TOKEN"
```
