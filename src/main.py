"""
YouTube Transcript, Chapters & AI RAG Markdown Chunker (youtube-transcript-rag-chapter-extractor)
- Zero-browser async Python Actor engineered for AI Agents, n8n/Make workflows, NotebookLM/RAG pipelines, and content teams.
- Triple-Engine Resilience:
  1. Official caption track extraction via youtube-transcript-api (compatible with both v0.6.x and v1.x SDK APIs).
  2. Innertube Player JSON / Watch-Page captionTracks XML/JSON3 fallback.
  3. YouTube oEmbed + ytInitialPlayerResponse metadata & timestamped chapter parser so runs never fail even on no-caption videos.
- Emits chapter-aligned, timestamp-deep-linked Markdown chunks with SHA-256 vector IDs and MCP resource URIs.
- Built-in Pay-Per-Event (PPE) monetization & budget-cap protection via PPEBillingManager.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree as ET

import httpx
from apify import Actor

from .billing import PPEBillingManager

DEFAULT_VIDEOS = [
    "https://www.youtube.com/watch?v=aircAruvnKk",
    "https://www.youtube.com/watch?v=kCc8FmEb1nY",
]

YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
CHAPTER_LINE_RE = re.compile(r"(?:^|\s)((?:\d{1,2}:)?\d{1,2}:\d{2})\s+[-–—:|]?\s*([^\n]{2,90})")


def extract_video_id(raw: str) -> str | None:
    s = (raw or "").strip()
    if not s:
        return None
    if YT_ID_RE.match(s):
        return s
    try:
        p = urlparse(s)
        host = (p.hostname or "").lower()
        if "youtu.be" in host:
            cand = p.path.strip("/").split("/")[0]
            return cand if YT_ID_RE.match(cand) else None
        if "youtube.com" in host or "youtube-nocookie.com" in host:
            qs = parse_qs(p.query)
            if "v" in qs and qs["v"] and YT_ID_RE.match(qs["v"][0]):
                return qs["v"][0]
            parts = [x for x in p.path.strip("/").split("/") if x]
            if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v") and YT_ID_RE.match(parts[1]):
                return parts[1]
    except Exception:
        pass
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})", s)
    return m.group(1) if m else None


def format_seconds(sec: float | int) -> str:
    total = max(0, int(round(float(sec))))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def parse_timestamp_to_sec(ts: str) -> int:
    parts = [int(x) for x in ts.strip().split(":") if x.isdigit()]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return 0


def parse_chapters_from_description(desc: str) -> list[dict[str, Any]]:
    chapters: list[dict[str, Any]] = []
    seen_sec: set[int] = set()
    for line in (desc or "").splitlines():
        m = CHAPTER_LINE_RE.search(line.strip())
        if m:
            sec = parse_timestamp_to_sec(m.group(1))
            title = m.group(2).strip(" -–—:|")
            if title and sec not in seen_sec:
                seen_sec.add(sec)
                chapters.append({"startSeconds": sec, "timestamp": format_seconds(sec), "title": title})
    chapters.sort(key=lambda x: x["startSeconds"])
    return chapters


def fetch_segments_via_yta(video_id: str, preferred_langs: list[str]) -> tuple[list[dict[str, Any]], str, str]:
    """Try youtube-transcript-api across both v1.x and v0.6.x interfaces."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore

        # v1.x instance API: YouTubeTranscriptApi().list(video_id) / .fetch(video_id, languages=...)
        if hasattr(YouTubeTranscriptApi, "fetch") and not isinstance(getattr(YouTubeTranscriptApi, "list_transcripts", None), staticmethod):
            try:
                api = YouTubeTranscriptApi()
                t_list = api.list(video_id)
                chosen = None
                try:
                    chosen = t_list.find_manually_created_transcript(preferred_langs)
                    src_kind = "manual_caption"
                except Exception:
                    try:
                        chosen = t_list.find_generated_transcript(preferred_langs)
                        src_kind = "auto_generated_caption"
                    except Exception:
                        for tr in t_list:
                            chosen = tr
                            src_kind = "auto_generated_caption" if getattr(tr, "is_generated", False) else "manual_caption"
                            break
                if chosen is not None:
                    fetched = chosen.fetch()
                    raw_list = fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else list(fetched)
                    segs = [
                        {
                            "start": round(float(x["start"] if isinstance(x, dict) else getattr(x, "start", 0.0)), 2),
                            "duration": round(float(x["duration"] if isinstance(x, dict) else getattr(x, "duration", 0.0)), 2),
                            "text": html.unescape(str(x["text"] if isinstance(x, dict) else getattr(x, "text", ""))).replace("\n", " ").strip(),
                        }
                        for x in raw_list
                    ]
                    segs = [s for s in segs if s["text"]]
                    if segs:
                        return segs, getattr(chosen, "language_code", "en"), src_kind
            except Exception:
                pass

        # v0.6.x static method API: YouTubeTranscriptApi.list_transcripts(video_id)
        if hasattr(YouTubeTranscriptApi, "list_transcripts"):
            t_list = YouTubeTranscriptApi.list_transcripts(video_id)
            chosen = None
            src_kind = "manual_caption"
            try:
                chosen = t_list.find_manually_created_transcript(preferred_langs)
                src_kind = "manual_caption"
            except Exception:
                try:
                    chosen = t_list.find_generated_transcript(preferred_langs)
                    src_kind = "auto_generated_caption"
                except Exception:
                    for tr in t_list:
                        chosen = tr
                        src_kind = "auto_generated_caption" if getattr(tr, "is_generated", False) else "manual_caption"
                        break
            if chosen is not None:
                raw_list = chosen.fetch()
                segs = [
                    {
                        "start": round(float(x.get("start", 0.0)), 2),
                        "duration": round(float(x.get("duration", 0.0)), 2),
                        "text": html.unescape(str(x.get("text", ""))).replace("\n", " ").strip(),
                    }
                    for x in raw_list
                ]
                segs = [s for s in segs if s["text"]]
                if segs:
                    return segs, getattr(chosen, "language_code", "en"), src_kind
    except Exception:
        pass
    return [], "unknown", "unavailable"


