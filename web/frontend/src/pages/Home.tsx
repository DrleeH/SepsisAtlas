import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Stats, api } from "../api";
import GeneBar from "../components/GeneBar";
import Carousel from "../components/Carousel";

function fmt(value: number | undefined) {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toLocaleString("en-US");
}

export default function Home() {
  const nav = useNavigate();
  const [st, setSt] = useState<Stats | null>(null);

  useEffect(() => {
    let tries = 0;
    let stop = false;
    const load = () => {
      api
        .stats()
        .then((s) => {
          if (!stop) setSt(s);
        })
        .catch(() => {
          tries += 1;
          if (!stop && tries < 20) window.setTimeout(load, 400);
        });
    };
    load();
    return () => {
      stop = true;
    };
  }, []);

  return (
    <div className="home-page">
      <section className="home-hero">
        <div className="home-copy">
          <p className="kicker">mRNA resource</p>
          <h1>Sepsis Atlas</h1>
          <p>
            Sepsis Atlas is a web database of human and mouse sepsis transcriptomes and the related literature. It
            includes {fmt(st?.n_datasets)} datasets and {fmt(st?.n_samples)} samples from GEO. Users can search a gene,
            browse differential expression, stimulus, perturbation, prognosis and time-series results, read literature
            evidence, and run a meta-analysis.
          </p>
        </div>
        <aside className="quick-search">
          <h2>Quick search</h2>
          <p>Enter a gene symbol to search all modules.</p>
          <GeneBar
            size="hero"
            showModule={false}
            onSearch={(symbol) => nav(`/search?gene=${encodeURIComponent(symbol)}`)}
          />
          <p className="hero-hint">Try TNF, IL6, HLA-DRA, or Arg1</p>
        </aside>
      </section>
      <Carousel />
    </div>
  );
}
