#!/usr/bin/env bash
set -eu
base="$(cd "$(dirname "$0")" && pwd)"
home="$(printenv CODEX_HOME || true)"
if [ -z "$home" ]; then home="$HOME/.codex"; fi
py="$(printenv AI_GENGTONGXUE_PYTHON || true)"
if [ -z "$py" ] && [ -x "$base/../.audit-env/bin/python" ]; then py="$base/../.audit-env/bin/python"; fi
if [ -z "$py" ]; then py="$home/skill-envs/ai-gengtongxue-v1/bin/python"; fi
if [ ! -x "$py" ]; then py=python3; fi
exec "$py" -B -E -s "$base/audit.py" "$@"
