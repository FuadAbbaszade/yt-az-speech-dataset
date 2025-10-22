#!/usr/bin/env python3
import os
import sys
import re
import json
import shlex
import pysrt
import time
import subprocess
from pathlib import Path
from datetime import datetime
from tqdm import tqdm

# ================= Config =================
if len(sys.argv) < 2:
    sys.stderr.write("Usage: yt2wav.py <YOUTUBE_URL>\n")
    sys.exit(2)

YOUTUBE_URL = sys.argv[1]
VIDEO_ID = YOUTUBE_URL.split("v=")[-1].split("&")[0]

CHUNK_MAX_SECONDS = 25          # hard limit for Whisper training
CHUNK_MIN_SECONDS = 10          # drop tails shorter than this
SAMPLE_RATE = "16000"           # 16k mono wav

# Səs üçün prioritet: öncə audio-only, sonra qəsdən 144p
QUALITY_MAX_HEIGHT = 144
FORMAT_SELECTOR = f"ba/b[height<={QUALITY_MAX_HEIGHT}]/worst[height<={QUALITY_MAX_HEIGHT}]"

# Optional auth (env vars)
COOKIES_FROM_BROWSER = os.getenv("COOKIES_FROM_BROWSER", "").strip()  # e.g., "chrome"
COOKIES_FILE = os.getenv("COOKIES_FILE", "").strip()                  # e.g., "/path/to/cookies.txt"

# Paths
base_dir = os.path.join("s2s", "data", "audio", VIDEO_ID)
os.makedirs(base_dir, exist_ok=True)
jsonl_path = os.path.join(base_dir, f"{VIDEO_ID}_chunk_dataset.jsonl")

# Skip if already processed
if os.path.exists(jsonl_path):
    print(f"⏩ {VIDEO_ID} artıq chunklanıb. Keçilir.")
    sys.exit(0)

# ================= Helpers =================
def die(msg, code=1):
    sys.stderr.write(msg.rstrip() + "\n")
    sys.exit(code)

def time_to_seconds(t):
    """datetime.time -> float seconds"""
    today = datetime.today().date()
    return (datetime.combine(today, t) - datetime.combine(today, datetime.min.time())).total_seconds()

def seconds_to_timecode(x):
    """float seconds -> 'HH:MM:SS.mmm'"""
    ms = int(round((x - int(x)) * 1000))
    secs = int(x)
    h = secs // 3600
    m = (secs % 3600) // 60
    s = secs % 60
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"

def is_meaningless(text, duration_seconds=None):
    clean = re.sub(r"[^\w\s]", "", text)
    clean = re.sub(r"\s+", " ", clean).strip().lower()
    words = clean.split()
    if len(clean) < 20 or len(words) < 5:
        return True
    if duration_seconds and duration_seconds >= 30 and len(words) < 30:
        return True
    useless = ["music", "applause", "instrumental", "sound effect",
               "background noise", "theme", "intro", "outro", "silence"]
    return clean in useless or clean.startswith("music")

def add_auth(cmd):
    if COOKIES_FROM_BROWSER:
        cmd += ["--cookies-from-browser", COOKIES_FROM_BROWSER]
    if COOKIES_FILE:
        cmd += ["--cookies", COOKIES_FILE]
    return cmd

def run(cmd):
    return subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

def try_clients_with_backoff(base_cmd, url, max_tries=3):
    """
    Try android -> ios -> mweb; then allow_sabr. Backoff on 429.
    """
    clients = ["android", "ios", "mweb"]
    for c in clients:
        cmd = base_cmd + ["--extractor-args", f"youtube:player_client={c}", url]
        p = run(cmd)
        if p.stdout: sys.stdout.write(p.stdout)
        if p.stderr: sys.stderr.write(p.stderr)
        if p.returncode == 0:
            return True
        if "429" in (p.stdout + p.stderr) or "too many requests" in (p.stdout + p.stderr).lower():
            time.sleep(5)
            # one retry
            p = run(cmd)
            if p.stdout: sys.stdout.write(p.stdout)
            if p.stderr: sys.stderr.write(p.stderr)
            if p.returncode == 0:
                return True

    # last resort: allow_sabr
    cmd = base_cmd + ["--extractor-args", "youtube:player_client=android,allow_sabr=true", url]
    p = run(cmd)
    if p.stdout: sys.stdout.write(p.stdout)
    if p.stderr: sys.stderr.write(p.stderr)
    if p.returncode != 0:
        if "429" in (p.stdout + p.stderr) or "too many requests" in (p.stdout + p.stderr).lower():
            time.sleep(10)
            p = run(cmd)
            if p.stdout: sys.stdout.write(p.stdout)
            if p.stderr: sys.stderr.write(p.stderr)
            return p.returncode == 0
        return False
    return True

