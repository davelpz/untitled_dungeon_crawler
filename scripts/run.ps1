# Start the Blade & Sorcery table on Windows. Run from the repo root:  .\scripts\run.ps1
# First time only:  py -3.12 -m venv .venv ; .\.venv\Scripts\pip install -r requirements-dev.lock ; .\.venv\Scripts\pip install -e . --no-deps
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
# --host 0.0.0.0: other computers on the home network can open the board too (the server prints the address).
# There is no password and /mcp shows the quest's secrets, so use it only on a network you trust.
& .\.venv\Scripts\python.exe -m hqgm --host 0.0.0.0 --open @args
