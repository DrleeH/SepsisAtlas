# Sepsis Atlas web

English mRNA atlas UI for `sepsis_mrna.duckdb`.

```bash
cd web
./start.sh
```

- Site: http://127.0.0.1:5173
- API: http://127.0.0.1:8765/api/stats

First-time setup:

```bash
uv venv --python python3.13 .venv
uv pip install --python .venv/bin/python -r backend/requirements.txt
cd frontend && npm install
```
