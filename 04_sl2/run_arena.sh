#!/usr/bin/env bash
set -e

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="${PROJECT_ROOT}/backend${PYTHONPATH:+:${PYTHONPATH}}"

# Load local DeepSeek & companion defaults when present without exposing keys.
DS_ENV_FILE="${SL2_DS_ENV_FILE:-/home/master/data/api/ds.env}"
if [[ -r "${DS_ENV_FILE}" ]]; then
    while IFS='=' read -r key value; do
        key="${key%%[[:space:]]*}"
        [[ -z "${key}" || "${key}" == \#* ]] && continue
        value="${value%$'\r'}"
        value="${value#\"}"
        value="${value%\"}"
        value="${value#\'}"
        value="${value%\'}"
        case "${key}" in
            API_BASE_URL) [[ -z "${SL2_ARENA_LLM_BASE_URL:-}" ]] && export SL2_ARENA_LLM_BASE_URL="${value}" ;;
            API_MODEL)    [[ -z "${SL2_ARENA_LLM_MODEL:-}" ]] && export SL2_ARENA_LLM_MODEL="${value}" ;;
            API_KEY)      [[ -z "${SL2_ARENA_LLM_API_KEY:-}" ]] && export SL2_ARENA_LLM_API_KEY="${value}" ;;
        esac
    done < "${DS_ENV_FILE}"
fi
export SL2_ARENA_LLM_PERSONA="${SL2_ARENA_LLM_PERSONA:-whale_musume}"
export SL2_COMPANION_ENABLED="${SL2_COMPANION_ENABLED:-1}"
if [[ -z "${SL2_VOICE_PROVIDER:-}" ]]; then
    if [[ -r "${SL2_DOUBAO_TTS_ENV_FILE:-/home/master/data/api/doubao_tts.env}" ]]; then
        export SL2_VOICE_PROVIDER="doubao_tts"
    else
        export SL2_VOICE_PROVIDER="off"
    fi
fi
export SL2_VOICE_MODE="${SL2_VOICE_MODE:-every}"
export SL2_DOUBAO_VOICE="${SL2_DOUBAO_VOICE:-zh_female_sajiaoxuemei_uranus_bigtts}"

if [[ -z "${DOTNET_ROOT:-}" ]]; then
    for candidate in "${PROJECT_ROOT}/toolchains/dotnet/9.0" "${PROJECT_ROOT}/../../../toolchains/dotnet/9.0" /home/master/data/workspace/toolchains/dotnet/9.0; do
        if [[ -x "${candidate}/dotnet" ]]; then
            export DOTNET_ROOT="$(cd -- "${candidate}" && pwd)"
            break
        fi
    done
fi

cd "${PROJECT_ROOT}"
if [[ -n "${SL2_ARENA_PYTHON:-}" ]]; then
    PYTHON_CANDIDATES=("${SL2_ARENA_PYTHON}")
else
    PYTHON_CANDIDATES=("${PROJECT_ROOT}/.venv/bin/python" "${PROJECT_ROOT}/backend/.venv/bin/python")
    if [[ -n "${VIRTUAL_ENV:-}" ]]; then
        PYTHON_CANDIDATES+=("${VIRTUAL_ENV}/bin/python")
    fi
    PYTHON_CANDIDATES+=(python3.12 python3 python)
fi

for candidate in "${PYTHON_CANDIDATES[@]}"; do
    if ! command -v "${candidate}" >/dev/null 2>&1; then
        continue
    fi
    if "${candidate}" -c 'import sys, fastapi, uvicorn; raise SystemExit(sys.version_info < (3, 12) or sys.version_info >= (3, 13))' >/dev/null 2>&1; then
        exec "${candidate}" -m sl2_arena.desktop "$@"
    fi
done

echo "Arena requires Python 3.12 with fastapi and uvicorn. Install backend dependencies in .venv or set SL2_ARENA_PYTHON." >&2
exit 1
