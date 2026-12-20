import re
from flask import Flask, Response, send_file, stream_with_context, jsonify
from curl_cffi import requests

app = Flask(__name__)

AIRPORTS = {
    "otopeni_twr": {"icao": "LROP", "feed": "lrop2"},
    "otopeni_all": {"icao": "LROP", "feed": "lrop"},
    "bucuresti_rdr": {"icao": "LROP", "feed": "lrop_rdr"},
    "timisoara": {"icao": "LRTR", "feed": "lrtr"},
    "dublin": {"icao": "EIDW", "feed": "eidw3"},
    "zurich": {"icao": "LSZH", "feed": "lszh_twr"},
    "frankfurt": {"icao": "EDDF", "feed": "eddf_twr"},
    "prague": {"icao": "LKPR", "feed": "lkpr_twr"},
    "warsaw": {"icao": "EPWA", "feed": "epwa_twr"},
    "jfk": {"icao": "KJFK", "feed": "kjfk_twr"},
    "lax": {"icao": "KLAX", "feed": "klax3"},
    "atlanta": {"icao": "KATL", "feed": "katl_twr"},
    "chicago": {"icao": "KORD", "feed": "kord_twr"},
    "toronto": {"icao": "CYYZ", "feed": "cyyz_twr"},
    "tokyo": {"icao": "RJTT", "feed": "rjtt_twr"},
    "sydney": {"icao": "YSSY", "feed": "yssy_twr"}
}

URL_CACHE = {}

ATC_HEADERS = {
    "Referer": "https:\x2f\x2fwww.liveatc.net\x2f",
    "Origin": "https:\x2f\x2fwww.liveatc.net",
    "Icy-MetaData": "0"
}

@app.route('/')
def home():
    return send_file('index.html')

def decode_metar(raw):
    if not raw or "unavailable" in raw.lower() or "error" in raw.lower():
        return "Weather data temporarily unavailable."
    parts = []
    w = re.search(r'\b(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?KT\b', raw)
    if w:
        dir_str = "variable" if w.group(1) == "VRB" else f"from {w.group(1)}°"
        kmh = round(int(w.group(2)) * 1.852)
        gust = f" (gusts {round(int(w.group(3))*1.852)} km/h)" if w.group(3) else ""
        parts.append(f"💨 Wind: {kmh} km/h {dir_str}{gust}")
    if " 9999 " in raw or "CAVOK" in raw:
        parts.append("👁️ Visibility: >10 km (Clear)")
    else:
        v = re.search(r'\b(\d{4})\b', raw)
        if v and int(v.group(1)) < 9999:
            parts.append(f"👁️ Visibility: {v.group(1)} m")
    t = re.search(r'\b(M?\d{2})/(M?\d{2})\b', raw)
    if t:
        parts.append(f"🌡️ Temp: {t.group(1).replace('M', '-')}°C (Dew: {t.group(2).replace('M', '-')}°C)")
    q = re.search(r'\bQ(\d{4})\b', raw)
    if q:
        parts.append(f"🧭 QNH: {q.group(1)} hPa")
    else:
        a = re.search(r'\bA(\d{4})\b', raw)
        if a:
            parts.append(f"🧭 QNH: {round(int(a.group(1)) / 100 * 33.8639)} hPa")
    return " | ".join(parts) if parts else "Normal flight conditions"

def discover_feeds_for_icao(icao):
    found = []
    try:
        search_url = "https:\x2f\x2fwww.liveatc.net\x2fsearch\x2f?icao=" + icao.lower()
        r = requests.get(search_url, headers=ATC_HEADERS, impersonate="chrome120", timeout=6)
        for m in re.findall(r'/play/([a-zA-Z0-9_]+)\.pls', r.text):
            if m not in found:
                found.append(m)
    except Exception:
        pass
    return found

def test_and_open_stream(url):
    try:
        req = requests.get(url, headers=ATC_HEADERS, impersonate="chrome120", stream=True, timeout=4, verify=False)
        if req.status_code == 200:
            iterator = req.iter_content(chunk_size=512)
            first_chunk = next(iterator, None)
            if first_chunk and len(first_chunk) > 64:
                return req, first_chunk, iterator
        req.close()
    except Exception:
        pass
    return None, None, None
def find_working_atc_stream(airport_key):
    info = AIRPORTS.get(airport_key)
    if info:
        primary_feed = info["feed"]
        icao = info["icao"]
    else:
        icao = airport_key.upper()
        primary_feed = airport_key.lower() + "_twr"

    if airport_key in URL_CACHE:
        req, first_chunk, iterator = test_and_open_stream(URL_CACHE[airport_key])
        if req:
            return req, first_chunk, iterator
        URL_CACHE.pop(airport_key, None)

    feeds_to_try = [primary_feed, icao.lower(), icao.lower() + "1", icao.lower() + "2", icao.lower() + "3"]
    for f in discover_feeds_for_icao(icao):
        if f not in feeds_to_try:
            feeds_to_try.append(f)

    mirrors = [
        "http:\x2f\x2fd.liveatc.net\x2f",
        "http:\x2f\x2fs1-bos.liveatc.net\x2f",
        "http:\x2f\x2fs1-lax.liveatc.net\x2f",
        "http:\x2f\x2fs1-fmt2.liveatc.net\x2f",
        "http:\x2f\x2fs1-dal.liveatc.net\x2f",
        "http:\x2f\x2fs1-atl.liveatc.net\x2f",
        "http:\x2f\x2fs1-ewr.liveatc.net\x2f",
        "http:\x2f\x2fs1-nyc.liveatc.net\x2f",
        "http:\x2f\x2fs1-lon.liveatc.net\x2f"
    ]

    for feed_name in feeds_to_try:
        candidates = []
        pls_url = "https:\x2f\x2fwww.liveatc.net\x2fplay\x2f" + feed_name + ".pls"
        try:
            resp = requests.get(pls_url, headers=ATC_HEADERS, impersonate="chrome120", timeout=4)
            for line in resp.text.splitlines():
                if line.startswith("File1="):
                    candidates.append(line.split("=", 1)[1].strip())
        except Exception:
            pass

        for m in mirrors:
            candidates.append(m + feed_name)

        for url in candidates:
            req, first_chunk, iterator = test_and_open_stream(url)
            if req:
                URL_CACHE[airport_key] = url
                print(f"[STREAM ACTIV] {airport_key} -> {url}")
                return req, first_chunk, iterator

    return None, None, None

