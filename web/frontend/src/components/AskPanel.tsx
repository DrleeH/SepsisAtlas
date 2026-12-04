import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Link } from "react-router-dom";
import { AskAnswer, api } from "../api";

const EXAMPLES = [
  "Is TNF higher in blood during sepsis?",
  "Which genes change most in spleen?",
  "Which genes change most in lung after dexamethasone?",
  "What comparisons are in GSE74224?",
];

function historyOf(turns: AskAnswer[]) {
  return turns.slice(-6).map((turn) => ({
    question: turn.question,
    answer: turn.answer.slice(0, 900),
    sql: turn.sql || "",
    focus: turn.focus || "",
    gene: turn.gene || "",
    datasets: turn.datasets || [],
  }));
}

export default function AskPanel({ gene, variant = "page" }: { gene?: string; variant?: "page" | "compact" }) {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<AskAnswer[]>([]);
  const [pending, setPending] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setTurns([]);
    setQuestion("");
    setPending("");
    setErr(null);
  }, [gene]);

  useEffect(() => {
    const node = logRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [turns, pending, loading]);

  async function submit(text: string, fresh = false) {
    const next = text.trim();
    if (!next || loading) return;
    const prior = fresh ? [] : turns;
    setLoading(true);
    setErr(null);
    setPending(next);
    setQuestion("");
    if (fresh) setTurns([]);
    try {
      const result = await api.ask(next, gene, historyOf(prior));
      setTurns(fresh ? [result] : (current) => [...current, result]);
    } catch (e) {
      setQuestion(next);
      setErr(e instanceof Error ? e.message : "Could not answer");
    } finally {
      setPending("");
      setLoading(false);
    }
  }

  function onComposerKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submit(question);
    }
  }

  const page = variant === "page";

  return (
    <section className={page ? "ask-chat" : "panel ask-panel compact"}>
      {page ? (
        <div className="ask-head">
          <div>
            <h2>AI Assistant</h2>
            <p className="ask-lede">Questions are answered by AI from local Sepsis Atlas records.</p>
          </div>
          {turns.length ? (
            <button type="button" className="btn ghost small" onClick={() => setTurns([])} disabled={loading}>
              New conversation
            </button>
          ) : null}
        </div>
      ) : (
        <div className="panel-h">
          <h3>AI Assistant</h3>
        </div>
      )}
      {page || turns.length || pending || loading ? (
      <div className={page ? "ask-log" : "ask-log compact"} ref={logRef}>
        {page && !turns.length && !pending ? (
          <p className="ask-empty">Answers appear here. Follow-up questions keep the previous filters.</p>
        ) : null}
        {turns.map((turn, index) => {
          const parts = turn.answer.split(/\n\s*\n/).map((part) => part.trim()).filter(Boolean);
          return (
            <div className="ask-turn" key={`${turn.question}-${index}`}>
              <p className="ask-bubble user">{turn.question}</p>
              <div className="ask-bubble assistant">
                <p className="ask-meta">
                  {turn.focus === "literature" && turn.gene ? (
                    <Link to={`/textmining?gene=${encodeURIComponent(turn.gene)}`}>{turn.gene} · Literature evidence</Link>
                  ) : turn.gene ? (
                    <Link to={`/gene?gene=${encodeURIComponent(turn.gene)}`}>{turn.gene}</Link>
                  ) : turn.focus === "dataset" && turn.datasets[0] ? (
                    <Link to={`/browse/${encodeURIComponent(turn.datasets[0])}`}>{turn.datasets[0]}</Link>
                  ) : turn.focus === "query" ? (
                    "Result"
                  ) : (
                    "Datasets"
                  )}
                  <span>{turn.cached ? "Saved answer" : turn.model}</span>
                </p>
                {parts.map((part) => (
                  <p key={part.slice(0, 32)}>{part}</p>
                ))}
                {turn.datasets.length ? (
                  <p className="ask-cites">
                    {turn.datasets.map((dataset) => (
                      <Link key={dataset} to={`/browse/${encodeURIComponent(dataset)}`}>
                        {dataset}
                      </Link>
                    ))}
                  </p>
                ) : null}
                {turn.also_mentioned.length ? (
                  <p className="ask-note">This preview answers one gene at a time. Other symbols in the question were left out.</p>
                ) : null}
              </div>
            </div>
          );
        })}
        {pending ? <p className="ask-bubble user">{pending}</p> : null}
        {loading ? <p className="ask-bubble assistant waiting">Looking up the local database…</p> : null}
      </div>
      ) : null}
      <form
        className="ask-dock"
        onSubmit={(event) => {
          event.preventDefault();
          void submit(question);
        }}
      >
        {page && !turns.length ? (
          <div className="ask-examples">
            {EXAMPLES.map((example) => (
              <button key={example} type="button" className="btn ghost small" onClick={() => void submit(example, true)}>
                {example}
              </button>
            ))}
          </div>
        ) : null}
        {err ? <p className="error">{err}</p> : null}
        <div className="ask-form">
          <textarea
            value={question}
            placeholder={
              turns.length
                ? "Follow up, for example only mouse or switch to lung"
                : gene
                  ? `Ask about ${gene}, for example whether it is higher in blood`
                  : "Ask about a gene or a dataset, for example TNF or GSE74224"
            }
            maxLength={800}
            rows={page ? 2 : 2}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={onComposerKey}
          />
          <button className="btn" type="submit" disabled={loading || !question.trim()}>
            {loading ? "Asking" : "Ask"}
          </button>
        </div>
        <p className="ask-note">Answers are written by AI from local Sepsis Atlas records. This is not a clinical recommendation. Enter sends, Shift+Enter adds a line.</p>
      </form>
    </section>
  );
}
