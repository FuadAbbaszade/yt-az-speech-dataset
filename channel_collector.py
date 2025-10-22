import os
import subprocess
import time
import re
from tqdm import tqdm
from googleapiclient.discovery import build
import json
import shutil
from datetime import timedelta

# ✅ YouTube API açarı
YOUTUBE_API_KEY = "YOUR_API_KEY_HERE"
youtube = build("youtube", "v3", developerKey=YOUTUBE_API_KEY)

# ✅ Maksimum chunk müddəti (Whisper üçün)
MAX_CHUNK_DURATION = 25  # saniyə

# ✅ Hər kanal üçün maksimum müddət (50 saat = 180,000 saniyə)
MAX_CHANNEL_DURATION = 50 * 3600  # 50 saat saniyə ilə

# ✅ Artıq işlənmiş videolar və kanal statistikası
processed_log = "processed_videos.txt"
channel_stats_file = "channel_statistics.json"
processed_ids = set()

# Load processed videos
if os.path.exists(processed_log):
    with open(processed_log, "r") as f:
        processed_ids = set(line.strip() for line in f)

# Load channel statistics
channel_stats = {}
if os.path.exists(channel_stats_file):
    with open(channel_stats_file, 'r', encoding='utf-8') as f:
        channel_stats = json.load(f)

# ✅ Musiqi və Shorts videolar üçün başlıq filtri
MUSIC_WORDS = re.compile(r"\b(shorts?|music|song|cover|track|remix|beat|clip|trailer)\b", re.IGNORECASE)

def save_channel_stats():
    """Kanal statistikalarını saxla"""
    with open(channel_stats_file, 'w', encoding='utf-8') as f:
        json.dump(channel_stats, f, indent=2, ensure_ascii=False)

def format_duration(seconds):
    """Saniyələri saat:dəqiqə:saniyə formatına çevir"""
    return str(timedelta(seconds=int(seconds)))

# ✅ Manual az altyazısı varmı?
def has_manual_az_subtitles(video_id):
    """
    Robust check: use same clients your yt2wav.py tries and accept az* or azerbaijani*.
    Reject 'auto-generated'.
    """
    url = f"https://www.youtube.com/watch?v={video_id}"
    clients = ["android", "ios", "mweb", "web"]
    try:
        for c in clients:
            out = subprocess.run(
                [
                    "yt-dlp", "--list-subs", url,
                    "--extractor-args", f"youtube:player_client={c}"
                ],
                capture_output=True, text=True
            )
            if out.returncode != 0:
                continue
            for line in out.stdout.splitlines():
                # normalize whitespace & lowercase
                L = line.strip().lower()
                # must mention az or azerbaijani somewhere
                if not (L.startswith("az") or " azerbaijani" in L or L.startswith("azerbaijani")):
                    continue
                # skip auto-generated
                if "auto-generated" in L or "(auto-generated)" in L:
                    continue
                return True
        return False
    except Exception:
        return False


# ✅ Video artıq chunklanıb?
def is_already_chunked(video_id, channel_id):
    """Video artıq kanal qovluğunda chunklanıbmı yoxla"""
    json_path = os.path.join("s2s", "data", "channels", channel_id, video_id, f"{video_id}_chunk_dataset.jsonl")
    return os.path.exists(json_path)

