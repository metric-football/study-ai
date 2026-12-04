#!/data/data/com.termux/files/usr/bin/bash
cd ~/study-ai || exit 1
if [ -f ~/study-ai/key.env ]; then
  set -a
  source ~/study-ai/key.env
  set +a
fi
pkill -f "python3.*app.py" 2>/dev/null || true
exec python3 ~/study-ai/app.py
