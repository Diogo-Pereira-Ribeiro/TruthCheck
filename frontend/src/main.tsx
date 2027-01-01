import React, { useEffect, useRef, useState } from "react";
import ReactDOM from "react-dom/client";
import "./main.css";

const API_URL = "http://localhost:8001";

type WorkerKey = "worker1" | "worker2" | "worker3";

const workerInfo: Record<
  WorkerKey,
  { number: string; title: string; description: string }
> = {
  worker1: {
    number: "01",
    title: "Pesquisa de notícias",
    description:
      "Procura notícias sobre o mesmo acontecimento, agrupa publicações e avalia a diversidade das fontes encontradas.",
  },
  worker2: {
    number: "02",
    title: "Comparação de fontes",
    description:
      "Compara as notícias e verifica concordâncias, contradições e afirmações sem evidência suficiente.",
  },
  worker3: {
    number: "03",
    title: "Verificação de imagens",
    description:
      "Analisa a autenticidade das imagens, procura sinais de geração por IA e pesquisa correspondências anteriores.",
  },
};

function getReliability(score: number | null | undefined) {
  if (score === null || score === undefined || Number.isNaN(Number(score))) {
    return {
      label: "Sem classificação",
      tone: "neutral",
      description: "Ainda não existe uma pontuação global.",
    };
  }
  if (score >= 80)
    return {
      label: "Credibilidade elevada",
      tone: "good",
      description: "Os resultados indicam um nível elevado de suporte.",
    };
  if (score >= 60)
    return {
      label: "Credibilidade razoável",
      tone: "fair",
      description:
        "Os resultados indicam algum suporte, com aspetos a confirmar.",
    };
  if (score >= 40)
    return {
      label: "Inconclusiva",
      tone: "neutral",
      description:
        "As evidências disponíveis não permitem uma avaliação segura.",
    };
  if (score >= 20)
    return {
      label: "Credibilidade reduzida",
      tone: "low",
      description:
        "Os resultados indicam pouco suporte ou sinais de contradição.",
    };
  return {
    label: "Credibilidade muito reduzida",
    tone: "low",
    description: "Os resultados indicam um nível muito baixo de suporte.",
  };
}

function prettyKey(key: string) {
  const labels: Record<string, string> = {
    score: "Pontuação",
    status: "Estado",
    confidence: "Confiança",
    analysis_confidence: "Confiança da análise",
    sources: "Fontes",
    articles_found: "Artigos encontrados",
    independent_sources: "Fontes independentes",
    event_groups: "Grupos de acontecimentos",
    search_queries: "Pesquisas realizadas",
    excluded_results: "Resultados excluídos",
    claims_compared: "Afirmações comparadas",
    agreements: "Concordâncias",
    contradictions: "Contradições",
    coverage: "Cobertura da verificação",
    supported_ratio: "Proporção corroborada",
    total_claims: "Total de afirmações",
    verified_claims: "Afirmações verificadas",
    insufficient_claims: "Afirmações sem evidência suficiente",
    omissions: "Omissões",
    source_independence: "Independência das fontes",
    images_found: "Imagens encontradas",
    images_analyzed: "Imagens analisadas",
    images: "Imagens",
    ai_detection: "Deteção de IA",
    ai_probability: "Probabilidade de geração por IA",
    forensics: "Análise forense",
    reverse_search: "Pesquisa reversa",
    original_matches: "Correspondências encontradas",
    manipulation_indicators: "Indicadores de manipulação",
    score_per_image: "Pontuação da imagem",
    summary: "Resumo",
    limitations: "Limitações",
    explanation: "Justificação",
    reason: "Motivo",
    url: "URL",
    title: "Título",
    domain: "Domínio",
    relevance: "Relevância",
    category: "Categoria",
    published_date: "Data de publicação",
    error: "Erro",
  };
  return (
    labels[key] ||
    key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())
  );
}

