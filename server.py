import os
import re
import time
import subprocess
import collections
import imageio_ffmpeg
from flask import Flask, Response, send_file, stream_with_context, jsonify
from curl_cffi import requests, CurlMime

app = Flask(__name__)

# Cheia se incarca automat din Render (Environment Variables)
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")

FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()

FEEDS = {
    "timisoara": "lrtr",
    "otopeni_twr": "lrop2",
    "bucuresti_rdr": "lrop_rdr",
    "cluj": "lrcl",
    "jfk": "kjfk_twr",
    "lax": "klax_twr",
    "dublin": "eidw_twr",
    "zurich": "lszh_twr",
    "tokyo": "rjtt_twr"
}

ICAO_CODES = {
    "timisoara": "LRTR", "otopeni_twr": "LROP", "bucuresti_rdr": "LROP",
    "cluj": "LRCL", "jfk": "KJFK", "lax": "KLAX",
    "dublin": "EIDW", "zurich": "LSZH", "tokyo": "RJTT"
}

URL_CACHE = {}
LIVE_AUDIO_BUFFER = {}

@app.route('/')
def home():
    return send_file('index.html')

def decode_metar_ro(raw):
    if not raw or "indisponibile" in raw or "Eroare" in raw:
        return "Date meteo indisponibile momentan."
    parts = []
    w = re.search(r'\b(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?KT\b', raw)
    if w:
        dir_str = "variabil" if w.group(1) == "VRB" else f"din {w.group(1)}°"
        kmh = round(int(w.group(2)) * 1.852)
        gust = f" (rafale {round(int(w.group(3))*1.852)} km/h)" if w.group(3) else ""
        parts.append(f"💨 Vant: {kmh} km/h {dir_str}{gust}")
    if " 9999 " in raw or "CAVOK" in raw:
        parts.append("👁️ Vizibilitate: >10 km (Senin)")
    else:
        v = re.search(r'\b(\d{4})\b', raw)
        if v and int(v.group(1)) < 9999:
            parts.append(f"👁️ Vizibilitate: {v.group(1)} m")
    t = re.search(r'\b(M?\d{2})/(M?\d{2})\b', raw)
    if t:
        parts.append(f"🌡️ Temp: {t.group(1).replace('M', '-')}°C (Roua: {t.group(2).replace('M', '-')}°C)")
    q = re.search(r'\bQ(\d{4})\b', raw)
    if q:
        parts.append(f"🧭 Presiune: {q.group(1)} hPa")
    else:
        a = re.search(r'\bA(\d{4})\b', raw)
        if a:
            parts.append(f"🧭 Presiune: {round(int(a.group(1)) / 100 * 33.8639)} hPa")
    return " | ".join(parts) if parts else "Conditii normale de zbor"

def get_active_url(feed_name):
    if feed_name in URL_CACHE:
        return URL_CACHE[feed_name]
    pls_url = "https:\x2f\x2fwww.liveatc.net\x2fplay\x2f" + feed_name + ".pls"
    try:
        resp = requests.get(pls_url, impersonate="chrome120", timeout=5)
        for line in resp.text.splitlines():
            if line.startswith("File1="):
                found = line.split("=", 1)[1].strip()
                URL_CACHE[feed_name] = found
                return found
    except Exception:
        pass
    mirrors = [
        "http:\x2f\x2fd.liveatc.net\x2f" + feed_name,
        "http:\x2f\x2fs1-bos.liveatc.net\x2f" + feed_name,
        "http:\x2f\x2fs1-lax.liveatc.net\x2f" + feed_name,
        "http:\x2f\x2fs1-fmt2.liveatc.net\x2f" + feed_name
    ]
    for url in mirrors:
        try:
            r = requests.get(url, impersonate="chrome120", stream=True, timeout=4, verify=False)
            if r.status_code == 200:
                r.close()
                URL_CACHE[feed_name] = url
                return url
        except Exception:
            continue
    return None