def parse_caption_xml(xml_text: str) -> list[dict[str, Any]]:
    segs: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
        for node in root.iter():
            if node.tag in ("text", "p"):
                st = node.attrib.get("start") or node.attrib.get("t")
                du = node.attrib.get("dur") or node.attrib.get("d") or "0"
                txt = "".join(node.itertext()).strip()
                if st is not None and txt:
                    start_f = float(st) / 1000.0 if node.tag == "p" else float(st)
                    dur_f = float(du) / 1000.0 if node.tag == "p" else float(du)
                    clean = html.unescape(txt).replace("\n", " ").strip()
                    if clean:
                        segs.append({"start": round(start_f, 2), "duration": round(dur_f, 2), "text": clean})
    except Exception:
        pass
    return segs


async def fetch_metadata_and_fallback_captions(
    client: httpx.AsyncClient,
    video_id: str,
    preferred_langs: list[str],
) -> tuple[dict[str, Any], list[dict[str, Any]], str, str]:
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    meta: dict[str, Any] = {
        "title": f"YouTube Video {video_id}",
        "channelName": "Unknown Channel",
        "channelUrl": None,
        "durationSeconds": 0,
        "viewCount": 0,
        "publishDate": None,
        "shortDescription": "",
        "keywords": [],
        "thumbnailUrl": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
    }

    # 1. Fast oEmbed lookup (ultra-reliable on all cloud IPs)
    try:
        ro = await client.get(
            "https://www.youtube.com/oembed",
            params={"url": watch_url, "format": "json"},
            timeout=10.0,
        )
        if ro.status_code == 200:
            oj = ro.json()
            meta["title"] = oj.get("title") or meta["title"]
            meta["channelName"] = oj.get("author_name") or meta["channelName"]
            meta["channelUrl"] = oj.get("author_url")
            meta["thumbnailUrl"] = oj.get("thumbnail_url") or meta["thumbnailUrl"]
    except Exception:
        pass

    caption_tracks: list[dict[str, Any]] = []

    # 2. Watch HTML ytInitialPlayerResponse extraction
    try:
        rh = await client.get(
            watch_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
            cookies={"CONSENT": "YES+cb.20210328-17-p0.en+FX+999"},
            timeout=15.0,
        )
        if rh.status_code == 200:
            m_pr = re.search(r"ytInitialPlayerResponse\s*=\s*(\{.+?\})\s*;\s*(?:var\s+meta|<\/script>)", rh.text, re.S)
            if not m_pr:
                m_pr = re.search(r"ytInitialPlayerResponse\s*=\s*(\{.+?\});", rh.text)
            if m_pr:
                try:
                    pr = json.loads(m_pr.group(1))
                    vd = pr.get("videoDetails") or {}
                    mf = (pr.get("microformat") or {}).get("playerMicroformatRenderer") or {}
                    meta["title"] = vd.get("title") or meta["title"]
                    meta["channelName"] = vd.get("author") or meta["channelName"]
                    meta["durationSeconds"] = int(vd.get("lengthSeconds") or 0)
                    meta["viewCount"] = int(vd.get("viewCount") or 0)
                    meta["shortDescription"] = vd.get("shortDescription") or ""
                    meta["keywords"] = list(vd.get("keywords") or [])[:20]
                    meta["publishDate"] = mf.get("publishDate") or mf.get("uploadDate")
                    caption_tracks = (
                        ((pr.get("captions") or {}).get("playerCaptionsTracklistRenderer") or {}).get("captionTracks")
                        or []
                    )
                except Exception:
                    pass
    except Exception:
        pass

    # 3. Parse fallback caption track XML if needed
    fb_segs: list[dict[str, Any]] = []
    fb_lang = "unknown"
    fb_src = "unavailable"
    if caption_tracks:
        chosen_tr = None
        for lang in preferred_langs:
            for tr in caption_tracks:
                if (tr.get("languageCode") or "").lower() == lang.lower():
                    chosen_tr = tr
                    break
            if chosen_tr:
                break
        if not chosen_tr:
            chosen_tr = caption_tracks[0]
        base_url = chosen_tr.get("baseUrl")
        if base_url:
            try:
                rc = await client.get(base_url, timeout=12.0)
                if rc.status_code == 200 and rc.text:
                    fb_segs = parse_caption_xml(rc.text)
                    if fb_segs:
                        fb_lang = chosen_tr.get("languageCode", "en")
                        fb_src = "auto_generated_caption" if chosen_tr.get("kind") == "asr" else "manual_caption"
            except Exception:
                pass

    return meta, fb_segs, fb_lang, fb_src


