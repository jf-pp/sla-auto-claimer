#!/usr/bin/env sh
# Prepara el entorno virtual reproducible (.venv) para SLA Auto-Claimer en Linux/macOS.
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(dirname -- "$SCRIPT_DIR")"
cd "$REPO_ROOT"

resolve_python() {
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null 2>&1; then
            if "$candidate" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >/dev/null 2>&1; then
                echo "$candidate"
                return 0
            fi
        fi
    done
    echo "Error: se requiere Python >= 3.11 instalado." >&2
    return 1
}

if [ ! -x ".venv/bin/python" ]; then
    PYTHON_BIN="$(resolve_python)"
    echo "Creando entorno virtual .venv usando: $PYTHON_BIN"
    "$PYTHON_BIN" -m venv .venv
else
    echo "Entorno virtual .venv ya existe."
fi

echo "Instalando dependencias desde requirements.txt..."
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

echo ""
echo "Entorno listo. Comandos oficiales:"
echo "  Ejecutar tests : .venv/bin/python -m unittest discover -s tests -v"
echo "  Iniciar app    : .venv/bin/python main.py"
