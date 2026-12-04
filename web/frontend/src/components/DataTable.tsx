import { ReactNode, useEffect, useMemo, useState } from "react";

type Col<T> = {
  key: string;
  label: string;
  numeric?: boolean;
  gene?: boolean;
  note?: boolean;
  wrap?: boolean;
  clip?: boolean;
  preview?: boolean;
  filter?: boolean;
  render?: (row: T) => ReactNode;
  text?: (row: T) => string;
  placeholder?: string;
  compare?: ">" | "<";
  exact?: boolean;
};

type Props<T> = {
  rows: T[];
  columns: Col<T>[];
  sort?: string;
  dir?: string;
  onSort?: (key: string) => void;
  page?: number;
  pages?: number;
  total?: number;
  onPage?: (p: number) => void;
  wrapTable?: boolean;
  pageSize?: number;
  fit?: boolean;
  columnTools?: boolean;
  highlightSig?: boolean;
  presetFilter?: { key: string; value: string; seq: number; anyOf?: string[] } | null;
};

function cellText<T extends Record<string, unknown>>(row: T, col: Col<T>): string {
  if (col.text) return col.text(row);
  const raw = row[col.key];
  if (raw == null || raw === "") return "";
  return String(raw);
}

function numericReady(query: string): number | null {
  const q = query.trim();
  if (!q || q === "-" || q === "." || q.endsWith(".") || /[eE][+-]?$/.test(q)) return null;
  const x = Number(q);
  return Number.isFinite(x) ? x : null;
}

