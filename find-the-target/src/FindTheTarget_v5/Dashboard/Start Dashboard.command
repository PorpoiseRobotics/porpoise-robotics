#!/bin/bash
# ===================================================================
#  Find the Target v5 - on a Mac, double-click this file to start the
#  dashboard. (On Windows, use "Start Dashboard.bat" instead.)
#  Leave the Terminal window open while you play. Close it to stop.
# ===================================================================
cd "$(dirname "$0")" || exit 1

# The add-ons go in a folder of their own, so they cannot upset any other
# Python program on this Mac (and newer Pythons insist on it). It is safe to
# delete: the next start makes it again, which needs the internet.
ADDONS="$HOME/.find-the-target-python"

finish() {
  echo
  read -r -p "Press Return to finish. " _
  exit "${1:-0}"
}

# ---- Find Python 3.8 or newer ----
# A Mac without Apple's developer tools has a pretend /usr/bin/python3 that
# only opens an "install tools?" window, so do not touch it in that case.
find_python() {
  local p
  for p in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
           /opt/homebrew/bin/python3 /usr/local/bin/python3 \
           "$(command -v python3)" /usr/bin/python3; do
    [ -x "$p" ] || continue
    if [ "$p" = /usr/bin/python3 ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
    if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; then
      echo "$p"
      return 0
    fi
  done
  return 1
}

if ! PY="$(find_python)"; then
  echo
  echo " Python is not installed on this Mac (or it is older than 3.8)."
  echo " 1. Go to https://www.python.org/downloads/ and install Python 3."
  echo " 2. Double-click this file again."
  finish 1
fi

# ---- The add-ons (installed once). Practice mode needs none of them. ----
case " $* " in
  *" --simulate "*) ;;
  *)
    # pyserial lets Python talk to the USB radio.
    if ! "$ADDONS/bin/python" -c "import serial" >/dev/null 2>&1; then
      echo "Installing pyserial. This needs the internet, but only the first time..."
      if ! "$PY" -m venv --clear "$ADDONS" || ! "$ADDONS/bin/python" -m pip install pyserial; then
        echo
        echo " Could not install pyserial. Connect this Mac to the internet once,"
        echo " then double-click \"Start Dashboard.command\" again."
        finish 1
      fi
    fi
    PY="$ADDONS/bin/python"
    # esptool puts programs on boards: Setup, Install a program.
    # Optional: the dashboard works without it.
    if ! "$PY" -c "import esptool" >/dev/null 2>&1; then
      echo "Installing esptool, for putting programs on boards. Needs the internet once..."
      "$PY" -m pip install esptool ||
        echo "Could not install esptool now. The dashboard still works; installing programs on boards will not."
    fi
    ;;
esac

"$PY" start_dashboard.py --open "$@"
echo
echo "The dashboard has stopped."
finish
