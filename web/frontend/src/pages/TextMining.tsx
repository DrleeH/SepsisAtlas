import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import DataTable from "../components/DataTable";
import NoteTip from "../components/NoteTip";
import GeneBar from "../components/GeneBar";
import NetworkGraph, { NetEdge, NetNode } from "../components/NetworkGraph";

type TmHit = {
  gene: string;
  gene_key: string;
  n_edges: number;
  n_texts: number;
  n_partners: number;
  nodes: NetNode[];
  edges: NetEdge[];
  interactions?: Record<string, unknown>[];
  drug_nodes?: NetNode[];
  drug_edges?: NetEdge[];
  n_drugs: number;
  drugs: Record<string, unknown>[];
  n_context: number;
  contexts: Record<string, unknown>[];
  n_records?: number;
  records?: Record<string, unknown>[];
  texts: Record<string, unknown>[];
  summary?: string;
  error?: string;
};

function showText(value: unknown) {
  const text = String(value || "").trim();
  if (!text || text.toLowerCase() === "na") return "—";
  return text.replace(/_/g, " ");
}

export default function TextMining() {
  const [sp, setSp] = useSearchParams();
  const gene = sp.get("gene") || "";
  const [data, setData] = useState<TmHit | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!gene) {
      setData(null);
      return;
    }
    setLoading(true);
    setErr(null);
    api
      .textmining(gene)
      .then(setData)
      .catch((e) => setErr(e.message))
      .finally(() => setLoading(false));
  }, [gene]);

  const pubmedCol = {
    key: "pubmed_id",
    label: "PubMed",
    gene: true,
    render: (r: Record<string, unknown>) => {
      const id = String(r.pubmed_id || "");
      if (!id) return "—";
      return (
        <a href={`https://pubmed.ncbi.nlm.nih.gov/${id}/`} target="_blank" rel="noreferrer">
          {id}
        </a>
      );
    },
  };
  const confCol = {
    key: "confidence",
    label: "Conf.",
    numeric: true,
    render: (r: Record<string, unknown>) =>
      r.confidence == null || r.confidence === "" ? "—" : Number(r.confidence).toFixed(2),
  };
  const recordCols = useMemo(
    () => [
      pubmedCol,
      { key: "source", label: "Source", filter: true },
      { key: "relation", label: "Relation", render: (r: Record<string, unknown>) => showText(r.relation) },
      { key: "target", label: "Target", filter: true },
      { key: "term", label: "Term", filter: true },
      confCol,
      {
        key: "evidence",
        label: "Evidence",
        preview: true,
        render: (r: Record<string, unknown>) => <NoteTip text={String(r.evidence || "")} lines={2} />,
      },
    ],
    []
  );

  return (
    <>
      <div className="page-head">
        <div>
          <p className="kicker">Literature · regulation</p>
          <h1>Literature evidence</h1>
        </div>
      </div>
      {!gene ? (
        <p className="lede">
          Search a gene in the sepsis PubMed extract. Only relations with confidence above 0.9 are kept.
          The evidence table lists Gene-Gene, Gene-Drug, Gene-Expression, Gene-Effect, and Gene-Pathway.
        </p>
      ) : null}

      {!gene ? (
        <div className="module-landing">
          <GeneBar gene={gene} showModule={false} size="hero" onSearch={(g) => setSp({ gene: g })} />
          <ul className="module-bullets">
            <li>Gene-Gene covers upregulation, downregulation, activation, inhibition, and binding.</li>
            <li>Gene-Drug covers inhibited by, activated by, and treated with.</li>
            <li>Gene-Expression is increased or decreased in a tissue. Gene-Effect is attenuates or worsens.</li>
            <li>Gene-Pathway is activation or inhibition of a pathway. Filter the Term column to keep one type.</li>
            <li>TNF-α matches TNF, and IL-1β matches IL1B. A thicker line means more papers report that effect.</li>
          </ul>
        </div>
      ) : null}

      {loading ? <p className="muted">Reading text-mining tables…</p> : null}
      {err ? <p className="error">{err}</p> : null}

      {data && !loading && ((data.records || []).length > 0 || data.n_edges > 0 || data.n_drugs > 0 || !!data.summary) ? (
        <>
          {data.summary ? (
            <div className="panel">
              <div className="panel-b pad summary-block">
                {data.summary
                  .split(/\n\s*\n/)
                  .filter((part) => part.trim())
                  .map((part) => (
                    <p key={part.slice(0, 24)} className="summary-text solo">
                      {part.trim()}
                    </p>
                  ))}
              </div>
            </div>
          ) : null}
          {data.nodes.length > 1 || (data.drug_nodes || []).length > 1 ? (
            <div className="panel">
              <div className="panel-h">
                <h3>Regulatory network</h3>
                <span>
                  {data.n_partners} genes · {data.n_drugs} drugs
                </span>
              </div>
              <div className="plot-box network-plot">
                <NetworkGraph
                  nodes={data.nodes}
                  edges={data.edges}
                  drugNodes={data.drug_nodes}
                  drugEdges={data.drug_edges}
                  onSelect={(g) => setSp({ gene: g })}
                />
              </div>
            </div>
          ) : null}
          {(data.records || []).length > 0 ? (
            <div className="panel">
              <div className="panel-h">
                <h3>Evidence</h3>
                <span>{data.records?.length} records</span>
              </div>
              <div className="panel-b">
                <DataTable
                  key={`${gene}-records`}
                  rows={data.records || []}
                  columns={recordCols}
                  pageSize={20}
                />
              </div>
            </div>
          ) : null}
        </>
      ) : null}

      {data && !loading && (data.records || []).length === 0 && data.n_edges === 0 && data.n_drugs === 0 && !data.summary ? (
        <div className="empty">No text-mining records for {data.gene_key}.</div>
      ) : null}
    </>
  );
}