@app.route('/metar/<airport>')
def get_metar(airport):
    icao = ICAO_CODES.get(airport)
    if not icao:
        return jsonify({"raw": "Fara date", "decoded": ""})
    try:
        url = "https:\x2f\x2faviationweather.gov\x2fapi\x2fdata\x2fmetar?ids=" + icao
        r = requests.get(url, impersonate="chrome120", timeout=6, verify=False)
        raw = r.text.strip()
        if not raw:
            return jsonify({"raw": f"{icao}: Date indisponibile", "decoded": ""})
        return jsonify({"raw": raw, "decoded": decode_metar_ro(raw)})
    except Exception:
        return jsonify({"raw": f"{icao}: Eroare retea meteo", "decoded": ""})

@app.route('/transcribe/<airport>')
def transcribe_atc(airport):
    if not GROQ_API_KEY:
        return jsonify({"text": ""})
    time.sleep(6.0)
    buf = LIVE_AUDIO_BUFFER.get(airport)
    if not buf or len(buf) == 0:
        return jsonify({"text": ""})
    
    raw_bytes = b"".join(list(buf))
    buf.clear()

    mp = None
    try:
        cmd = [
            FFMPEG_EXE, "-err_detect", "ignore_err", "-f", "mp3", "-i", "pipe:0",
            "-af", "highpass=f=250,lowpass=f=3500,dynaudnorm",
            "-f", "wav", "-ar", "16000", "-ac", "1", "pipe:1"
        ]
        proc = subprocess.run(cmd, input=raw_bytes, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        wav_data = proc.stdout

        if len(wav_data) < 10000:
            return jsonify({"text": ""})

        mp = CurlMime()
        mp.addpart(name="file", content_type="audio/wav", filename="atc.wav", data=wav_data)
        mp.addpart(name="model", data=b"whisper-large-v3-turbo")
        mp.addpart(name="language", data=b"en")
        mp.addpart(name="prompt", data=b"Air traffic control tower, cleared for takeoff, runway, flight level, squawk, Tarom, Wizz Air, Lufthansa, Delta, roger.")

        groq_url = "https:\x2f\x2fapi." + "groq.com\x2fopenai\x2fv1\x2faudio\x2ftranscriptions"
        headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
        r = requests.post(groq_url, headers=headers, multipart=mp, timeout=10)
        
        if r.status_code != 200:
            print(f"[GROQ EROARE {r.status_code}] {r.text}")
            return jsonify({"text": ""})

        text = r.json().get("text", "").strip()
        ignore_list = [
            "thank you.", "thank you", "you", "bye.", "you.",
            "air traffic control tower, cleared for takeoff, runway, flight level, squawk, tarom, wizz air, lufthansa, delta, roger."
        ]
        if len(text) > 3 and text.lower() not in ignore_list:
            print(f"[WHISPER AI {airport.upper()}] >>> {text}")
            return jsonify({"text": text})

    except Exception as e:
        print(f"[AI INFO] {e}")
    finally:
        if mp:
            mp.close()
    return jsonify({"text": ""})

@app.route('/stream/<airport>')
def proxy_stream(airport):
    feed = FEEDS.get(airport)
    if not feed:
        return "Canal inexistent", 404
    url = get_active_url(feed)
    if not url:
        return "Servere ocupate", 502

    LIVE_AUDIO_BUFFER[airport] = collections.deque(maxlen=450)

    try:
        req = requests.get(url, impersonate="chrome120", stream=True, timeout=15, verify=False)
        def generate():
            try:
                for chunk in req.iter_content(chunk_size=256):
                    if chunk:
                        LIVE_AUDIO_BUFFER[airport].append(chunk)
                        yield chunk
            finally:
                req.close()
        return Response(
            stream_with_context(generate()),
            content_type="audio/mpeg",
            headers={"Cache-Control": "no-cache, no-store", "X-Accel-Buffering": "no"}
        )
    except Exception:
        URL_CACHE.pop(feed, None)
        return "Eroare conexiune", 502

if __name__ == '__main__':
    print("=== ATC COMMAND CENTER v9.2 (SECURE ENV KEY) A PORNIT ===")
    app.run(host='0.0.0.0', port=5000, threaded=True)


