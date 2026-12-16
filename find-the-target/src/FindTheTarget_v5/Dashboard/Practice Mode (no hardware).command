#!/bin/bash
# Try the dashboard on a Mac with NO hardware: 4 pretend stations driving
# around. This Mac pretends to be station 1. Close the window to stop.
cd "$(dirname "$0")" || exit 1
exec /bin/bash "./Start Dashboard.command" --simulate 4
