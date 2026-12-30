#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

usage() {
    printf '用法：%s {static|unit|full|performance <统计文件>}\n' "$0" >&2
    exit 2
}
[[ $# -eq 1 || ($# -eq 2 && $1 == performance) ]] || usage

python_run() {
    if [[ -n "${CHECK_PYTHON:-}" ]]; then
        "$CHECK_PYTHON" "$@"
    else
        uv run --locked python "$@"
    fi
}

static() {
    local interpreter
    interpreter=$(python_run -c 'import sys; print(sys.executable, end="")')
    python_run -m ruff check backend tests scripts/performance_records.py scripts/evaluate_ingestion.py
    python_run -m ruff format --check --exclude tests/contracts backend tests scripts/performance_records.py scripts/evaluate_ingestion.py
    python_run -m pyright --pythonpath "$interpreter"
    npm --prefix frontend run static
}

unit() {
    local run_temp
    run_temp=$(mktemp -d -t relationship-check-XXXXXXXX)
    export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
    if python_run -m pytest --basetemp "$run_temp/pytest"; then
        python_run -c 'import pathlib, shutil, sys, tempfile
path = pathlib.Path(sys.argv[1]).resolve()
if path.parent != pathlib.Path(tempfile.gettempdir()).resolve() or not path.name.startswith("relationship-check-"):
    raise SystemExit("pytest 临时目录超出本次运行范围")
shutil.rmtree(path)' "$run_temp"
    else
        local result=$?
        printf 'pytest 诊断目录：%s\n' "$run_temp" >&2
        return "$result"
    fi
    npm --prefix frontend run unit
}

full() {
    static
    unit
    npm --prefix frontend run build
    if [[ -n "${APP_CHROME_EXECUTABLE:-}" || "${APP_E2E_REQUIRED:-0}" == 1 ]]; then
        if [[ -z "${CHECK_PYTHON:-}" ]]; then
            CHECK_PYTHON=$(python_run -c 'import sys; print(sys.executable)')
            export CHECK_PYTHON
        fi
        npm --prefix frontend run e2e
    else
        printf 'SKIP 浏览器回归。通过 APP_CHROME_EXECUTABLE 指定 Chrome，或安装 Playwright Chromium 后设置 APP_E2E_REQUIRED=1。\n'
    fi
}

case "$1" in
    static) static ;;
    unit) unit ;;
    full) full ;;
    performance) [[ $# -eq 2 ]] || usage; python_run -m tests.deployment_smoke --performance-json "$2" ;;
    *) usage ;;
esac
