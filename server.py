from flask import Flask, Response, send_file, stream_with_context, jsonify
from curl_cffi import requests

app = Flask(__name__)

# Codurile canalelor active de pe LiveATC (actualizate)
FEEDS = {
    "timisoara": "lrtr",
    "otopeni_twr": "lrop2",
    "bucuresti_rdr": "lrop_rdr",
    "cluj": "lrcl_twr",
    "jfk": "kjfk9_s",
    "lax": "klax_twr_n",
    "amsterdam": "eham_app",
    "londra": "lszh_app",
    "tokyo": "rjtt_twr"
}

# Codurile ICAO pentru vremea aviatiei (METAR)
ICAO_CODES = {
    "timisoara": "LRTR",
    "otopeni_twr": "LROP",
    "bucuresti_rdr": "LROP",
    "cluj": "LRCL",
    "jfk": "KJFK",
    "lax": "KLAX",
    "amsterdam": "EHAM",
    "londra": "LSZH",
    "tokyo": "RJTT"
}

@app.route('/')
def home():
    return send_file('index.html')

def get_real_stream_url(feed_name):
    pls_url = "https:\x2f\x2fwww.liveatc.net\x2fplay\x2f" + feed_name + ".pls"
    resp = requests.get(pls_url, impersonate="chrome120", timeout=10)
    for line in resp.text.splitlines():
        if line.startswith("File1="):
            return line.split("=", 1)[1].strip()
    return "http:\x2f\x2fd.liveatc.net\x2f" + feed_name

@app.route('/metar/<airport>')
def get_metar(airport):
    icao = ICAO_CODES.get(airport)
    if not icao:
        return jsonify({"metar": "Fara date meteo"})
    try:
        url = "https:\x2f\x2faviationweather.gov\x2fapi\x2fdata\x2fmetar?ids=" + icao
        r = requests.get(url, impersonate="chrome120", timeout=8)
        text = r.text.strip()
        return jsonify({"metar": text if text else f"{icao}: Date indisponibile"})
    except Exception:
        return jsonify({"metar": f"{icao}: Eroare retea meteo"})

@app.route('/stream/<airport>')
def proxy_stream(airport):
    feed = FEEDS.get(airport)
    if not feed:
        return "Canal inexistent", 404

    try:
        stream_url = get_real_stream_url(feed)
        print(f"[{airport.upper()}] Conectat la: {stream_url}")

        req = requests.get(stream_url, impersonate="chrome120", stream=True, timeout=20)

        def generate():
            for chunk in req.iter_content(chunk_size=256):
                if chunk:
                    yield chunk

        return Response(
            stream_with_context(generate()),
            content_type="audio/mpeg",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "X-Accel-Buffering": "no"
            }
        )
    except Exception as e:
        print(f"Eroare la {airport}: {e}")
        return f"Eroare: {e}", 502

if __name__ == '__main__':
    print("=== ATC COMMAND CENTER v2.0 (TIMISOARA + RADAR + METAR) A PORNIT ===")
    app.run(host='0.0.0.0', port=5000, threaded=True)

