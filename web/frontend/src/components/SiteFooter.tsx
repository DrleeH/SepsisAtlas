import { useEffect, useState } from "react";

const CONTACT_EMAIL = "haoli@cmu.edu.cn";
const ICP = "辽ICP备2026025172号";

type VisitCount = {
  visitors: number;
  today: number;
  since: string | null;
};

function fmt(value: number | undefined) {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toLocaleString("en-US");
}

function sinceLabel(day: string | null) {
  if (!day) return "";
  const parsed = new Date(`${day}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return day;
  return parsed.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export default function SiteFooter() {
  const [visits, setVisits] = useState<VisitCount | null>(null);
  const [copied, setCopied] = useState(false);
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  const citation = `Sepsis Atlas (2026). Sepsis Atlas: a database of human and mouse sepsis transcriptomes and literature evidence. Available at ${origin}.`;

  useEffect(() => {
    let stop = false;
    fetch("/api/visit", { method: "POST" })
      .then((res) => (res.ok ? res.json() : Promise.reject()))
      .then((row: VisitCount) => {
        if (!stop) setVisits(row);
      })
      .catch(() => {
        if (!stop) setVisits(null);
      });
    return () => {
      stop = true;
    };
  }, []);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(citation);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  return (
    <footer className="site-foot">
      <div className="site-foot-inner">
        <section>
          <h2>Cite</h2>
          <p>{citation}</p>
          <button type="button" className="btn ghost small" onClick={copy}>
            {copied ? "Copied" : "Copy citation"}
          </button>
        </section>
        <section>
          <h2>Contact</h2>
          {CONTACT_EMAIL ? (
            <p>
              <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>
            </p>
          ) : (
            <p>The contact address will be listed here.</p>
          )}
        </section>
        <section>
          <h2>Visitors</h2>
          <p className="visit-num">{fmt(visits?.visitors)}</p>
          <p className="visit-today">Today {fmt(visits?.today)}</p>
          {visits?.since ? <p className="visit-since">Counted since {sinceLabel(visits.since)}</p> : null}
        </section>
        <div className="site-legal">
          <span>© 2026 Sepsis Atlas</span>
          {ICP ? (
            <a href="https://beian.miit.gov.cn/" target="_blank" rel="noreferrer">
              {ICP}
            </a>
          ) : null}
        </div>
      </div>
    </footer>
  );
}