@app.route('/lookup/<icao>')
def lookup_icao(icao):
    code = icao.strip().upper()
    if len(code) != 4:
        return jsonify({"ok": False})
    try:
        url = f"https:\x2f\x2faviationweather.gov\x2fapi\x2fdata\x2fmetar?ids={code}&format=json"
        r = requests.get(url, impersonate="chrome120", timeout=6, verify=False)
        data = r.json()
        if data and len(data) > 0:
            item = data[0]
            return jsonify({
                "ok": True,
                "icao": code,
                "name": item.get("name", code + " Airport"),
                "lat": item.get("lat", 45.0),
                "lon": item.get("lon", 25.0)
            })
    except Exception:
        pass
    return jsonify({"ok": False})

@app.route('/metar/<airport>')
def get_metar(airport):
    info = AIRPORTS.get(airport)
    icao = info["icao"] if info else airport.upper()
    try:
        url = "https:\x2f\x2faviationweather.gov\x2fapi\x2fdata\x2fmetar?ids=" + icao
        r = requests.get(url, impersonate="chrome120", timeout=6, verify=False)
        raw = r.text.strip()
        if not raw:
            return jsonify({"raw": f"{icao}: Data unavailable", "decoded": ""})
        return jsonify({"raw": raw, "decoded": decode_metar(raw)})
    except Exception:
        return jsonify({"raw": f"{icao}: Weather network error", "decoded": ""})

@app.route('/traffic/<lat>/<lon>')
def get_traffic_data(lat, lon):
    aircraft_list = []
    emergencies = []
    try:
        url1 = f"https:\x2f\x2fapi.airplanes.live\x2fv2\x2fpoint\x2f{lat}\x2f{lon}\x2f80"
        r1 = requests.get(url1, impersonate="chrome120", timeout=5)
        if r1.status_code == 200:
            raw_ac = r1.json().get("ac", [])
            for a in raw_ac:
                alt = a.get("alt_baro", 0)
                alt_num = 0 if alt == "ground" else int(alt) if str(alt).isdigit() else 99999
                sq = str(a.get("squawk", ""))
                cs = str(a.get("flight", "")).strip() or str(a.get("r", "N/A")).strip()
                item = {
                    "callsign": cs,
                    "type": a.get("t", "---"),
                    "alt": "GND" if alt == "ground" else f"{alt_num} ft",
                    "alt_num": alt_num,
                    "spd": round(a.get("gs", 0)),
                    "squawk": sq,
                    "lat": a.get("lat"),
                    "lon": a.get("lon")
                }
                aircraft_list.append(item)
                if sq in ["7700", "7600", "7500"]:
                    emergencies.append(item)
            aircraft_list.sort(key=lambda x: x["alt_num"])
            return jsonify({"count": len(aircraft_list), "aircraft": aircraft_list[:25], "emergencies": emergencies})
    except Exception:
        pass

    try:
        la, lo = float(lat), float(lon)
        url2 = f"https:\x2f\x2fopensky-network.org\x2fapi\x2fstates\x2fall?lamin={la-1.2}&lomin={lo-1.5}&lamax={la+1.2}&lomax={lo+1.5}"
        r2 = requests.get(url2, impersonate="chrome120", timeout=6)
        if r2.status_code == 200:
            states = r2.json().get("states") or []
            for s in states:
                alt_ft = round((s[7] or 0) * 3.28084)
                sq = str(s[14] or "")
                cs = str(s[1] or "N/A").strip()
                item = {
                    "callsign": cs,
                    "type": "ADS-B",
                    "alt": "GND" if s[8] else f"{alt_ft} ft",
                    "alt_num": 0 if s[8] else alt_ft,
                    "spd": round((s[9] or 0) * 1.94384),
                    "squawk": sq,
                    "lat": s[6],
                    "lon": s[5]
                }
                aircraft_list.append(item)
                if sq in ["7700", "7600", "7500"]:
                    emergencies.append(item)
            aircraft_list.sort(key=lambda x: x["alt_num"])
            return jsonify({"count": len(aircraft_list), "aircraft": aircraft_list[:25], "emergencies": emergencies})
    except Exception:
        pass

    return jsonify({"count": "--", "aircraft": [], "emergencies": []})

@app.route('/stream/<airport>')
def proxy_stream(airport):
    req, first_chunk, iterator = find_working_atc_stream(airport)
    if not req:
        return "Feeds currently offline", 502

    def generate():
        try:
            yield first_chunk
            for chunk in iterator:
                if chunk:
                    yield chunk
        finally:
            req.close()

    return Response(
        stream_with_context(generate()),
        content_type="audio/mpeg",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no"
        }
    )

if __name__ == '__main__':
    print("=== COZZI'S ATC COMMAND v15.0 (1000% STREAM VERIFIER) A PORNIT ===")
    app.run(host='0.0.0.0', port=5000, threaded=True)