function renderCompactValue(value: any): React.ReactNode {
  if (value === null || value === undefined || value === "") {
    return <span className="muted">Sem dados</span>;
  }

  if (typeof value === "boolean") return value ? "Sim" : "Não";

  if (typeof value === "string" || typeof value === "number") {
    if (typeof value === "string" && /^https?:\/\//i.test(value)) {
      return (
        <a href={value} target="_blank" rel="noreferrer">
          Abrir ligação ↗
        </a>
      );
    }
    return String(value);
  }

  if (Array.isArray(value)) {
    if (value.length === 0)
      return <span className="muted">Nenhum registo</span>;

    return (
      <div className="compact-list">
        {value.map((item, index) => (
          <details className="compact-item" key={index}>
            <summary>
              {typeof item === "object" && item !== null
                ? item.title ||
                item.domain ||
                item.name ||
                `Registo ${index + 1}`
                : String(item).slice(0, 90)}
            </summary>
            <div className="compact-item-content">
              {renderCompactValue(item)}
            </div>
          </details>
        ))}
      </div>
    );
  }

  if (typeof value === "object") {
    return (
      <dl className="compact-grid">
        {Object.entries(value).map(([key, item]) => (
          <React.Fragment key={key}>
            <dt>{prettyKey(key)}</dt>
            <dd>{renderCompactValue(item)}</dd>
          </React.Fragment>
        ))}
      </dl>
    );
  }

  return String(value);
}

function renderWorkerDetails(worker: WorkerKey, data: any) {
  const groups: Record<WorkerKey, { title: string; fields: string[] }[]> = {
    worker1: [
      {
        title: "Pesquisa e fontes",
        fields: ["articles_found", "independent_sources", "sources"],
      },
      {
        title: "Acontecimentos encontrados",
        fields: ["event_groups"],
      },
      {
        title: "Pesquisas e resultados excluídos",
        fields: ["search_queries", "excluded_results"],
      },
      {
        title: "Outros dados",
        fields: ["summary", "limitations"],
      },
    ],
    worker2: [
      {
        title: "Comparação factual",
        fields: [
          "total_claims",
          "verified_claims",
          "insufficient_claims",
          "coverage",
          "supported_ratio",
          "claims_compared",
          "agreements",
          "contradictions",
          "omissions",
        ],
      },
      {
        title: "Fontes",
        fields: ["source_independence", "sources"],
      },
      {
        title: "Outros dados",
        fields: ["summary", "limitations"],
      },
    ],
    worker3: [
      {
        title: "Imagens analisadas",
        fields: ["images_found", "images_analyzed", "images"],
      },
      {
        title: "Correspondências encontradas",
        fields: ["original_matches"],
      },
      {
        title: "Indicadores de manipulação",
        fields: ["manipulation_indicators"],
      },
      {
        title: "Limitações",
        fields: ["summary", "limitations"],
      },
    ],
  };

  const excluded = ["score", "status", "confidence", "analysis_confidence"];

  return (
    <div className="worker-details">
      {groups[worker].map((group) => {
        const entries = group.fields.filter(
          (field) =>
            data?.[field] !== undefined &&
            data?.[field] !== null &&
            data?.[field] !== "",
        );

        if (entries.length === 0) return null;

        return (
          <details className="detail-section" key={group.title}>
            <summary>
              <span>{group.title}</span>
              <span className="detail-count">{entries.length}</span>
            </summary>

            <div className="detail-section-content">
              {entries.map((field) => (
                <div className="detail-row" key={field}>
                  <span className="detail-label">{prettyKey(field)}</span>
                  <div className="detail-value">
                    {field === "coverage" || field === "supported_ratio" ? (
                      data[field] === null || data[field] === undefined ? (
                        <span className="muted">Sem dados</span>
                      ) : (
                        `${data[field]}%`
                      )
                    ) : (
                      renderCompactValue(data[field])
                    )}
                  </div>
                </div>
              ))}
            </div>
          </details>
        );
      })}

      {Object.keys(data || {}).some(
        (key) =>
          !groups[worker].some((group) => group.fields.includes(key)) &&
          !excluded.includes(key),
      ) && (
          <details className="detail-section">
            <summary>
              <span>Outros dados técnicos</span>
            </summary>
            <div className="detail-section-content">
              {Object.entries(data || {})
                .filter(
                  ([key]) =>
                    !groups[worker].some((group) => group.fields.includes(key)) &&
                    !excluded.includes(key),
                )
                .map(([key, value]) => (
                  <div className="detail-row" key={key}>
                    <span className="detail-label">{prettyKey(key)}</span>
                    <div className="detail-value">
                      {renderCompactValue(value)}
                    </div>
                  </div>
                ))}
            </div>
          </details>
        )}
    </div>
  );
}

