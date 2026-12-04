import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs));

// ---------------------------------------------------------------- categorias
// Fixas do código + as criadas pelo admin a partir de "Outros" (entram por registrarCategorias, vindas de /taxonomy).
export const CATEGORIAS: string[] = [
  "EM_NEGOCIACAO",
  "NAO_E_O_CLIENTE",
  "SEM_INTERESSE",
  "LIGACAO_MUDA",
  "CAIXA_POSTAL",
  "INDETERMINADO",
  "OUTROS",
];

export const CAT_LABEL: Record<string, string> = {
  EM_NEGOCIACAO: "Em negociação",
  NAO_E_O_CLIENTE: "Não é o cliente",
  SEM_INTERESSE: "Sem interesse",
  LIGACAO_MUDA: "Ligação muda",
  CAIXA_POSTAL: "Caixa postal",
  INDETERMINADO: "Indeterminado",
  OUTROS: "Outros",
  PENDENTE: "Pendente",
  MUDA_OU_CAIXA: "Muda ou caixa postal",
  NAO_TABULADO: "Não tabulado",
  OUTRO: "Outra tabulação",
  VARIAS: "Várias categorias",
};

/** Resultados criados pelo admin (a partir de "Outros") passam a valer em todas as telas: rótulo e lista. */
export function registrarCategorias(tax: Record<string, { label: string }>) {
  for (const [k, v] of Object.entries(tax)) {
    if (!CAT_LABEL[k] || !CATEGORIAS.includes(k)) CAT_LABEL[k] = v.label;
    if (!CATEGORIAS.includes(k)) CATEGORIAS.splice(CATEGORIAS.indexOf("OUTROS"), 0, k); // antes de "Outros"
  }
}

export const GRAV_LABEL: Record<string, string> = { alta: "Alta", media: "Média", baixa: "Baixa" };

export const catColor = (c?: string | null) => (c && CAT_LABEL[c] ? `var(--cat-${c}, var(--series-neutral))` : "var(--series-neutral)");
export const catLabel = (c?: string | null) => (c ? CAT_LABEL[c] ?? c : "Pendente");

export const STATUS_LABEL: Record<string, string> = {
  pendente: "Sem gravação",
  pendente_avaliacao: "Aguardando avaliação",
  em_avaliacao: "Em avaliação",
  avaliada: "Avaliada",
  nao_avaliavel: "Não avaliável",
  erro: "Erro",
};

/** Estado da gravação (baixada do Argus sob demanda e apagada depois de 48 h sem uso). */
export const AUDIO_LABEL: Record<string, string> = {
  nao_baixado: "No Argus",
  baixando: "Buscando no Argus",
  disponivel: "No servidor",
  falhou: "Falha no download",
  indisponivel: "Sem gravação",
  expirado: "Apagada do servidor",
};

export const fmtBytes = (n?: number | null) => {
  if (n == null) return "–";
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} MB`;
  return `${(n / 1024 ** 3).toLocaleString("pt-BR", { maximumFractionDigits: 2 })} GB`;
};

/** Segundos curtos para tempos de download: 0,8 s · 12 s · 1min 05s */
export const fmtSeg = (s?: number | null) =>
  s == null ? "–" : s < 10 ? `${s.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} s` : s < 60 ? `${Math.round(s)} s` : fmtDur(s);

export const DESLIG_LABEL: Record<string, string> = { CLIENTE: "Cliente", OPERADOR: "Operador", OUTRO: "Outro" };

// ---------------------------------------------------------------- formatação
const nf = new Intl.NumberFormat("pt-BR");
export const fmtInt = (n?: number | null) => (n == null ? "–" : nf.format(Math.round(n)));
export const fmtCompact = (n: number) =>
  new Intl.NumberFormat("pt-BR", { notation: n >= 10000 ? "compact" : "standard", maximumFractionDigits: 1 }).format(n);
export const fmtPct = (n?: number | null, d = 1) =>
  n == null ? "–" : `${n.toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d })}%`;

/** Valores em dólar: centavos quando pequeno (US$ 0,0046), 2 casas quando grande. */
export const fmtUsd = (n?: number | null) => {
  if (n == null) return "–";
  const d = n !== 0 && Math.abs(n) < 0.1 ? 4 : 2;
  return `US$ ${n.toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d })}`;
};

export const fmtDur = (s?: number | null) => {
  if (s == null || Number.isNaN(s)) return "–";
  const m = Math.floor(s / 60);
  const r = Math.round(s % 60);
  return m ? `${m}min ${String(r).padStart(2, "0")}s` : `${r}s`;
};
export const fmtClock = (s?: number | null) => {
  if (s == null || !Number.isFinite(s)) return "0:00";
  return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
};

export const fmtDateTime = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "–";
export const fmtDay = (iso: string) => {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("pt-BR", { day: "2-digit", month: "short" }).replace(".", "");
};

export const fmtAgo = (iso?: string | null) => {
  if (!iso) return "nunca";
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 60) return "agora há pouco";
  if (diff < 3600) return `há ${Math.floor(diff / 60)} min`;
  if (diff < 86400) return `há ${Math.floor(diff / 3600)} h`;
  return `há ${Math.floor(diff / 86400)} d`;
};

export const fmtPhone = (p?: string | null) => {
  if (!p) return "–";
  const d = p.replace(/\D/g, "");
  if (d.length === 11) return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
  if (d.length === 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
  return p;
};

/** Mascara o telefone para exibição em listas (LGPD): (11) 9••••-1234 */
export const maskPhone = (p?: string | null) => {
  if (!p) return "–";
  const d = p.replace(/\D/g, "");
  if (d.length < 8) return p;
  return `(${d.slice(0, 2)}) ${d.slice(2, 3)}••••-${d.slice(-4)}`;
};

export const isoDate = (d: Date) => {
  const z = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return z.toISOString().slice(0, 10);
};

export const initials = (name?: string | null) =>
  (name || "?")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");

export const DESLIG_AUSENTE_DICA =
  "O Argus não envia quem desligou pela API. Salve o relatório da discadora na pasta configurada (DISCADORA_CSV_DIR) para preencher.";
