# 🎧 yt2wav – YouTube → WAV + Subtitle Chunk Dataset Builder

Bu layihə YouTube videolarından **Azərbaycan dilində** altyazı və səsi çıxararaq **Whisper və digər ASR modelləri üçün təlim datası** (audio + transcription) şəklinə gətirir.  

Layihə iki əsas skriptdən ibarətdir:
- `yt2wav.py` — **bir videonu** emal edib `.wav` və `.jsonl` fayllar yaradır.  
- `channel_collector.py` — **bir və ya bir neçə YouTube kanalını** avtomatik skan edir və `yt2wav.py`-ni çağıraraq çoxlu video üçün dataset yaradır.

---

## ⚙️ Qurulum

### 1️⃣ `ffmpeg` quraşdır
> `ffmpeg-python` yalnız wrapper-dir, real `ffmpeg` sistemdə olmalıdır.

#### macOS:
```bash
brew install ffmpeg
```

#### Linux (Ubuntu/Debian):
```bash
sudo apt update
sudo apt install ffmpeg -y
```

#### Windows:
1. [https://ffmpeg.org/download.html](https://ffmpeg.org/download.html) səhifəsinə daxil ol  
2. “Windows builds” → `Gyan.dev` linkindən `ffmpeg-release-essentials.zip` yüklə  
3. Arxivdən çıxart, `bin/ffmpeg.exe` yolunu **PATH**-a əlavə et  
4. Terminalda `ffmpeg -version` yaz və quraşdırıldığını yoxla  

---

### 2️⃣ Virtual environment və asılılıqlar
```bash
python3 -m venv env
source env/bin/activate    # macOS/Linux
# və ya:
# env\Scripts\activate     # Windows
```

Sonra:
```bash
pip install -r requirements.txt
```

---

## 📦 Faylların rolu

| Fayl | Rolu |
|------|------|
| `yt2wav.py` | Tək bir YouTube videosunu emal edir: səsi çıxarır, altyazını tapır, 25 saniyədən kiçik WAV hissələrə bölür və JSONL faylı yaradır. |
| `channel_collector.py` | Birdən çox YouTube kanalını avtomatik emal edir. Hər videonu `yt2wav.py` vasitəsilə işləyir, nəticələri `s2s/data/channels/` qovluğunda saxlayır və statistik məlumat yaradır. |
| `requirements.txt` | Python asılılıqları siyahısı. |
| `README.md` | Bu sənəd – layihənin təlimatı. |

---

## 🚀 İstifadə qaydası

### 🔹 1. Tək video üçün (`yt2wav.py`)
Sadəcə bir video sınaqdan keçirmək və WAV + JSONL çıxarmaq üçün:
```bash
python yt2wav.py https://www.youtube.com/watch?v=VIDEO_ID
```

Əgər sonda bu mesaj gəlirsə:
```
✅ 8 chunk yaradıldı (≤25s): s2s/data/audio/VIDEO_ID/VIDEO_ID_chunk_dataset.jsonl
✅ Bütün müvəqqəti fayllar təmizləndi.
```
deməli hər şey qaydasındadır.

---

### 🔹 2. Bütün kanalları avtomatik emal etmək (`channel_collector.py`)

```bash
python channel_collector.py
```

Açılan menyuda:
```
1. Kanalları emal et (hər biri 50 saat limit)
2. Statistikanı göstər
3. Tək kanal emal et
```

- `1` → `CHANNEL_IDS` siyahısındakı bütün kanalları emal edir  
- `2` → `channel_statistics.json` faylındakı statistik məlumatı göstərir  
- `3` → tək bir kanalın ID-sini əllə daxil etməyə imkan verir

---

## 📁 Çıxış strukturu

### 🔹 `yt2wav.py` nəticələri:
```
s2s/
 └── data/
      └── audio/
           └── <VIDEO_ID>/
                ├── chunk_0000.wav
                ├── chunk_0001.wav
                ├── ...
                └── <VIDEO_ID>_chunk_dataset.jsonl
```

### 🔹 `channel_collector.py` nəticələri:
```
s2s/
 └── data/
      └── channels/
           └── <CHANNEL_ID>/
                ├── <VIDEO_ID>/
                │    ├── chunk_0000.wav
                │    ├── ...
                │    └── <VIDEO_ID>_chunk_dataset.jsonl
                └── ...
channel_statistics.json
processed_videos.txt
```

---

## 🧠 Əlavə xüsusiyyətlər

- `channel_collector.py` hər kanal üçün maksimum **50 saatlıq səs** limiti tətbiq edir.  
- Yalnız **manual Azerbaijani subtitles** (auto-generated olmayan) olan videoları seçir.  
- **Musiqi, remix, shorts, trailer** kimi videoları avtomatik keçib çıxarır.  
- Hər kanalın ümumi müddətini və video sayını `channel_statistics.json` faylında saxlayır.  
- “Too Many Requests (429)” və “Forbidden (403)” xətalarına qarşı **client fallback və retry** mexanizmləri var.  

---

## 🔑 YouTube API açarı
`channel_collector.py` kanal videolarını gətirmək üçün YouTube Data API istifadə edir.  
Açarı `YOUTUBE_API_KEY` dəyişəninə yaz:
```python
YOUTUBE_API_KEY = "YOUR_API_KEY_HERE"
```

API açarını əldə etmək üçün:  
➡️ https://console.cloud.google.com/apis/library/youtube.googleapis.com → “Enable” → “Create API key”

---

## ⚠️ Cookies (əgər region və ya yaş məhdudiyyətli videolar varsa)
Əgər bəzi videolar 403 xətası verirsə, Chrome sessiyanla cookie-ləri ötürmək olar:
```bash
export COOKIES_FROM_BROWSER=chrome
# və ya
export COOKIES_FILE=/path/to/cookies.txt
```

---

## 📊 Statistik hesabat
Kanal emalından sonra istənilən vaxt statistikaya baxmaq olar:
```bash
python channel_collector.py
# sonra menyudan 2 seç
```

---

## 👤 Müəllif
**Fuad Abbaszada**  
📍 ADA University · Machine Learning / NLP researcher  

---

## 🧾 Lisenziya
MIT License – istifadə, dəyişiklik və paylaşım azaddır.