# ✅ Tapılmış videonu chunk limit ilə emal et
def process_video_with_chunk_limit(video_url, channel_id, max_duration=25):
    """
    Video emal et və chunk müddətini limitlə, kanalın öz qovluğuna saxla
    """
    video_id = video_url.split("v=")[-1]
    
    # Kanalın qovluğunu yarat
    channel_dir = os.path.join("s2s", "data", "channels", channel_id)
    os.makedirs(channel_dir, exist_ok=True)
    
    # Əvvəlcə normal emal et (müvəqqəti default yerdə)
    result = subprocess.run(["python", "yt2wav.py", video_url], capture_output=True, text=True)
    
    if result.returncode != 0:
        print(f"❌ yt2wav.py xətası: {result.stderr}")
        return 0, False
    
    # Default chunk faylının yerini tap
    default_chunk_file = os.path.join("s2s", "data", "audio", video_id, f"{video_id}_chunk_dataset.jsonl")
    
    total_duration = 0
    success = False
    
    if os.path.exists(default_chunk_file):
        # Chunk faylını oxu və müddəti yoxla
        with open(default_chunk_file, 'r', encoding='utf-8') as f:
            chunks = [json.loads(line) for line in f]
        
        # Müddəti limitdən çox olan chunk-ları filtr et
        filtered_chunks = []
        for chunk in chunks:
            duration = chunk.get('duration', 0)
            if duration <= max_duration:
                filtered_chunks.append(chunk)
                total_duration += duration
            else:
                print(f"⚠️ Chunk {duration:.2f}s müddətli - keçilir (limit: {max_duration}s)")
        
        # Kanal qovluğuna köçür
        if filtered_chunks:
            video_dir = os.path.join(channel_dir, video_id)
            os.makedirs(video_dir, exist_ok=True)
            
            # Audio fayllarını da köçür
            default_audio_dir = os.path.join("s2s", "data", "audio", video_id)
            if os.path.exists(default_audio_dir):
                # WAV və digər faylları köçür
                for file in os.listdir(default_audio_dir):
                    src = os.path.join(default_audio_dir, file)
                    dst = os.path.join(video_dir, file)
                    shutil.move(src, dst)
            
            # Yeni chunk faylını kanal qovluğunda yarat
            new_chunk_file = os.path.join(video_dir, f"{video_id}_chunk_dataset.jsonl")
            with open(new_chunk_file, 'w', encoding='utf-8') as f:
                for chunk in filtered_chunks:
                    # Fayl yollarını yenilə
                    if 'audio_path' in chunk:
                        chunk['audio_path'] = chunk['audio_path'].replace(
                            f"audio/{video_id}", 
                            f"channels/{channel_id}/{video_id}"
                        )
                    f.write(json.dumps(chunk, ensure_ascii=False) + '\n')
            
            print(f"✅ {len(filtered_chunks)} chunk saxlanıldı (ümumi: {format_duration(total_duration)})")
            success = True
            
            # Köhnə qovluğu sil
            if os.path.exists(default_audio_dir):
                shutil.rmtree(default_audio_dir)
        else:
            print(f"❌ Heç bir uyğun chunk tapılmadı")
    
    return total_duration, success

# Language detection functions removed - no need for channel filtering

