#!/data/data/com.fxc.ai/files/usr/bin/bash
# Run the bot locally (sources .env for secrets)
cd "$(dirname "$0")"
set -a
[ -f .env ] && . ./.env
set +a
exec python3 bot.py
