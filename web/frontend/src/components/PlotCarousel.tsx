import { ReactNode, useEffect, useRef, useState } from "react";

export type PlotSlide = {
  title: string;
  caption?: string;
  badge?: string;
  node: ReactNode;
};

export default function PlotCarousel({
  slides,
  resetKey,
}: {
  slides: PlotSlide[];
  resetKey?: string;
}) {
  const [i, setI] = useState(0);
  const hover = useRef(false);

  useEffect(() => {
    setI(0);
  }, [resetKey]);

  useEffect(() => {
    if (slides.length < 2) return;
    const id = window.setInterval(() => {
      if (!hover.current) setI((x) => (x + 1) % slides.length);
    }, 5000);
    return () => window.clearInterval(id);
  }, [slides.length, resetKey]);

  if (!slides.length) return null;
  const idx = ((i % slides.length) + slides.length) % slides.length;
  const s = slides[idx];

  return (
    <div
      className="panel plot-carousel"
      onMouseEnter={() => {
        hover.current = true;
      }}
      onMouseLeave={() => {
        hover.current = false;
      }}
    >
      <div className="panel-h">
        <h3>{s.title}</h3>
        <span>
          {s.badge ? `${s.badge} · ` : ""}
          {idx + 1} / {slides.length}
        </span>
      </div>
      <div className="plot-box" key={`${resetKey}-${s.title}`}>
        {s.node}
      </div>
      {s.caption ? <p className="plot-caption">{s.caption}</p> : null}
      {slides.length > 1 ? (
        <div className="plot-carousel-nav">
          <button
            type="button"
            className="btn ghost small"
            onClick={() => setI((x) => (x - 1 + slides.length) % slides.length)}
          >
            Prev
          </button>
          <div className="plot-dots">
            {slides.map((sl, n) => (
              <button
                key={sl.title}
                type="button"
                className={n === idx ? "dot on" : "dot"}
                aria-label={sl.title}
                onClick={() => setI(n)}
              />
            ))}
          </div>
          <button type="button" className="btn ghost small" onClick={() => setI((x) => (x + 1) % slides.length)}>
            Next
          </button>
        </div>
      ) : null}
    </div>
  );
}
