import { ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { GenePage, GeneSearch, loadGenePage, peekGenePage } from "../api";
import AskPanel from "../components/AskPanel";
import NetworkGraph from "../components/NetworkGraph";
import { FdrVolcano, OverviewFrame, PerturbBars, PrognosisForest, StimulusDots, TimeTracks } from "../components/Plots";
import { aliasLine, moduleBlurb } from "./Search";

function FitRow({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [plotH, setPlotH] = useState(0);
  useLayoutEffect(() => {
    const row = ref.current;
    if (!row) return;
    const svgs = [...row.querySelectorAll(".plot-box svg")];
    const max = Math.max(0, ...svgs.map((svg) => Math.round(svg.getBoundingClientRect().height)));
    setPlotH((prev) => (max > 80 && Math.abs(max - prev) > 3 ? max : prev));
  });
  return (
    <OverviewFrame.Provider value={plotH}>
      <div className="overview-row" ref={ref}>
        {children}
      </div>
    </OverviewFrame.Provider>
  );
}

function Block({ title, href, children }: { title: string; href: string; children: ReactNode }) {
  return (
    <section className="panel">
      <div className="panel-h">
        <h3>{title}</h3>
        <Link className="btn ghost small" to={href}>
          Details
        </Link>
      </div>
      {children}
    </section>
  );
}

function PageBlock({ title, href, children }: { title: string; href: string; children: ReactNode }) {
  return (
    <section className="panel overview-page">
      <div className="panel-h">
        <h3>{title}</h3>
        <Link className="btn ghost small" to={href}>
          Details
        </Link>
      </div>
      <div className="overview-split">{children}</div>
    </section>
  );
}

export default function GeneOverview() {
  const [sp] = useSearchParams();
  const gene = sp.get("gene") || "";
  const [page, setPage] = useState<GenePage | null>(() => (gene ? peekGenePage(gene) : null));
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(() => Boolean(gene) && !peekGenePage(gene));

  useEffect(() => {
    if (!gene) {
      setPage(null);
      setLoading(false);
      return;
    }
    const ready = peekGenePage(gene);
    if (ready) {
      setPage(ready);
      setLoading(false);
      setErr(null);
      return;
    }
    let stop = false;
    setLoading(true);
    setErr(null);
    loadGenePage(gene)
      .then((next) => {
        if (!stop) setPage(next);
      })
      .catch((e: Error) => {
        if (!stop) setErr(e.message || "Could not load this gene");
      })
      .finally(() => {
        if (!stop) setLoading(false);
      });
    return () => {
      stop = true;
    };
  }, [gene]);

  const litHref = `/textmining?gene=${encodeURIComponent(gene)}`;
  const moduleHref = (module: string) =>
    `/search?module=${encodeURIComponent(module)}&gene=${encodeURIComponent(gene)}`;
  const parts = page?.literature.summary
    ? page.literature.summary.split(/\n\s*\n/).map((part) => part.trim()).filter(Boolean)
    : [];
  const de = page
    ? ({
        gene: page.gene,
        gene_key: page.gene_key,
        aliases: page.aliases,
        module: "Differential expression",
        de: [],
        or_hr: [],
        slope: [],
        n_de: page.differential.points.length,
        n_or_hr: 0,
        n_slope: 0,
        summary: page.differential.summary,
      } as GeneSearch)
    : null;

  return (
    <>
      <div className="page-head">
        <div>
          <p className="kicker">Gene overview</p>
          <h1>{gene || "Gene"}</h1>
        </div>
      </div>
      {!gene ? <p className="lede">Open a gene from Search.</p> : null}
      {loading ? <p className="muted">Loading gene overview…</p> : null}
      {err ? <p className="error">{err}</p> : null}
      {gene && page && !loading && !err ? (
        <>
          <AskPanel gene={page.gene} variant="compact" />
          <PageBlock title="Literature evidence" href={litHref}>
            <div className="panel-b pad summary-block">
              {parts.length ? (
                parts.map((part) => (
                  <p key={part.slice(0, 24)} className="summary-text solo">
                    {part}
                  </p>
                ))
              ) : (
                <p className="summary-text solo">No literature records for this gene.</p>
              )}
            </div>
            <div className="plot-box network-plot">
              <NetworkGraph
                nodes={page.literature.nodes || []}
                edges={page.literature.edges || []}
                drugNodes={page.literature.drug_nodes}
                drugEdges={page.literature.drug_edges}
              />
            </div>
          </PageBlock>
          <PageBlock title="Differential expression" href={moduleHref("Differential expression")}>
            <div className="panel-b pad">
              {de?.summary ? (
                <p className="summary-text">
                  {moduleBlurb(
                    "Differential expression",
                    de,
                    aliasLine(de.aliases, de.gene),
                    de.summary,
                    de.summary.slope,
                    de.summary.top,
                  )}
                </p>
              ) : (
                <p className="summary-text">No differential expression for this gene.</p>
              )}
            </div>
            <div className="plot-box volcano">
              <FdrVolcano points={page.differential.points} />
            </div>
          </PageBlock>
          <FitRow>
            <Block title="External stimulus" href={moduleHref("External stimulus")}>
              <div className="plot-box stimulus-dots">
                <StimulusDots points={page.stimulus.points} />
              </div>
            </Block>
            <Block title="Genetic perturbation" href={moduleHref("Genetic perturbation")}>
              <div className="plot-box perturb-bars">
                <PerturbBars points={page.perturbation.points} legend />
              </div>
            </Block>
          </FitRow>
          <FitRow>
            <Block title="Prognosis" href={moduleHref("Prognosis")}>
              <div className="plot-box prognosis-forest">
                <PrognosisForest points={page.prognosis.points} />
              </div>
            </Block>
            <Block title="Time series" href={moduleHref("Time series")}>
              <div className="plot-box time-tracks">
                <TimeTracks points={page.time_series.points} />
              </div>
            </Block>
          </FitRow>
        </>
      ) : null}
    </>
  );
}
