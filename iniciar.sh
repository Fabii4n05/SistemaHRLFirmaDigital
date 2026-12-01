#!/usr/bin/env bash
# Mac / Linux
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -q -r requirements.txt
[ -f .env ] || cp .env.example .env
if ! grep -qE "^(DNI|RENIEC)_API_TOKEN=.+" .env; then
  read -p "La consulta de DNI no tiene token. ¿Configurarla ahora? (s/N): " r
  [ "$r" = "s" ] && python configurar_api_dni.py
fi
python seed.py || exit 1
python app.py
