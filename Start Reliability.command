#!/bin/zsh
set -e
cd "${0:A:h}"
if ! command -v uv >/dev/null 2>&1; then
  export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "Install uv first: https://docs.astral.sh/uv/getting-started/installation/"
  exit 1
fi
exec uv run --locked --no-default-groups python -m streamlit run app.py --server.address 127.0.0.1
