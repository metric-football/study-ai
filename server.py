import os, hmac, requests
from flask import Flask, request, Response, send_from_directory

BASE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)
KEY = os.environ["GEMINI_API_KEY"]
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
SITE_USER = os.environ.get("SITE_USER", "")
SITE_PASS = os.environ.get("SITE_PASS", "")

def same(a, b):
    return hmac.compare_digest((a or "").encode(), b.encode())

@app.before_request
def guard():
    if not SITE_USER:
        return None
    a = request.authorization
    if a and same(a.username, SITE_USER) and same(a.password, SITE_PASS):
        return None
    return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="study"'})

@app.get("/")
def home():
    return send_from_directory(BASE, "index.html")

@app.post("/api/gemini")
def gemini():
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    r = requests.post(url, headers={"x-goog-api-key": KEY}, json=request.get_json(), timeout=120)
    return Response(r.content, status=r.status_code, content_type="application/json")

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
