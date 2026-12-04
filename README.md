# Sepsis Atlas

Website and build scripts for [Sepsis Atlas](https://sepsisatlas.com), version 0.2.1.
The code in this repository is released under the MIT licence. The database is not included.

The read-only warehouse is `sepsis_expr_offline.duckdb`. Place it in the repository root, or set `SEPSIS_DUCKDB` to its path. The file served by the website holds 380 datasets, 11,570 samples, and 1,086 analyses.

## Run the website

```bash
cd web
uv venv --python python3.13 .venv
uv pip install --python .venv/bin/python -r backend/requirements.txt
cd frontend && npm install && cd ..
./start.sh
```

The site is at <https://sepsisatlas.com> and the API is at <https://sepsisatlas.com/api/stats>.

Gene-page summaries and clinical annotations are read from `data/` beside this repository. Those files are part of the data release, not this code repository.

## Rebuild the warehouse

The build scripts read two environment variables and do not contain a machine-specific default:

```bash
export HAODOC_ROOT=/path/to/project
export SEPSIS_WAREHOUSE=/path/to/Sepsis_MappedSymbol
```

`code/05_build_offline_expr.R` writes `sepsis_expr_offline.duckdb`. Input matrices were organised under one schema and were not uniformly reprocessed from raw reads.