function App() {
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [url, setUrl] = useState("");
  const [showManualForm, setShowManualForm] = useState(false);
  const [language, setLanguage] = useState("pt");
  const [analysisId, setAnalysisId] = useState("");
  const [analysis, setAnalysis] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [isDetailsView, setIsDetailsView] = useState(false);
  const [worker3DelayElapsed, setWorker3DelayElapsed] = useState(false);

  async function submitAnalysis(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    setAnalysis(null);
    setAnalysisId("");

    try {
      const hasTitle = title.trim().length > 0;
      const hasContent = content.trim().length > 0;

      if (showManualForm && hasTitle !== hasContent) {
        throw new Error(
          "Preenche o título e o conteúdo, ou deixa ambos vazios.",
        );
      }

      let body;

      if (showManualForm) {
        if (!hasTitle || !hasContent) {
          throw new Error("Preenche o título e o conteúdo da notícia.");
        }

        body = {
          title: title.trim(),
          content: content.trim(),
          url: url.trim() || null,
          language,
        };
      } else {
        if (!url.trim()) {
          throw new Error("Introduz o URL da notícia.");
        }

        body = { url: url.trim(), language };
      }

      const response = await fetch(`${API_URL}/api/analyses`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });

      const data = await response.json();
      if (!response.ok)
        throw new Error(data.detail || "Erro ao enviar notícia.");
      setAnalysisId(data.analysis_id);
    } catch (err: any) {
      setError(err.message || "Erro de ligação ao servidor.");
      setLoading(false);
    }
  }

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const id = params.get("analysis_id");

    if (id) {
      setIsDetailsView(true);
      setAnalysisId(id);
      setLoading(true);
    }
  }, []);

  useEffect(() => {
    if (!analysisId) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;

    async function checkAnalysis() {
      try {
        const response = await fetch(`${API_URL}/api/analyses/${analysisId}`);
        if (!response.ok) throw new Error("Erro ao consultar análise.");
        const data = await response.json();
        if (!active) return;
        setAnalysis(data);

        const finishedStatuses = [
          "completed",
          "failed",
          "inconclusive",
          "not_applicable",
        ];

        const workers = data.workers || {};

        const allWorkersFinished = ["worker1", "worker2", "worker3"].every(
          (worker) => finishedStatuses.includes(workers[worker]?.status),
        );

        if (
          allWorkersFinished ||
          data.status === "completed" ||
          data.status === "failed"
        ) {
          setLoading(false);
          return;
        }

        timer = setTimeout(checkAnalysis, 2500);
      } catch (err: any) {
        if (active) {
          setError(err.message || "Erro ao consultar a análise.");
          setLoading(false);
        }
      }
    }

    checkAnalysis();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [analysisId]);

  const statusLabels: Record<string, string> = {
    processing: "Em análise",
    pending: "Pendente",
    completed: "Concluída",
    failed: "Falhou",
    inconclusive: "Inconclusiva",
    not_applicable: "Não aplicável",
  };

  useEffect(() => {
    setWorker3DelayElapsed(false);
  }, [analysisId]);

  useEffect(() => {
    const worker1Status = analysis?.workers?.worker1?.status;
    const worker2Status = analysis?.workers?.worker2?.status;

    const finishedStatuses = [
      "completed",
      "failed",
      "inconclusive",
      "not_applicable",
    ];

    const worker1Finished = finishedStatuses.includes(worker1Status);
    const worker2Finished = finishedStatuses.includes(worker2Status);

    if (!worker1Finished || !worker2Finished) return;

    const timer = setTimeout(() => {
      setWorker3DelayElapsed(true);
    }, 2000);

    return () => clearTimeout(timer);
  }, [analysis?.workers?.worker1?.status, analysis?.workers?.worker2?.status]);

  const score = analysis?.global_score;
  const reliability = getReliability(score);
  const workerKeys: WorkerKey[] = ["worker1", "worker2", "worker3"];

  const worker3Score = analysis?.workers?.worker3?.score;

  const scoreMethod =
    typeof worker3Score === "number"
      ? "60% consistência factual (Worker2) + 40% autenticidade das imagens (Worker3)."
      : "100% consistência factual (Worker2). A verificação de imagens não contribuiu para a pontuação.";

  const finishedStatuses = [
    "completed",
    "failed",
    "inconclusive",
    "not_applicable",
  ];

  const worker1Finished = finishedStatuses.includes(
    analysis?.workers?.worker1?.status,
  );

  const worker2Finished = finishedStatuses.includes(
    analysis?.workers?.worker2?.status,
  );

  const worker3Finished = finishedStatuses.includes(
    analysis?.workers?.worker3?.status,
  );

  const visibleWorkerKeys = workerKeys;

  return (
    <div className="app-shell">
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@400;500;600;700;800&display=swap');
        * { box-sizing: border-box; }
        body { margin: 0; background: #f3f5f9; }
        button, input, textarea, select { font: inherit; }
        .app-shell { min-height: 100vh; color: #172033; font-family: 'DM Sans', Arial, sans-serif; background: radial-gradient(circle at 85% 0%, #e8eaff 0, transparent 28%), #f4f6fa; }
        .topbar { height: 76px; padding: 0 max(5vw, calc((100vw - 1180px)/2)); display:flex; align-items:center; justify-content:space-between; background:rgba(13, 20, 38, .97); color:white; border-bottom:1px solid rgba(255,255,255,.1); }
        .brand { display:flex; align-items:center; gap:12px; font:800 21px 'Manrope', sans-serif; letter-spacing:-.7px; }
        .brand-mark { width:34px; height:34px; display:grid; place-items:center; border-radius:11px; background:linear-gradient(135deg,#7c83ff,#5558dc); font-size:17px; box-shadow:0 5px 18px #5358d955; }
        .topbar-tag { color:#b9c1d6; font-size:11px; letter-spacing:1.8px; font-weight:700; }
        .main { width:min(1120px, 90%); margin:0 auto; padding:62px 0 80px; }
        .hero { display:grid; grid-template-columns:1.1fr .9fr; gap:34px; align-items:end; margin-bottom:34px; }
        .eyebrow { color:#595fe0; font-size:11px; font-weight:800; letter-spacing:2px; text-transform:uppercase; }
        h1,h2,h3,p { margin-top:0; }
        h1 { margin:13px 0 14px; max-width:650px; font:800 clamp(34px,4vw,49px)/1.12 'Manrope',sans-serif; letter-spacing:-2px; color:#151d32; }
        .hero-copy { max-width:590px; color:#64708a; font-size:16px; line-height:1.7; margin:0; }
        .hero-note { padding:18px 20px; border:1px solid #e1e5f0; border-radius:16px; background:rgba(255,255,255,.7); color:#59647c; font-size:13px; line-height:1.6; }
        .hero-note strong { color:#27324b; display:block; margin-bottom:4px; }
        .panel { background:#fff; border:1px solid #e5e9f2; border-radius:20px; box-shadow:0 12px 35px rgba(27,39,73,.055); }
        .form-panel { padding:30px; }
        .section-heading { display:flex; align-items:center; gap:12px; margin-bottom:22px; }
        .section-icon { width:38px; height:38px; display:grid; place-items:center; border-radius:12px; background:#eeefff; color:#555bdc; font-size:18px; }
        .section-heading h2 { font:700 20px 'Manrope',sans-serif; margin:0; letter-spacing:-.4px; }
        .field-grid { display:grid; grid-template-columns:1fr 190px; gap:18px; }
        .field { margin-bottom:18px; }
        .field label { display:block; margin-bottom:8px; color:#35415b; font-size:13px; font-weight:700; }
        .field input,.field textarea,.field select { width:100%; border:1px solid #dce2ed; border-radius:11px; padding:13px 14px; color:#202a40; background:#fbfcfe; outline:none; transition:.2s; }
        .field input:focus,.field textarea:focus,.field select:focus { border-color:#7378ed; box-shadow:0 0 0 3px #7378ed1c; background:#fff; }
        .field textarea { min-height:155px; resize:vertical; line-height:1.55; }
        .field input::placeholder,.field textarea::placeholder { color:#a0a9ba; }
        .submit-row { display:flex; align-items:center; gap:15px; margin-top:6px; }
        .primary-btn { border:0; border-radius:11px; padding:14px 22px; background:linear-gradient(135deg,#656bea,#4e53d0); color:#fff; font-weight:700; cursor:pointer; box-shadow:0 8px 18px #575dde38; transition:transform .2s,box-shadow .2s; }
        .primary-btn:hover { transform:translateY(-1px); box-shadow:0 11px 22px #575dde4a; }
        .primary-btn:disabled { opacity:.55; cursor:wait; transform:none; }
        .form-hint { color:#8a94a8; font-size:12px; }
        .manual-toggle { display:block; margin:-6px 0 20px; padding:0; border:0; background:none; color:#555bd6; font-size:13px; font-weight:700; cursor:pointer; transition:color .2s; }
        .manual-toggle:hover { color:#3439a8; text-decoration:underline; }
        .error { margin:16px 0 0; padding:12px 14px; border-radius:10px; background:#fff0f0; color:#bd3434; font-size:13px; }
        .loading-panel { margin-top:26px; padding:26px; display:flex; align-items:center; gap:17px; }
        .spinner { width:32px; height:32px; border:3px solid #e5e7fb; border-top-color:#5b61df; border-radius:50%; animation:spin .8s linear infinite; flex:none; }
        @keyframes spin { to { transform:rotate(360deg); } }
        .loading-panel strong { display:block; margin-bottom:4px; }
        .loading-panel p { margin:0; color:#758098; font-size:13px; }
        .results { margin-top:54px; }
        .results-head { display:flex; justify-content:space-between; align-items:end; gap:20px; margin-bottom:18px; }
        .results-head h2 { margin:7px 0 0; font:800 27px 'Manrope',sans-serif; letter-spacing:-.8px; }
        .status-chip,.reliability-chip { display:inline-flex; align-items:center; gap:7px; padding:8px 12px; border-radius:999px; font-size:11px; font-weight:800; letter-spacing:.2px; }
        .status-chip { color:#26734c; background:#e9f8ef; }
        .score-panel { position:relative; overflow:hidden; padding:30px 34px; display:grid; grid-template-columns:1fr auto; gap:25px; align-items:center; background:linear-gradient(120deg,#151d34,#202b4a); color:white; border-radius:20px; box-shadow:0 15px 32px #1a254322; }
        .score-panel:after { content:''; position:absolute; width:270px; height:270px; border:1px solid #ffffff12; border-radius:50%; right:110px; top:-150px; box-shadow:0 0 0 28px #ffffff08,0 0 0 58px #ffffff05; }
        .score-label { color:#b8c2dc; font-size:12px; font-weight:700; letter-spacing:1.5px; text-transform:uppercase; }
        .score-number { display:block; margin:8px 0 6px; font:800 48px 'Manrope',sans-serif; letter-spacing:-2px; }
        .score-sub { color:#aeb9d1; font-size:13px; }
        .score-right { position:relative; z-index:1; text-align:right; }
        .reliability-chip { font-size:12px; padding:10px 15px; }
        .tone-good { background:#dff7e9; color:#187345; }
        .tone-fair { background:#e6f3ff; color:#24649a; }
        .tone-neutral { background:#edf0f6; color:#58647b; }
        .tone-low { background:#ffebeb; color:#ae3636; }
        .score-explain { max-width:280px; margin:10px 0 0; color:#b8c2d7; font-size:12px; line-height:1.5; }
        .analysis-meta { display:flex; flex-wrap:wrap; gap:10px 20px; color:#7a859a; font-size:11px; margin:13px 2px 29px; }
        .analysis-meta span { overflow-wrap:anywhere; }
        .workers-title { display:flex; align-items:center; justify-content:space-between; margin-bottom:17px; }
        .workers-title h3 { margin:0; font:800 22px 'Manrope',sans-serif; letter-spacing:-.5px; }
        .workers-title span { color:#8993a6; font-size:12px; }
        .worker-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:16px; }
        .worker-card { padding:22px; min-width:0; }
        .worker-top { display:flex; align-items:center; justify-content:space-between; gap:10px; }
        .worker-index { color:#666ce2; font-size:11px; font-weight:800; letter-spacing:1.5px; }
        .worker-state { color:#278252; background:#eaf8ef; border-radius:999px; padding:5px 8px; font-size:10px; font-weight:800; white-space:nowrap; }
        .worker-card h4 { margin:15px 0 7px; font:700 17px 'Manrope',sans-serif; letter-spacing:-.3px; }
        .worker-desc { min-height:39px; color:#7b8599; font-size:12px; line-height:1.55; margin:0; }
        .worker-score-row { display:flex; align-items:baseline; gap:5px; margin-top:18px; }
        .worker-score { font:800 29px 'Manrope',sans-serif; letter-spacing:-1px; }
        .worker-outof { color:#8c96a8; font-size:12px; }
        .score-track { height:6px; background:#edf0f6; border-radius:99px; overflow:hidden; margin:12px 0 18px; }
        .score-fill { height:100%; border-radius:99px; background:linear-gradient(90deg,#777cf0,#555bd8); }
        .details { border-top:1px solid #edf0f5; padding-top:13px; }
        .details summary { color:#555bd6; cursor:pointer; font-size:12px; font-weight:700; list-style:none; display:flex; justify-content:space-between; align-items:center; }
        .details summary::-webkit-details-marker { display:none; }
        .details summary:after { content:'＋'; font-size:17px; font-weight:400; }
        .details[open] summary:after { content:'−'; }
        .details-content { margin-top:14px; padding:13px; border-radius:11px; background:#f7f8fc; }
        .detail-grid { display:grid; grid-template-columns:minmax(95px,.7fr) 1.3fr; gap:9px 12px; margin:0; font-size:11px; }
        .detail-grid dt { color:#7b8599; font-weight:700; overflow-wrap:anywhere; }
        .detail-grid dd { color:#303b52; margin:0; overflow-wrap:anywhere; }
        .detail-grid a { color:#535bd5; overflow-wrap:anywhere; }
        .detail-list { display:grid; gap:9px; }
        .detail-item { padding:10px; border:1px solid #e7eaf2; border-radius:9px; background:#fff; font-size:11px; }
        .muted { color:#a0a8b7; font-style:italic; }
        .footer { padding:28px 5%; border-top:1px solid #e5e9f1; color:#8a94a7; text-align:center; font-size:11px; letter-spacing:.3px; }
        @media(max-width:850px) { .hero { grid-template-columns:1fr; } .hero-note { max-width:520px; } .worker-grid { grid-template-columns:1fr; } .worker-desc { min-height:0; } }
        @media(max-width:600px) { .topbar { height:64px; padding:0 5%; } .topbar-tag { font-size:9px; letter-spacing:1px; } .main { width:90%; padding:38px 0 55px; } .field-grid { grid-template-columns:1fr; gap:0; } .form-panel { padding:21px; } .score-panel { grid-template-columns:1fr; padding:25px; } .score-right { text-align:left; } .score-number { font-size:42px; } .results-head { align-items:start; flex-direction:column; } .analysis-meta { flex-direction:column; gap:6px; } }
      `}</style>

      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">✓</span>TruthCheck
        </div>
        <span className="topbar-tag">PLATAFORMA DE VERIFICAÇÃO</span>
      </header>

      <main className="main">
        <section className="hero">
          <div>
            <span className="eyebrow">Sistema distribuído de análise</span>
            <h1>Antes de partilhares, verifica.</h1>
            <p className="hero-copy">
              Pesquisa notícias relacionadas, compara fontes independentes e
              verifica a autenticidade das imagens. Recebe uma avaliação
              estruturada da credibilidade de uma notícia.
            </p>
          </div>
          <div className="hero-note">
            <strong>Como funciona</strong>
            Três Workers independentes analisam a notícia. O resultado combina a
            diversidade das fontes, a consistência factual e a autenticidade das
            imagens.
          </div>
        </section>

        {!isDetailsView && (
          <form onSubmit={submitAnalysis} className="panel form-panel">
            <div className="section-heading">
              <span className="section-icon">＋</span>
              <h2>Nova análise</h2>
            </div>
            <div className="field">
              <label htmlFor="news-url">URL da notícia</label>
              <input
                id="news-url"
                type="url"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://exemplo.pt/noticia"
                required={!showManualForm}
              />
            </div>
            <button
              type="button"
              className="manual-toggle"
              onClick={() => setShowManualForm(!showManualForm)}
            >
              {showManualForm
                ? "Esconder formulário"
                : "Inserir dados manualmente"}
            </button>
            {showManualForm && (
              <>
                <div className="field">
                  <label htmlFor="news-title">Título da notícia</label>
                  <input
                    id="news-title"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="Introduz o título da notícia"
                    minLength={3}
                    maxLength={500}
                  />
                </div>
                <div className="field">
                  <label htmlFor="news-content">Conteúdo</label>
                  <textarea
                    id="news-content"
                    value={content}
                    onChange={(e) => setContent(e.target.value)}
                    placeholder="Cola aqui o conteúdo da notícia..."
                    minLength={20}
                    maxLength={30000}
                  />
                </div>
              </>
            )}
            <div className="field">
              <label htmlFor="news-language">Idioma</label>
              <select
                id="news-language"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
              >
                <option value="pt">Português</option>
                <option value="en">Inglês</option>
              </select>
            </div>
            <div className="submit-row">
              <button type="submit" className="primary-btn" disabled={loading}>
                {loading ? "A analisar..." : "Analisar notícia →"}
              </button>
              <span className="form-hint">
                A análise demora alguns segundos.
              </span>
            </div>
            {error && <p className="error">{error}</p>}
          </form>
        )}
        {loading && (
          <section className="panel loading-panel">
            <div className="spinner" />
            <div>
              <strong>A análise está em curso</strong>
              <p>
                Os três Workers estão a processar a notícia. Esta página
                atualiza automaticamente.
              </p>
            </div>
          </section>
        )}

        {analysis && (
          <section className="results">
            <div className="results-head">
              <div>
                <span className="eyebrow">Relatório de análise</span>
                <h2>Resultado da análise</h2>
              </div>
              <span className="status-chip">
                ● {statusLabels[analysis.status] || analysis.status}
              </span>
            </div>

            <div className="score-panel">
              <div>
                <span className="score-label">Pontuação global</span>
                <strong className="score-number">
                  {score !== null && score !== undefined
                    ? score
                    : analysis.status === "inconclusive"
                      ? "Inconclusiva"
                      : analysis.status === "failed"
                        ? "Falhou"
                        : "A aguardar"}
                  {score !== null && score !== undefined && (
                    <span style={{ fontSize: 20, color: "#aeb9d1" }}>/100</span>
                  )}
                </strong>
                <span className="score-sub">
                  {scoreMethod} Worker1 contribui para a confiança da análise.
                </span>
              </div>
              <div className="score-right">
                <span className={`reliability-chip tone-${reliability.tone}`}>
                  {reliability.label}
                </span>
                <p className="score-explain">{reliability.description}</p>
              </div>
            </div>

            <div className="analysis-meta">
              <span>ID: {analysis.analysis_id}</span>
              {analysis.title && <span>Notícia: {analysis.title}</span>}
            </div>

            <div className="workers-title">
              <h3>Análise por Worker</h3>
              <span>
                Resultados da pesquisa, comparação e verificação visual
              </span>
            </div>

            <div className="worker-grid">
              {visibleWorkerKeys.map((worker) => {
                const result = analysis.workers?.[worker];
                const info = workerInfo[worker];
                const rawDetails = result?.result ?? result ?? {};

                const displayedStatus =
                  worker === "worker3" &&
                    worker3Finished &&
                    !worker3DelayElapsed
                    ? "A aguardar pontuação"
                    : statusLabels[result?.status] ||
                    result?.status ||
                    "Pendente";

                const workerScore =
                  worker === "worker1" ? rawDetails?.confidence : result?.score;

                const scoreIsVisible =
                  worker === "worker1"
                    ? worker1Finished
                    : worker === "worker2"
                      ? worker1Finished && worker2Finished
                      : worker1Finished &&
                      worker2Finished &&
                      worker3Finished &&
                      worker3DelayElapsed;

                const displayedScore = scoreIsVisible ? workerScore : null;

                const numericScore =
                  typeof displayedScore === "number"
                    ? Math.max(0, Math.min(100, displayedScore))
                    : null;

                const scoreLabel =
                  worker === "worker1"
                    ? "Confiança da pesquisa"
                    : worker === "worker2"
                      ? "Consistência factual"
                      : "Autenticidade das imagens";

                return (
                  <article className="panel worker-card" key={worker}>
                    <div className="worker-top">
                      <span className="worker-index">WORKER {info.number}</span>
                      <span className="worker-state">{displayedStatus}</span>
                    </div>
                    <h4>{info.title}</h4>
                    <p className="worker-desc">{info.description}</p>
                    <p className="worker-desc">{scoreLabel}</p>
                    <div className="worker-score-row">
                      <strong className="worker-score">
                        {displayedScore !== null && displayedScore !== undefined
                          ? displayedScore
                          : worker === "worker2" &&
                            worker2Finished &&
                            result?.status === "inconclusive"
                            ? "Inconclusiva"
                            : result?.status === "failed"
                              ? "Falhou"
                              : "N/A"}
                      </strong>

                      <span className="worker-outof">
                        {displayedScore !== null && displayedScore !== undefined
                          ? "/ 100"
                          : worker === "worker2" &&
                            worker2Finished &&
                            result?.status === "inconclusive"
                            ? ""
                            : "A aguardar pontuação"}
                      </span>
                    </div>
                    <div className="score-track">
                      <div
                        className="score-fill"
                        style={{ width: `${numericScore ?? 0}%` }}
                      />
                    </div>
                    <details className="details">
                      <summary>Ver detalhes da análise</summary>
                      <div className="details-content">
                        {result ? (
                          renderWorkerDetails(worker, rawDetails)
                        ) : (
                          <span className="muted">
                            Este Worker ainda não entregou resultados.
                          </span>
                        )}
                      </div>
                    </details>
                  </article>
                );
              })}
            </div>

            <p
              style={{
                margin: "18px 2px 0",
                color: "#8993a6",
                fontSize: 11,
                lineHeight: 1.6,
              }}
            >
              A classificação é um indicador interno do TruthCheck. Uma
              pontuação inconclusiva significa falta de evidências suficientes,
              não prova que a notícia seja verdadeira ou falsa.
            </p>
          </section>
        )}
      </main>

      <footer className="footer">TRUTHCHECK · SISTEMAS DISTRIBUÍDOS</footer>
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
