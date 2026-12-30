#!/usr/bin/env bash
# Run ON THE SERVER (as ubuntu, from /home/ubuntu) after copying the new files.
# Installs the agent workflow packages into the existing venv, checks memory
# and imports, then restarts the API and the research worker -- but only
# outside market hours (09:00-15:40 IST on weekdays), so trading is never touched.
#
#   bash install-agents.sh            # install + verify + restart (after the close)
#   bash install-agents.sh --check    # verify only, change nothing
set -euo pipefail
cd /home/ubuntu
PY=/home/ubuntu/.venv/bin/python

hm=$(TZ=Asia/Kolkata date +%H%M); dow=$(TZ=Asia/Kolkata date +%u)
if [ "$dow" -le 5 ] && [ "$hm" -ge 0900 ] && [ "$hm" -lt 1540 ]; then
  echo "Market hours (IST $hm): not installing or restarting anything now. Run again after 15:40."; exit 1
fi

echo "== memory before"; free -m | head -2
if [ "${1:-}" != "--check" ]; then
  $PY -m pip install --no-cache-dir -r requirements-agents.txt
fi

echo "== imports"
$PY - <<'EOF'
import importlib.metadata as m
for p in ("langgraph", "langgraph-checkpoint-sqlite", "langchain-core", "langchain-anthropic", "anthropic"):
    print(f"  {p} {m.version(p)}")
import sys; sys.path.insert(0, ".")
import sf_graph, sf_llm, sf_crew, sf_research as RS
print("  graph runtime available:", sf_graph.available())
print("  providers:", {k: v["detail"] for k, v in RS.provider_status().items()})
EOF

[ "${1:-}" = "--check" ] && exit 0
sudo systemctl restart options-api options-futures-research
sleep 5
systemctl is-active options-api options-futures-research
echo "== memory after"; free -m | head -2
$PY sf_crew.py status | head -12
echo "Done. Check the crew any time with: ~/.venv/bin/python sf_crew.py status"
