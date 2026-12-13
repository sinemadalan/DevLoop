#!/bin/sh
set -eu
repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
. "$repo_dir/scripts/backend-env.sh"
backend_python
cd "$backend_dir"
exec "$python" "$repo_dir/scripts/reset_data.py" "$@"
