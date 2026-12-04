import { useEffect, useRef, useState } from "react";

const SLIDES = [
  {
    index: "01",
    title: "Graphical abstract",
    src: "/schematics/00-graphical-abstract.jpg",
    copy: "Sepsis Atlas joins a GEO mRNA warehouse, five expression modules, the sepsis literature, and meta-analysis. The warehouse holds 380 datasets, 11,570 samples, and 1,086 analyses, with 159 human datasets and 222 mouse datasets. Literature mining keeps 22,381 relations at confidence 0.92–1.0, from 11,204 papers and 2,922 genes. Studies that share one contrast are pooled into a forest plot. Blue marks the expression pipeline and red marks the literature pipeline.",
    tone: "#1a5276",
  },
  {
    index: "02",
    title: "Dataset inclusion",
    src: "/schematics/01-inclusion.png",
    copy: "GEO series were searched for sepsis, septicemia, and septic shock. Of 1,421 series, non-sepsis records and non-bulk studies were removed, then studies that failed gene-symbol mapping, lacked a valid case–control contrast, or had fewer than three samples in a group. The 381 datasets kept for analysis are shown by species, and then by the five expression modules. One series can enter more than one module.",
    tone: "#1b4f72",
  },
  {
    index: "03",
    title: "Five expression modules",
    src: "/schematics/02-modules.png",
    copy: "Each gene can be read in five ways. Differential expression compares sepsis with control. External stimulus covers LPS, bacteria, and drug treatment. Genetic perturbation shows the genes that rise or fall after knockout or overexpression. Prognosis relates expression to survival through odds ratios and hazard ratios. Time series follows the change in log fold-change across hours. Expression, stimulus, perturbation, and time use FDR < 0.05. Prognosis uses P < 0.05.",
    tone: "#2471a3",
  },
  {
    index: "04",
    title: "Literature screening",
    src: "/schematics/03-literature-screen.png",
    copy: "Sepsis-related PubMed records (11,204 papers) were mined for gene relations. Relations with confidence from 0.92 to 1.0 were kept, giving 22,381 high-confidence statements. These are classed as gene expression (11,629), gene–drug (5,087), gene–gene (3,333), gene effect (1,721), and gene–pathway (611). The same records supply the two-paragraph gene summaries and the regulatory network, covering 2,922 genes and 2,238 drugs.",
    tone: "#c0392b",
  },
  {
    index: "05",
    title: "Literature evidence and network",
    src: "/schematics/04-literature-network.png",
    copy: "For a queried gene, the network places up to five drugs above, up to five upstream genes on the left, and up to five downstream genes on the right. A red line means up-regulation or activation, a blue line means inhibition, and a grey line is another relation. The table beside the network counts relations, papers, and genes for each of the five relation types. Paper and gene counts overlap across types and are not added together.",
    tone: "#16a085",
  },
  {
    index: "06",
    title: "Meta-analysis",
    src: "/schematics/05-meta.png",
    copy: "A meta-analysis starts from one module, then one treatment and one contrast. Only studies that share that contrast are pooled, and a pool needs at least three datasets. Effects are combined with the DerSimonian–Laird random-effects model. The output is a forest plot with the combined effect, its 95% confidence interval, P, FDR, and I². Log fold-change, odds ratio, and hazard ratio are never mixed in one analysis.",
    tone: "#8e44ad",
  },
];

export default function Carousel() {
  const [i, setI] = useState(0);
  const timer = useRef<number | null>(null);

  useEffect(() => {
    timer.current = window.setInterval(() => setI((x) => (x + 1) % SLIDES.length), 7000);
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
  }, []);

  const s = SLIDES[i];
  return (
    <section className="carousel" aria-roledescription="carousel">
      <div className="carousel-slide" style={{ borderTopColor: s.tone }}>
        <div className="carousel-visual">
          <img src={s.src} alt={s.title} />
        </div>
        <div className="carousel-copy">
          <div className="fig-index">Figure {s.index} / {String(SLIDES.length).padStart(2, "0")}</div>
          <h2>{s.title}</h2>
          <p className="lede" style={{ marginBottom: 0 }}>
            {s.copy}
          </p>
        </div>
      </div>
      <div className="carousel-nav">
        {SLIDES.map((sl, idx) => (
          <button
            key={sl.index}
            className={idx === i ? "dot on" : "dot"}
            aria-label={sl.title}
            onClick={() => setI(idx)}
          />
        ))}
      </div>
    </section>
  );
}
