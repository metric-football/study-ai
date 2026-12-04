import os
import io
import re
import base64
import json
import shutil
import tempfile
import subprocess
import urllib.request
import urllib.error
from flask import Flask, render_template, request, jsonify
from pypdf import PdfReader

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024

MODES = {
    "summary": "لخّص المحتوى الدراسي التالي في نقاط واضحة ومركزة تحافظ على المعاني الأساسية دون تأليف أو إخراج معلومات خارج المحتوى.",
    "simple": "اشرح المحتوى الدراسي التالي بأسلوب بسيط ومباشر وسهل الفهم لطالب جامعي، مع الالتزام التام بما ورد فيه.",
    "quiz": "حوّل المحتوى الدراسي التالي إلى 5 أسئلة مراجعة متنوعة (اختيارات أو صح وخطأ أو سؤال قصير) مع الإجابات النموذجية بالاعتماد على المحتوى فقط."
}

def clean_api_key(raw_key: str) -> str:
    # إزالة أي مسافات أو أحرف غير ASCII قد تدخل بالخطأ عند النسخ
    return re.sub(r"[^\x21-\x7E]", "", (raw_key or "")).strip()

def extract_pdf_text(raw_bytes: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages_text = []
        for idx, page in enumerate(reader.pages, start=1):
            t = (page.extract_text() or "").strip()
            if t:
                pages_text.append(f"--- صفحة {idx} ---\n{t}")
        full_text = "\n\n".join(pages_text).strip()
        if len(full_text) > 35000:
            full_text = full_text[:35000] + "\n\n[تم اقتطاع باقي النص لحد 35,000 حرف]"
        return full_text
    except Exception:
        return ""

def pdf_to_images_b64(raw_bytes: bytes, max_pages: int = 6) -> tuple[list[str], str]:
    if not shutil.which("pdftoppm"):
        return [], "أداة pdftoppm غير مثبتة. نفّذ: pkg install -y poppler"

    with tempfile.TemporaryDirectory() as tmpdir:
        pdf_path = os.path.join(tmpdir, "input.pdf")
        out_prefix = os.path.join(tmpdir, "page")
        with open(pdf_path, "wb") as f:
            f.write(raw_bytes)

        cmd = [
            "pdftoppm",
            "-png",
            "-r", "120",
            "-f", "1",
            "-l", str(max_pages),
            pdf_path,
            out_prefix,
        ]
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=40)
        except Exception as e:
            return [], f"تعذر تحويل صفحات الـ PDF إلى صور: {e}"

        png_files = sorted(
            fn for fn in os.listdir(tmpdir)
            if fn.startswith("page") and fn.endswith(".png")
        )
        images_b64 = []
        for fn in png_files[:max_pages]:
            p = os.path.join(tmpdir, fn)
            with open(p, "rb") as img_f:
                images_b64.append(base64.b64encode(img_f.read()).decode("ascii"))

        if not images_b64:
            return [], "لم يتمكن من استخراج أي صور من صفحات ملف الـ PDF."
        return images_b64, ""

def call_gemini(extra_text: str, pdf_text: str, pdf_images_b64: list[str], mode: str) -> str:
    api_key = clean_api_key(os.environ.get("GEMINI_API_KEY", ""))
    if not api_key:
        return (
            "تنبيه: لم يتم ضبط متغير البيئة GEMINI_API_KEY بشكل صحيح.\n"
            "تأكد من نسخ المفتاح الإنجليزي فقط بدون مسافات أو رموز غريبة:\n"
            "export GEMINI_API_KEY=\"AIzaSy...\" && python3 ~/study-ai/app.py"
        )

    instruction = MODES.get(mode, MODES["summary"])
    prompt_parts = [instruction]

    if pdf_text:
        prompt_parts.append(f"محتوى ملف PDF:\n{pdf_text}")
    elif pdf_images_b64:
        prompt_parts.append(
            f"مرفق {len(pdf_images_b64)} صفحة مصورة من ملف PDF الدراسي. اقرأ النصوص الموجودة في الصور بدقة وأجب حسب المطلوب دون تأليف."
        )

    if extra_text:
        prompt_parts.append(f"ملاحظات أو نص إضافي:\n{extra_text}")

    parts = [{"text": "\n\n".join(prompt_parts)}]
    for b64_img in pdf_images_b64:
        parts.append({
            "inline_data": {
                "mime_type": "image/png",
                "data": b64_img,
            }
        })

    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    payload = {"contents": [{"parts": parts}]}

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            candidates = data.get("candidates", [])
            if not candidates:
                return "لم يتم استلام رد من النموذج، جرّب تقليل عدد الصفحات أو إعادة المحاولة."
            out_parts = candidates[0].get("content", {}).get("parts", [])
            return "\n".join(p.get("text", "") for p in out_parts if "text" in p).strip() or "الرد فارغ."
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        return f"خطأ في الاتصال بالخدمة ({e.code}): {err_body[:300]}"
    except Exception as e:
        return f"حدث خطأ أثناء المعالجة: {e}"

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/process", methods=["POST"])
def process_text():
    extra_text = (request.form.get("text") or "").strip()
    mode = (request.form.get("mode") or "summary").strip()
    pdf_file = request.files.get("pdf_file")

    pdf_text = ""
    pdf_images_b64 = []

    if pdf_file and pdf_file.filename:
        if not pdf_file.filename.lower().endswith(".pdf"):
            return jsonify({"ok": False, "error": "من فضلك اختر ملفاً بصيغة PDF فقط."}), 400
        raw_bytes = pdf_file.read()
        pdf_text = extract_pdf_text(raw_bytes)
        if not pdf_text:
            pdf_images_b64, err = pdf_to_images_b64(raw_bytes, max_pages=6)
            if err:
                return jsonify({"ok": False, "error": err}), 400

    if not extra_text and not pdf_text and not pdf_images_b64:
        return jsonify({"ok": False, "error": "ارفع ملف PDF أو اكتب نصاً دراسياً أولاً."}), 400

    result = call_gemini(extra_text, pdf_text, pdf_images_b64, mode)
    return jsonify({"ok": True, "result": result})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
