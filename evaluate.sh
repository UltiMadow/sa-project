#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
python_bin=${SA_PYTHON:-python3}
venv_dir=${SA_VENV_DIR:-build/venv}
venv_python="$venv_dir/bin/python"

if [[ ! -x "$venv_python" ]] || ! "$venv_python" -m pip --version >/dev/null 2>&1; then
    if ! "$python_bin" -m venv "$venv_dir"; then
        printf 'Python 3.10+ with venv is required. On Ubuntu/Debian, install python3-venv or set SA_PYTHON.\n' >&2
        exit 1
    fi
fi

"$venv_python" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
"$venv_python" -c 'import sys, z3; print("Python", sys.version.split()[0], "| Z3", z3.get_full_version())'
"$venv_python" -m unittest discover -s tests -v

for example in scaled_counter sheared_counter; do
    for mode in fixed updates guard guard-branch syntax disjunctive adaptive adaptive-linear; do
        printf '\n%s / %s\n' "$example" "$mode"
        "$venv_python" -m loopinv "examples/$example.json" --mode "$mode"
    done
done

printf '\nwrong_assertion / guard\n'
"$venv_python" -m loopinv examples/wrong_assertion.json

for mode in adaptive adaptive-linear; do
    printf '\nlinear_counter / %s\n' "$mode"
    "$venv_python" -m loopinv examples/linear_counter.json --mode "$mode"
done

printf '\nscaled_counter / updates / direct enumeration\n'
"$venv_python" -m loopinv examples/scaled_counter.json --mode updates --search enumerate

printf '\nsheared_counter / guard / exported checks\n'
"$venv_python" -m loopinv examples/sheared_counter.json --proof-dir build/proof/sheared_counter
