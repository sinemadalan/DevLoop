# Shared entry point for the host-side scripts.
backend_python() {
    backend_dir=$repo_dir/backend
    python=$backend_dir/.venv/bin/python
    if [ ! -x "$python" ]; then
        python3 -c 'import sys; sys.exit("Python 3.11 veya üzeri gerekiyor.") if sys.version_info < (3, 11) else None'
        python3 -m venv "$backend_dir/.venv"
    fi
    if ! cmp -s "$backend_dir/requirements.txt" "$backend_dir/.venv/.devloop-requirements"; then
        "$python" -m pip --disable-pip-version-check install -r "$backend_dir/requirements.txt"
        cp "$backend_dir/requirements.txt" "$backend_dir/.venv/.devloop-requirements"
    fi
}