def find_az_sub_file(video_id):
    """
    Find Azerbaijani subtitle file for this video:
    - prefer files whose name contains 'az' or 'azerbaijani' and ends with .srt/.vtt
    - if a .vtt is found, convert it to <video_id>.az.srt and return that
    """
    cands = list(Path(".").glob(f"{video_id}*"))
    # Prefer .srt with az indicator
    for p in cands:
        n = p.name.lower()
        if p.is_file() and n.endswith(".srt") and ("az" in n or "azerbaijani" in n):
            return str(p)
    # Otherwise, .vtt with az indicator -> convert to srt
    for p in cands:
        n = p.name.lower()
        if p.is_file() and n.endswith(".vtt") and ("az" in n or "azerbaijani" in n):
            vtt_file = str(p)
            srt_file = f"{video_id}.az.srt"
            subprocess.run(["ffmpeg", "-i", vtt_file, srt_file],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if Path(srt_file).exists():
                return srt_file
    return None

def cleanup_subtitle_files(video_id):
    """
    Clean up all subtitle files (.srt, .vtt) for this video ID
    """
    subtitle_extensions = ['.srt', '.vtt']
    files_to_delete = []
    for ext in subtitle_extensions:
        files_to_delete.extend(Path(".").glob(f"{video_id}*{ext}"))
    for file_path in files_to_delete:
        try:
            if file_path.exists():
                os.remove(file_path)
                print(f"🗑️ Silindi: {file_path.name}")
        except Exception as e:
            print(f"⚠️ {file_path.name} silinə bilmədi: {e}")

# ================= Download phase =================
print("📥 Video, altyazı (AZ) və audio yüklənir...")

# Best-effort updater/cache clear (ignore failures)
run(["yt-dlp", "-U"])
run(["yt-dlp", "--rm-cache-dir"])

# 0) List subs (visibility)
ls_cmd = add_auth(["yt-dlp", "--ignore-config", "--list-subs", "--no-warnings"])
ls_cmd.append(YOUTUBE_URL)
p = run(ls_cmd)
if p.stdout: sys.stdout.write(p.stdout)
if p.stderr: sys.stderr.write(p.stderr)

# 1) MANUAL Azerbaijani subs only
subs_cmd_manual = add_auth([
    "yt-dlp",
    "--ignore-config",               # ignore any system/user config that might force 'en'
    "--skip-download",
    "--write-sub",
    "--sub-langs", "az,az-*,azerbaijani,azerbaijani-*",
    "--sub-format", "srt/vtt/best",
    "-o", f"{VIDEO_ID}.%(ext)s",
    "--no-warnings",
    "--sleep-requests", "1",
])
_ = try_clients_with_backoff(subs_cmd_manual, YOUTUBE_URL)

# 2) If none landed, AUTO Azerbaijani (az) only
if not find_az_sub_file(VIDEO_ID):
    subs_cmd_auto = add_auth([
        "yt-dlp",
        "--ignore-config",
        "--skip-download",
        "--write-auto-sub",
        "--sub-langs", "az",          # only AZ auto
        "--sub-format", "srt/vtt/best",
        "-o", f"{VIDEO_ID}.%(ext)s",
        "--no-warnings",
        "--sleep-requests", "1",
    ])
    _ = try_clients_with_backoff(subs_cmd_auto, YOUTUBE_URL)

# 3) Audio only (prefer) or ≤144p video+səs → WAV
audio_cmd = add_auth([
    "yt-dlp",
    "--ignore-config",
    "-f", FORMAT_SELECTOR,           # ba / b[height<=144] / worst[height<=144]
    "-x", "--audio-format", "wav",
    "--hls-use-mpegts",              # HLS axınlarında daha stabil
    "--retries", "3",
    "--fragment-retries", "3",
    "--concurrent-fragments", "5",
    "-o", f"{VIDEO_ID}.%(ext)s",
    "--no-warnings",
    "--sleep-requests", "1",
])
if not try_clients_with_backoff(audio_cmd, YOUTUBE_URL):
    # Son sığınacaq: bəzi videolarda 144p yoxdur → 'best' ilə götür, sonra səsi çıxar
    fallback_cmd = add_auth([
        "yt-dlp",
        "--ignore-config",
        "-f", "best",
        "-x", "--audio-format", "wav",
        "--hls-use-mpegts",
        "--retries", "3",
        "--fragment-retries", "3",
        "--concurrent-fragments", "5",
        "-o", f"{VIDEO_ID}.%(ext)s",
        "--no-warnings",
        "--sleep-requests", "1",
    ])
    if not try_clients_with_backoff(fallback_cmd, YOUTUBE_URL):
        cleanup_subtitle_files(VIDEO_ID)
        die("❌ Audio download failed.")

# 4) Resolve Azerbaijani subtitle file
srt_file = find_az_sub_file(VIDEO_ID)
if not srt_file or not os.path.exists(srt_file):
    cleanup_subtitle_files(VIDEO_ID)
    die(f"❌ AZ altyazı tapılmadı: {VIDEO_ID}.*(az|azerbaijani)*.(srt|vtt)")

# ================= Build chunks (≤25s) =================
subs = pysrt.open(srt_file, encoding='utf-8')
jsonl_entries = []

acc_texts = []
acc_start_t = None
acc_end_t = None

def flush():
    """Split accumulated [acc_start_t, acc_end_t] into ≤25s WAVs."""
    if not acc_texts or acc_start_t is None or acc_end_t is None:
        return
    start_sec = time_to_seconds(acc_start_t)
    end_sec = time_to_seconds(acc_end_t)
    total = end_sec - start_sec
    if total <= 0:
        return

    text = " ".join(acc_texts).strip()
    if is_meaningless(text, duration_seconds=total):
        return

    t = start_sec
    base_index = len(jsonl_entries)
    while t < end_sec:
        sub_end = min(t + CHUNK_MAX_SECONDS, end_sec)
        dur = sub_end - t
        if dur < CHUNK_MIN_SECONDS:
            break  # drop too-short tail
        chunk_idx = base_index + (len(jsonl_entries) - base_index)
        out_wav = os.path.join(base_dir, f"chunk_{chunk_idx:04d}.wav")
        cmd = [
            "ffmpeg", "-y",
            "-i", f"{VIDEO_ID}.wav",
            "-ss", seconds_to_timecode(t),
            "-to", seconds_to_timecode(sub_end),
            "-ar", SAMPLE_RATE,
            "-ac", "1",
            out_wav
        ]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        jsonl_entries.append({
            "audio_path": os.path.relpath(out_wav, start="."),
            "start": seconds_to_timecode(t),
            "end": seconds_to_timecode(sub_end),
            "duration": round(dur, 3),
            "transcription": text
        })
        t = sub_end

# Accumulate consecutive subtitle lines; flush whenever > 25s
for sub in tqdm(subs, desc="🔪 Chunking"):
    s = sub.start.to_time()
    e = sub.end.to_time()
    txt = sub.text.replace("\n", " ").strip()
    if is_meaningless(txt):
        continue
    if not acc_texts:
        acc_start_t = s
    acc_texts.append(txt)
    acc_end_t = e
    if time_to_seconds(acc_end_t) - time_to_seconds(acc_start_t) > CHUNK_MAX_SECONDS:
        flush()
        acc_texts = []
        acc_start_t = None
        acc_end_t = None

# Final flush
flush()

# ================= Write / Cleanup =================
if len(jsonl_entries) == 0:
    print("❌ Heç bir faydalı chunk tapılmadı — təmizlik edilir.")
    if os.path.exists(f"{VIDEO_ID}.wav"):
        os.remove(f"{VIDEO_ID}.wav")
    cleanup_subtitle_files(VIDEO_ID)
    if os.path.exists(base_dir) and not os.listdir(base_dir):
        os.rmdir(base_dir)
    sys.exit(0)

with open(jsonl_path, "w", encoding="utf-8") as f:
    for entry in jsonl_entries:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

# ================= Final Cleanup =================
if os.path.exists(f"{VIDEO_ID}.wav"):
    os.remove(f"{VIDEO_ID}.wav")
    print(f"🗑️ Silindi: {VIDEO_ID}.wav")

cleanup_subtitle_files(VIDEO_ID)

print(f"\n✅ {len(jsonl_entries)} chunk yaradıldı (≤{CHUNK_MAX_SECONDS}s): {jsonl_path}")
print("✅ Bütün müvəqqəti fayllar təmizləndi.")
