#!/usr/bin/env bash
# Sobe o Tabletop em desenvolvimento (Linux, macOS ou Git Bash no Windows).
# Uso: ./run.sh [porta]     (padrão: 8000)
set -euo pipefail
cd "$(dirname "$0")"

PORT="${1:-8000}"

# 1) Python 3.12+ (testa de verdade cada candidato: no Windows, "python3" pode ser só um
#    atalho da Microsoft Store que existe mas não executa)
PY=""
for candidate in python3 python py; do
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' >/dev/null 2>&1; then
    PY="$candidate"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.12+ não encontrado. Instale-o e tente de novo." >&2
  exit 1
fi

# 2) Ambiente virtual (Windows usa .venv/Scripts, os demais .venv/bin)
if [ ! -d .venv ]; then
  echo ">> Criando ambiente virtual (.venv)..."
  "$PY" -m venv .venv
fi
if [ -x .venv/Scripts/python.exe ]; then VPY=.venv/Scripts/python.exe; else VPY=.venv/bin/python; fi

# 3) Dependências (reinstala só quando o requirements.txt muda)
STAMP=.venv/.requirements.stamp
if [ ! -f "$STAMP" ] || [ requirements.txt -nt "$STAMP" ]; then
  echo ">> Instalando dependências..."
  "$VPY" -m pip install -q --upgrade pip
  "$VPY" -m pip install -q -r requirements.txt
  touch "$STAMP"
fi

# 4) Configuração (.env)
if [ ! -f .env ]; then
  echo ">> Criando .env a partir de .env.example (modo desenvolvimento, banco SQLite local)..."
  sed -e 's#^DATABASE_URL=.*#DATABASE_URL=#' .env.example > .env
  echo "   Para usar o Supabase, edite o .env e preencha DATABASE_URL com a senha do banco."
elif grep -Eq '^DATABASE_URL=.*YOUR-DATABASE-PASSWORD' .env; then
  echo "O .env ainda tem [YOUR-DATABASE-PASSWORD] no DATABASE_URL." >&2
  echo "Troque pela senha do banco, ou deixe DATABASE_URL vazio para usar SQLite local." >&2
  exit 1
fi

# 5) Banco e servidor
echo ">> Aplicando migrações..."
"$VPY" manage.py migrate --noinput

echo ">> Tabletop em http://localhost:${PORT}/   (Ctrl+C para parar)"
exec "$VPY" manage.py runserver "0.0.0.0:${PORT}"
