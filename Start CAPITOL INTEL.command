#!/bin/zsh

# Finder can start a command with a short PATH. Include both macOS Homebrew locations.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
project_dir=${0:A:h}
python="$project_dir/.venv/bin/python"

if [[ ! -x "$python" ]]; then
  python=$(command -v python3)
fi
if [[ -z "$python" ]] || ! "$python" -B -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
  print -u2 'CAPITOL INTEL requires Python 3.12 or newer. Install Python, then open this launcher again.'
  if [[ -t 0 ]]; then read -r '?Press Return to close…'; fi
  exit 3
fi

if (( $# )); then
  exec "$python" -B "$project_dir/tools/manage.py" serve "$@"
fi

"$python" -B "$project_dir/tools/manage.py" serve
launcher_status=$?
if (( launcher_status == 3 )) && [[ -t 0 ]]; then
  print 'First-run setup downloads the project’s locked dependencies. Type SETUP and press Return to allow it.'
  read -r answer
  if [[ "$answer" == 'SETUP' ]]; then
    "$python" -B "$project_dir/tools/manage.py" serve --setup
    launcher_status=$?
  fi
fi

if (( launcher_status )) && [[ -t 0 ]]; then read -r '?Press Return to close…'; fi
exit $launcher_status