export default function DataTable<T extends Record<string, unknown>>({
  rows,
  columns,
  sort,
  dir,
  onSort,
  page,
  pages,
  total,
  onPage,
  wrapTable,
  pageSize,
  fit,
  columnTools,
  highlightSig = true,
  presetFilter,
}: Props<T>) {
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [ops, setOps] = useState<Record<string, ">" | "<">>({});
  const [localPage, setLocalPage] = useState(1);
  const [anyOf, setAnyOf] = useState<{ key: string; ids: string[] } | null>(null);
  const activeSort = columnTools ? sortKey : sort;
  const activeDir = columnTools ? sortDir : dir;

  useEffect(() => {
    if (!presetFilter) return;
    if (presetFilter.anyOf) {
      setAnyOf(presetFilter.anyOf.length ? { key: presetFilter.key, ids: presetFilter.anyOf } : null);
      setFilters((prev) => ({
        ...prev,
        [presetFilter.key]: presetFilter.anyOf!.length === 1 ? presetFilter.anyOf![0] : "",
      }));
      return;
    }
    setAnyOf(null);
    setFilters((prev) => ({ ...prev, [presetFilter.key]: presetFilter.value }));
  }, [presetFilter]);

  function editFilter(key: string, value: string) {
    if (anyOf?.key === key) setAnyOf(null);
    setFilters((prev) => ({ ...prev, [key]: value }));
  }

  function toggleSort(key: string) {
    if (!columnTools) {
      onSort?.(key);
      return;
    }
    if (sortKey !== key) {
      setSortKey(key);
      setSortDir("asc");
      return;
    }
    if (sortDir === "asc") setSortDir("desc");
    else {
      setSortKey(null);
      setSortDir("asc");
    }
  }

  const body = useMemo(() => {
    let next = rows;
    const named = columns.some((c) => c.filter);
    if (named && !columnTools) {
      const active = Object.entries(filters).filter(([key, q]) => q.trim() && columns.find((c) => c.key === key)?.filter);
      if (active.length) {
        next = rows.filter((row) =>
          active.every(([key, q]) => {
            const col = columns.find((c) => c.key === key);
            return cellText(row, col || { key, label: key }).toLowerCase().includes(q.trim().toLowerCase());
          }),
        );
      }
    }
    if (columnTools) {
      if (anyOf?.ids.length) {
        const key = anyOf.key;
        const col = columns.find((c) => c.key === key);
        const ids = new Set(anyOf.ids.map((id) => id.toLowerCase()));
        next = next.filter((row) => ids.has(cellText(row, col || { key, label: key }).toLowerCase()));
      }
      const active = Object.entries(filters).filter(([, q]) => q.trim());
      if (active.length) {
        next = next.filter((row) =>
          active.every(([key, q]) => {
            const col = columns.find((c) => c.key === key);
            if (col?.exact) {
              return cellText(row, col).toLowerCase() === q.trim().toLowerCase();
            }
            if (col?.numeric) {
              const x = numericReady(q);
              if (x == null) return true;
              const n = Number(row[key]);
              if (row[key] == null || row[key] === "" || !Number.isFinite(n)) return false;
              const op = ops[key] || col.compare || ">";
              return op === ">" ? n > x : n < x;
            }
            return cellText(row, col || { key, label: key }).toLowerCase().includes(q.trim().toLowerCase());
          }),
        );
      }
      if (sortKey) {
        const col = columns.find((c) => c.key === sortKey);
        const numeric = !!col?.numeric;
        next = [...next].sort((a, b) => {
          const av = a[sortKey];
          const bv = b[sortKey];
          let cmp = 0;
          if (numeric) {
            const an = Number(av);
            const bn = Number(bv);
            const aOk = Number.isFinite(an);
            const bOk = Number.isFinite(bn);
            if (!aOk && !bOk) cmp = 0;
            else if (!aOk) cmp = 1;
            else if (!bOk) cmp = -1;
            else cmp = an - bn;
          } else {
            cmp = cellText(a, col || { key: sortKey, label: sortKey }).localeCompare(
              cellText(b, col || { key: sortKey, label: sortKey }),
              undefined,
              { numeric: true, sensitivity: "base" },
            );
          }
          return sortDir === "asc" ? cmp : -cmp;
        });
      }
    }
    return next;
  }, [rows, columns, columnTools, filters, ops, sortKey, sortDir, anyOf]);

  const filtering = Object.values(filters).some((q) => q.trim()) || !!anyOf?.ids.length;
  const view = pageSize ? body.slice((localPage - 1) * pageSize, localPage * pageSize) : body;
  const viewPages = pageSize ? Math.max(1, Math.ceil(body.length / pageSize)) : pages;

  useEffect(() => {
    setLocalPage(1);
  }, [rows, filters]);

  return (
    <>
      <div className={`table-wrap${wrapTable ? " sentences" : ""}${fit ? " fit" : ""}`}>
        <table className="data">
          <thead>
            <tr>
              {columns.map((c) => (
                <th
                  key={c.key}
                  onClick={columnTools || c.filter ? undefined : () => onSort?.(c.key)}
                  className={`${c.wrap ? "wrap" : ""}${c.clip ? " clip" : ""}${c.preview ? " preview" : ""}${columnTools || c.filter ? " tools" : ""}${c.numeric && columnTools ? " num-filter" : ""}`}
                  style={{ textAlign: c.numeric ? "right" : "left" }}
                >
                  {columnTools ? (
                    <>
                      <button type="button" className="th-sort" onClick={() => toggleSort(c.key)}>
                        <span>{c.label}</span>
                        <span className="th-arrow">{activeSort === c.key ? (activeDir === "desc" ? "↓" : "↑") : "↕"}</span>
                      </button>
                      {c.filter === false ? null : c.numeric ? (
                        <div className="th-num-filter">
                          <button
                            type="button"
                            aria-label={`Compare ${c.label}, ${(ops[c.key] || c.compare || ">") === ">" ? "greater than" : "less than"}`}
                            onClick={() =>
                              setOps((prev) => ({
                                ...prev,
                                [c.key]: (prev[c.key] || c.compare || ">") === ">" ? "<" : ">",
                              }))
                            }
                          >
                            {ops[c.key] || c.compare || ">"}
                          </button>
                          <input
                            inputMode="decimal"
                            value={filters[c.key] || ""}
                            placeholder={c.placeholder || "0"}
                            aria-label={`Filter ${c.label}`}
                            onChange={(e) => editFilter(c.key, e.target.value)}
                          />
                        </div>
                      ) : (
                        <input
                          className="th-filter"
                          value={filters[c.key] || ""}
                          placeholder={c.placeholder || "Filter"}
                          aria-label={`Filter ${c.label}`}
                          onChange={(e) => editFilter(c.key, e.target.value)}
                        />
                      )}
                    </>
                  ) : c.filter ? (
                    <>
                      <span>{c.label}</span>
                      <input
                        className="th-filter"
                        value={filters[c.key] || ""}
                        placeholder="Filter"
                        aria-label={`Filter ${c.label}`}
                        onChange={(e) => editFilter(c.key, e.target.value)}
                      />
                    </>
                  ) : (
                    <>
                      {c.label}
                      {activeSort === c.key ? (activeDir === "desc" ? " ↓" : " ↑") : ""}
                    </>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.length ? (
              view.map((row, i) => (
                <tr key={i}>
                  {columns.map((c) => {
                    const text = cellText(row, c);
                    const raw = c.render ? c.render(row) : text || "—";
                    const cls = [
                      c.numeric ? "num" : "",
                      c.gene ? "mono" : "",
                      c.note ? "note" : "",
                      c.wrap ? "wrap" : "",
                      c.clip ? "clip" : "",
                      c.preview ? "preview" : "",
                    ]
                      .filter(Boolean)
                      .join(" ");
                    const p = Number(row.p_value ?? row.slope_p);
                    const hot =
                      highlightSig &&
                      (c.key === "p_value" || c.key === "slope_p") &&
                      Number.isFinite(p) &&
                      p < 0.05;
                    const clipped = (c.clip || c.preview) && !c.render;
                    return (
                      <td key={c.key} className={`${cls}${hot ? " sig" : ""}`} title={clipped && text ? text : undefined}>
                        {clipped ? <span className="cell-clip">{raw}</span> : raw}
                      </td>
                    );
                  })}
                </tr>
              ))
            ) : (
              <tr>
                <td className="empty-cell" colSpan={columns.length}>
                  No rows match the current filters.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {filtering ? (
        <div className="pager">
          <span>
            {body.length.toLocaleString("en-US")} of {rows.length.toLocaleString("en-US")} rows
          </span>
        </div>
      ) : null}
      {pageSize && viewPages > 1 ? (
        <div className="pager">
          <span>
            {body.length.toLocaleString("en-US")} rows · page {localPage} / {viewPages}
          </span>
          <span>
            <button className="btn ghost small" disabled={localPage === 1} onClick={() => setLocalPage((p) => p - 1)}>
              Prev
            </button>{" "}
            <button className="btn ghost small" disabled={localPage >= viewPages} onClick={() => setLocalPage((p) => p + 1)}>
              Next
            </button>
          </span>
        </div>
      ) : null}
      {onPage && pages && pages > 1 ? (
        <div className="pager">
          <span>
            {total?.toLocaleString("en-US")} rows · page {page} / {pages}
          </span>
          <span>
            <button className="btn ghost small" disabled={page === 1} onClick={() => onPage((page || 1) - 1)}>
              Prev
            </button>{" "}
            <button
              className="btn ghost small"
              disabled={(page || 1) >= pages}
              onClick={() => onPage((page || 1) + 1)}
            >
              Next
            </button>
          </span>
        </div>
      ) : null}
    </>
  );
}