# ✅ Kanalın bütün videolarını əldə et
def get_channel_videos(channel_id):
    """
    Verilən kanal ID-dən bütün videoları əldə et
    """
    videos = []
    
    # Kanalın yükləmələr playlist ID-sini əldə et
    try:
        channel_response = youtube.channels().list(
            part="contentDetails,snippet",
            id=channel_id
        ).execute()
        
        if not channel_response.get("items"):
            print(f"❌ Kanal tapılmadı: {channel_id}")
            return videos, None
        
        channel_name = channel_response["items"][0]["snippet"]["title"]
        uploads_playlist_id = channel_response["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        
        # Playlist-dən bütün videoları əldə et
        next_page_token = None
        
        while True:
            playlist_response = youtube.playlistItems().list(
                part="snippet",
                playlistId=uploads_playlist_id,
                maxResults=50,
                pageToken=next_page_token
            ).execute()
            
            videos.extend(playlist_response.get("items", []))
            
            next_page_token = playlist_response.get("nextPageToken")
            if not next_page_token:
                break
                
    except Exception as e:
        print(f"❌ Kanal videoları əldə edilərkən xəta: {e}")
        return videos, None
    
    return videos, channel_name

def process_channel(channel_id, max_hours=50):
    """
    Verilən YouTube kanalının videolarını maksimum saat limiti ilə emal et
    """
    max_duration_seconds = max_hours * 3600
    
    # Kanal statistikalarını yoxla
    if channel_id not in channel_stats:
        channel_stats[channel_id] = {
            "total_duration": 0,
            "video_count": 0,
            "channel_name": "",
            "last_processed": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    current_duration = channel_stats[channel_id]["total_duration"]
    
    # Əgər kanal artıq 50 saat limitinə çatıbsa
    if current_duration >= max_duration_seconds:
        print(f"⚠️ Kanal artıq {max_hours} saat limitinə çatıb!")
        print(f"📊 Toplanmış: {format_duration(current_duration)}")
        return
    
    print(f"\n📺 Kanal işlənir: {channel_id}")
    print(f"⏱️ Hazırki müddət: {format_duration(current_duration)} / {max_hours} saat")
    print("=" * 60)
    
    # Kanalın bütün videolarını əldə et
    videos, channel_name = get_channel_videos(channel_id)
    
    if channel_name:
        channel_stats[channel_id]["channel_name"] = channel_name
        print(f"📺 Kanal adı: {channel_name}")
    
    if not videos:
        print("❌ Bu kanalda heç bir video tapılmadı.")
        return
    
    print(f"✅ {len(videos)} video tapıldı.")
    
    # Bütün videoları götür (dil filtri yoxdur)
    filtered_videos = videos
    
    print(f"✅ Emal üçün {len(filtered_videos)} video hazır.")
    
    # 🔄 Emal dövrü
    new_count = 0
    skipped_count = 0
    
    progress_bar = tqdm(filtered_videos, desc="Videolar emal edilir")
    
    for item in progress_bar:
        # Limit yoxlaması
        if current_duration >= max_duration_seconds:
            print(f"\n🎯 {max_hours} saatlıq limitə çatdı!")
            print(f"📊 Toplam müddət: {format_duration(current_duration)}")
            break
        
        video_id = item["snippet"]["resourceId"]["videoId"]
        title = item["snippet"]["title"]
        title_lower = title.lower()
        
        # Progress bar-ı yenilə
        remaining = max_duration_seconds - current_duration
        progress_bar.set_description(f"Qalan: {format_duration(remaining)}")
        
        print(f"\n🔍 Yoxlanır: {video_id} | {title[:60]}...")
        
        # Musiqi/Shorts filtri (sadəcə shorts və music keywords)
        if MUSIC_WORDS.search(title_lower):
            print("🎵 Musiqi/Shorts/Clip açar sözü — keçilir.")
            skipped_count += 1
            continue
        
        # Artıq işlənib?
        if video_id in processed_ids:
            print("⏩ Artıq işlənib.")
            continue
        
        # Manual AZ altyazısı yoxlaması
        if not has_manual_az_subtitles(video_id):
            print("❌ Manual AZ altyazısı YOX.")
            skipped_count += 1
            continue
        
        # Artıq chunklanıb?
        if is_already_chunked(video_id, channel_id):
            print("⚠️ Bu video artıq chunklanıb — keçilir.")
            continue
        
        print("✅ Manual AZ altyazısı VAR — işlənir!")
        video_url = f"https://www.youtube.com/watch?v={video_id}"
        
        # Video emal et (chunk limit ilə)
        video_duration, success = process_video_with_chunk_limit(video_url, channel_id, MAX_CHUNK_DURATION)
        
        if success:
            # İşlənmiş kimi qeyd et
            with open(processed_log, "a") as f:
                f.write(video_id + "\n")
            processed_ids.add(video_id)
            
            # Statistikanı yenilə
            current_duration += video_duration
            channel_stats[channel_id]["total_duration"] = current_duration
            channel_stats[channel_id]["video_count"] += 1
            channel_stats[channel_id]["last_processed"] = time.strftime("%Y-%m-%d %H:%M:%S")
            save_channel_stats()
            
            new_count += 1
            print(f"✅ Video uğurla emal edildi!")
            print(f"📊 Kanal toplamı: {format_duration(current_duration)} / {max_hours} saat")
        else:
            print(f"❌ Video emal edilə bilmədi.")
        
        # Rate limiting
        time.sleep(1)
    
    # Nəticə statistikası
    print("\n" + "=" * 60)
    print(f"📊 KANAL NƏTİCƏLƏRİ: {channel_name}")
    print(f"  • Ümumi videolar: {len(videos)}")
    print(f"  • Yeni emal edilən: {new_count}")
    print(f"  • Keçilən: {skipped_count}")
    print(f"  • Toplam müddət: {format_duration(current_duration)} / {max_hours} saat")
    print(f"  • İşlənmiş video sayı: {channel_stats[channel_id]['video_count']}")
    print("=" * 60)
    
    # Statistikanı saxla
    save_channel_stats()

# ✅ Birdən çox kanal emal etmək üçün
def process_multiple_channels(channel_ids, max_hours_per_channel=50):
    """
    Birdən çox YouTube kanalını hər biri üçün saat limiti ilə emal et
    """
    print("\n" + "="*60)
    print("🎯 ÇOX KANALLI EMAL BAŞLAYIR")
    print(f"📊 Hər kanal üçün limit: {max_hours_per_channel} saat")
    print(f"📺 Ümumi kanal sayı: {len(channel_ids)}")
    print("="*60)
    
    for i, channel_id in enumerate(channel_ids, 1):
        print(f"\n{'='*60}")
        print(f"📺 KANAL {i}/{len(channel_ids)}")
        print(f"{'='*60}")
        
        try:
            process_channel(channel_id, max_hours_per_channel)
        except Exception as e:
            print(f"❌ Kanal emal edilərkən xəta: {e}")
            continue
        
        # Kanallar arası fasilə
        if i < len(channel_ids):
            print(f"\n⏳ Növbəti kanala keçmək üçün 5 saniyə gözləyir...")
            time.sleep(5)
    
    # Final statistika
    print("\n" + "="*60)
    print("📊 BÜTÜN KANALLAR - FİNAL STATİSTİKA")
    print("="*60)
    
    total_duration = 0
    total_videos = 0
    
    for channel_id in channel_ids:
        if channel_id in channel_stats:
            stats = channel_stats[channel_id]
            duration = stats["total_duration"]
            videos = stats["video_count"]
            name = stats.get("channel_name", channel_id)
            
            total_duration += duration
            total_videos += videos
            
            print(f"📺 {name}")
            print(f"   • Müddət: {format_duration(duration)}")
            print(f"   • Video sayı: {videos}")
    
    print("-"*60)
    print(f"📊 YEKUN:")
    print(f"   • Ümumi müddət: {format_duration(total_duration)}")
    print(f"   • Ümumi video sayı: {total_videos}")
    print("="*60)

# ✅ Statistikanı göstər
def show_statistics():
    """Toplanmış məlumat statistikasını göstər"""
    if not channel_stats:
        print("❌ Heç bir kanal statistikası tapılmadı.")
        return
    
    print("\n" + "="*60)
    print("📊 KANAL STATİSTİKALARI")
    print("="*60)
    
    total_duration = 0
    total_videos = 0
    
    for channel_id, stats in channel_stats.items():
        duration = stats["total_duration"]
        videos = stats["video_count"]
        name = stats.get("channel_name", channel_id)
        last_processed = stats.get("last_processed", "N/A")
        
        total_duration += duration
        total_videos += videos
        
        print(f"\n📺 {name}")
        print(f"   ID: {channel_id}")
        print(f"   Müddət: {format_duration(duration)} / 50 saat")
        print(f"   Video sayı: {videos}")
        print(f"   Son emal: {last_processed}")
    
    print("\n" + "-"*60)
    print(f"📊 YEKUN:")
    print(f"   • Ümumi müddət: {format_duration(total_duration)}")
    print(f"   • Ümumi video sayı: {total_videos}")
    print("="*60)

# ✅ Main
if __name__ == "__main__":
    # 10 YouTube kanal ID-si əlavə edin
    CHANNEL_IDS = [
        "UCEcP7mf0ZEBdY6rD-YVs4Qw",  # ARB TV
        "UCkhD4p9WjPcb9BQ_1aDqBNA",  # AzTV  
        "UCVf7OL0jKiO1OMHN_qaNf0w",  # Space TV
        "UCxkp7dPlq23HemKJn9YJ8XQ",  # Kanal 4
        "UC3b_GKVaOe-qFsrudpSm5uw",  # Kanal 5
        "UCe54DqT48ciGag8kQWSQBbA",  # Kanal 6
        "UCCYhaH52lUEmfUjX-_OBAHg",  # Kanal 7
        "UCwS4U80zng72tL7cLLYeaAQ",  # Kanal 8
        "UCzu5ZUCKwu9I8WKO-eHt4zw",  # Kanal 9
        "UCzX3mJw0SVcNbk1-IKRDQsQ",  # Kanal 10
    ]
    
    # Əməliyyat seçimi
    print("\n" + "="*60)
    print("🎯 AZƏRBAYCAN SƏSLI MƏLUMAT TOPLAYICI (Whisper)")
    print("="*60)
    print("1. Kanalları emal et (hər biri 50 saat limit)")
    print("2. Statistikanı göstər")
    print("3. Tək kanal emal et")
    print("="*60)
    
    choice = input("Seçiminiz (1/2/3): ").strip()
    
    if choice == "1":
        if CHANNEL_IDS:
            process_multiple_channels(CHANNEL_IDS, max_hours_per_channel=50)
        else:
            print("⚠️ CHANNEL_IDS siyahısına kanal ID-ləri əlavə edin!")
    
    elif choice == "2":
        show_statistics()
    
    elif choice == "3":
        channel_id = input("Kanal ID daxil edin: ").strip()
        if channel_id:
            process_channel(channel_id, max_hours=50)
        else:
            print("❌ Kanal ID boş ola bilməz!")
    
    else:
        print("❌ Yanlış seçim!")