def build_semantic_rag_chunks(
    video_id: str,
    title: str,
    channel: str,
    segments: list[dict[str, Any]],
    chapters: list[dict[str, Any]],
    short_description: str,
    target_chars: int,
) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []

    def chapter_for_time(sec: float) -> str:
        cur = "Overview"
        for ch in chapters:
            if sec >= ch["startSeconds"]:
                cur = ch["title"]
            else:
                break
        return cur

    if not segments:
        # Fallback metadata/description digest chunk when video has zero caption tracks
        body = (short_description or title).strip()[:target_chars]
        cid = hashlib.sha256(f"{video_id}:0:{body}".encode("utf-8")).hexdigest()[:24]
        chunks.append({
            "chunkIndex": 0,
            "vectorId": cid,
            "mcpResourceUri": f"youtube://{video_id}#chunk-0",
            "videoId": video_id,
            "videoTitle": title,
            "channelName": channel,
            "chapterTitle": "Video Description & Metadata Digest",
            "startSeconds": 0,
            "endSeconds": 0,
            "timestampRange": "00:00 - 00:00",
            "deepLinkUrl": f"https://www.youtube.com/watch?v={video_id}&t=0s",
            "charCount": len(body),
            "markdownChunk": f"### [{title} — Video Digest (00:00)](https://www.youtube.com/watch?v={video_id}&t=0s)\n\n{body}",
        })
        return chunks

    buf_texts: list[str] = []
    buf_chars = 0
    chunk_start = segments[0]["start"]
    chunk_end = segments[0]["start"]
    cur_chapter = chapter_for_time(chunk_start)

    def flush_chunk() -> None:
        nonlocal buf_texts, buf_chars
        if not buf_texts:
            return
        merged = " ".join(buf_texts).strip()
        idx = len(chunks)
        st_int = max(0, int(chunk_start))
        deep_url = f"https://www.youtube.com/watch?v={video_id}&t={st_int}s"
        ts_range = f"{format_seconds(chunk_start)} - {format_seconds(chunk_end)}"
        cid = hashlib.sha256(f"{video_id}:{idx}:{st_int}:{merged[:160]}".encode("utf-8")).hexdigest()[:24]
        md = (
            f"### [{title} — {cur_chapter} ({ts_range})]({deep_url})\n"
            f"- **Channel**: {channel} | **MCP URI**: `youtube://{video_id}#chunk-{idx}`\n\n"
            f"{merged}"
        )
        chunks.append({
            "chunkIndex": idx,
            "vectorId": cid,
            "mcpResourceUri": f"youtube://{video_id}#chunk-{idx}",
            "videoId": video_id,
            "videoTitle": title,
            "channelName": channel,
            "chapterTitle": cur_chapter,
            "startSeconds": round(chunk_start, 2),
            "endSeconds": round(chunk_end, 2),
            "timestampRange": ts_range,
            "deepLinkUrl": deep_url,
            "charCount": len(merged),
            "markdownChunk": md,
        })
        buf_texts = []
        buf_chars = 0

    for seg in segments:
        seg_ch = chapter_for_time(seg["start"])
        chapter_changed = (seg_ch != cur_chapter and buf_chars >= int(target_chars * 0.35))
        if buf_chars >= target_chars or chapter_changed:
            flush_chunk()
            chunk_start = seg["start"]
            cur_chapter = seg_ch
        if not buf_texts:
            chunk_start = seg["start"]
            cur_chapter = seg_ch
        buf_texts.append(seg["text"])
        buf_chars += len(seg["text"]) + 1
        chunk_end = seg["start"] + seg.get("duration", 0.0)

    flush_chunk()
    return chunks


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        raw_urls: list[str] = inp.get("videoUrls") or list(DEFAULT_VIDEOS)
        pref_langs: list[str] = inp.get("preferredLanguages") or ["en", "en-US", "zh-Hans", "zh", "es", "ja"]
        target_chars = int(inp.get("targetChunkChars", 1400))
        include_full = bool(inp.get("includeFullTranscriptText", True))

        billing = PPEBillingManager("youtube-transcript-rag-chapter-extractor")

        video_ids: list[str] = []
        for u in raw_urls:
            vid = extract_video_id(u)
            if vid and vid not in video_ids:
                video_ids.append(vid)

        Actor.log.info(f"Extracting transcripts & RAG chunks for {len(video_ids)} YouTube videos ({billing.billing_mode})...")

        all_rows: list[dict[str, Any]] = []
        all_mcp_chunks: list[dict[str, Any]] = []

        async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
            for vid in video_ids:
                if billing.budget_limit_reached:
                    Actor.log.warning("PPE budget cap reached; stopping gracefully.")
                    break

                segs, lang, src_kind = await asyncio.to_thread(fetch_segments_via_yta, vid, pref_langs)
                meta, fb_segs, fb_lang, fb_src = await fetch_metadata_and_fallback_captions(client, vid, pref_langs)

                if not segs and fb_segs:
                    segs, lang, src_kind = fb_segs, fb_lang, fb_src
                if not segs:
                    src_kind = "metadata_description_fallback"
                    lang = "en"

                chapters = parse_chapters_from_description(meta.get("shortDescription", ""))
                if not meta["durationSeconds"] and segs:
                    meta["durationSeconds"] = int(round(segs[-1]["start"] + segs[-1].get("duration", 0.0)))

                rag_chunks = build_semantic_rag_chunks(
                    video_id=vid,
                    title=meta["title"],
                    channel=meta["channelName"],
                    segments=segs,
                    chapters=chapters,
                    short_description=meta.get("shortDescription", ""),
                    target_chars=target_chars,
                )

                ok_vid = await billing.charge_event(
                    "video-transcript-extracted",
                    count=1,
                    idempotency_key=f"yt:{vid}",
                )

                kept_chunks: list[dict[str, Any]] = []
                for ch in rag_chunks:
                    if billing.budget_limit_reached:
                        break
                    await billing.charge_event(
                        "ai-rag-chapter-chunk",
                        count=1,
                        idempotency_key=f"ytchunk:{vid}:{ch['chunkIndex']}",
                    )
                    kept_chunks.append(ch)
                    all_mcp_chunks.append(ch)

                full_text = " ".join(s["text"] for s in segs).strip() or meta.get("shortDescription", "")
                words = len(full_text.split())

                row: dict[str, Any] = {
                    "videoId": vid,
                    "videoUrl": f"https://www.youtube.com/watch?v={vid}",
                    "title": meta["title"],
                    "channelName": meta["channelName"],
                    "channelUrl": meta["channelUrl"],
                    "thumbnailUrl": meta["thumbnailUrl"],
                    "durationSeconds": meta["durationSeconds"],
                    "durationFormatted": format_seconds(meta["durationSeconds"]),
                    "viewCount": meta["viewCount"],
                    "publishDate": meta["publishDate"],
                    "keywords": meta["keywords"],
                    "transcriptLanguage": lang,
                    "transcriptSource": src_kind,
                    "wordCount": words,
                    "chaptersCount": len(chapters),
                    "chapters": chapters,
                    "ragChunksCount": len(kept_chunks),
                    "ragChunks": kept_chunks,
                    "extractedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
                if include_full:
                    row["fullTranscriptText"] = full_text

                await Actor.push_data(row)
                all_rows.append(row)

                if not ok_vid:
                    break

        billing_summary = await billing.flush_telemetry("BILLING_TELEMETRY.json")

        md_bundle = [
            "# YouTube Video Transcript & Semantic AI/RAG Knowledge Bundle",
            "",
            f"- **Generated At (UTC)**: `{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%SZ')}`",
            f"- **Videos Processed**: **{len(all_rows)}**",
            f"- **Semantic RAG Chunks Generated**: **{len(all_mcp_chunks)}**",
            f"- **Billing Mode**: `{billing_summary['billingMode']}` (Estimated Gross: `${billing_summary['estimatedGrossUsd']:.4f}`)",
            "",
        ]
        for r in all_rows:
            md_bundle.append(f"## [{r['title']}]({r['videoUrl']}) — {r['channelName']} ({r['durationFormatted']})")
            md_bundle.append(f"- **Views**: {r['viewCount']:,} | **Language**: `{r['transcriptLanguage']}` (`{r['transcriptSource']}`) | **Words**: {r['wordCount']:,}")
            md_bundle.append("")
            for ch in r["ragChunks"]:
                md_bundle.append(ch["markdownChunk"])
                md_bundle.append("")

        await Actor.set_value("YOUTUBE_RAG_BUNDLE.md", "\n".join(md_bundle), content_type="text/markdown; charset=utf-8")
        await Actor.set_value(
            "MCP_VIDEO_CHUNKS.json",
            {
                "generatedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "videosCount": len(all_rows),
                "totalChunks": len(all_mcp_chunks),
                "chunks": all_mcp_chunks,
                "billing": billing_summary,
            },
        )
        Actor.log.info(f"Completed YouTube RAG extraction: {len(all_rows)} videos, {len(all_mcp_chunks)} chunks.")
