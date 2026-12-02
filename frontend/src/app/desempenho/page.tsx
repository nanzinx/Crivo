"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, FileSpreadsheet, Table2 } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Button, Empty, Select, Skeleton } from "@/components/ui/primitives";
import { api, desempenho, desempenhoXlsxUrl, operadorUrl, type ColunaDesempenho, type DesempenhoFiltros, type LinhaDesempenho, type StatusCelula } from "@/lib/api";
import { cn, fmtDur, fmtInt, isoDate } from "@/lib/utils";

const PERIODOS = [
  { id: "hoje", label: "Hoje", dias: 1 },
  { id: "7d", label: "Últimos 7 dias", dias: 7 },
  { id: "30d", label: "Últimos 30 dias", dias: 30 },
  { id: "mes", label: "Este mês", dias: 0 },
  { id: "custom", label: "Personalizado", dias: -1 },
];

function intervalo(id: string, ini: string, fim: string): { data_inicio: string; data_fim: string } {
  const hoje = new Date();
  if (id === "custom") return { data_inicio: ini, data_fim: fim };
  if (id === "mes") return { data_inicio: isoDate(new Date(hoje.getFullYear(), hoje.getMonth(), 1)), data_fim: isoDate(hoje) };
  const dias = PERIODOS.find((p) => p.id === id)?.dias ?? 7;
  return { data_inicio: isoDate(new Date(hoje.getTime() - (dias - 1) * 864e5)), data_fim: isoDate(hoje) };
}

const TOM: Record<string, string> = {
  ok: "bg-good/10 text-ink",
  atencao: "bg-warn/20 text-ink",
  ruim: "bg-critical/15 text-critical font-semibold",
};

function fmt(c: ColunaDesempenho, v: number | null | undefined) {
  if (v == null) return "—";
  switch (c.formato) {
    case "duracao":
      return fmtDur(v);
    case "segundos":
      return `${v.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} s`;
    case "pct":
      return `${v.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`;
    case "decimal":
      return v.toLocaleString("pt-BR", { maximumFractionDigits: 1 });
    default:
      return fmtInt(v);
  }
}

function dicaMeta(c: ColunaDesempenho, meta: number | null, status: StatusCelula) {
  if (meta == null || !c.sentido) return c.rotulo;
  const m = c.formato === "duracao" ? fmtDur(meta) : `${meta.toLocaleString("pt-BR")} ${c.unidade}`;
  const st = status === "ruim" ? " · fora da meta" : status === "atencao" ? " · perto do limite" : status === "ok" ? " · dentro da meta" : "";
  return `${c.rotulo}: meta ${c.sentido === "max" ? "até" : "no mínimo"} ${m}${st}`;
}

export default function Page() {
  const [periodo, setPeriodo] = useState("7d");
  const [ini, setIni] = useState(isoDate(new Date(Date.now() - 6 * 864e5)));
  const [fim, setFim] = useState(isoDate(new Date()));
  const [grupo, setGrupo] = useState("");
  const [agrupar, setAgrupar] = useState<"operador" | "equipe">("operador");
  const [ordem, setOrdem] = useState<{ chave: string; desc: boolean }>({ chave: "ligacoes", desc: true });

  const filtros: DesempenhoFiltros = { ...intervalo(periodo, ini, fim), grupo: grupo || undefined, agrupar };
  const { data, isLoading, error, dataUpdatedAt } = useQuery({ queryKey: ["desempenho", filtros], queryFn: () => desempenho(filtros), refetchInterval: 5 * 60_000 });
  const { data: op } = useQuery({ queryKey: ["filters-options"], queryFn: api.options });

  const grupos = useMemo(() => {
    const out: { nome: string; cols: ColunaDesempenho[] }[] = [];
    for (const c of data?.colunas ?? []) {
      const g = out[out.length - 1];
      if (g && g.nome === c.grupo_coluna) g.cols.push(c);
      else out.push({ nome: c.grupo_coluna, cols: [c] });
    }
    return out;
  }, [data]);
  const colunas = grupos.flatMap((g) => g.cols);

  const linhas = useMemo(() => {
    const l = [...(data?.linhas ?? [])];
    const val = (x: LinhaDesempenho) => (ordem.chave === "nome" ? null : x.celulas[ordem.chave]?.v ?? null);
    l.sort((a, b) => {
      if (ordem.chave === "nome") return ordem.desc ? b.nome.localeCompare(a.nome) : a.nome.localeCompare(b.nome);
      const va = val(a), vb = val(b);
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      return ordem.desc ? vb - va : va - vb;
    });
    return l;
  }, [data, ordem]);

  const ordenar = (chave: string) => setOrdem((o) => ({ chave, desc: o.chave === chave ? !o.desc : chave !== "nome" }));
  const Seta = ({ chave }: { chave: string }) =>
    ordem.chave === chave ? ordem.desc ? <ArrowDown className="inline h-3 w-3" /> : <ArrowUp className="inline h-3 w-3" /> : null;

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs text-ink-muted">
            {data?.escopo.restrito ? `Sua equipe: ${data.escopo.grupos?.join(", ") || "nenhuma vinculada"}` : "Todas as equipes"} · cores conforme as metas{dataUpdatedAt ? ` · atualizado às ${new Date(dataUpdatedAt).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}` : ""}
          </p>
          <h1 className="text-2xl font-semibold tracking-tight">Desempenho</h1>
        </div>
        <a href={desempenhoXlsxUrl(filtros)} className="inline-flex" title="Planilha com resumo, operadores, equipes e metas">
          <Button variant="primary" size="sm">
            <FileSpreadsheet className="h-3.5 w-3.5" /> Exportar Excel
          </Button>
        </a>
      </header>

      <div className="flex flex-wrap items-end gap-2">
        <Select aria-label="Período" value={periodo} onChange={(e) => setPeriodo(e.target.value)} className="w-44">
          {PERIODOS.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
            </option>
          ))}
        </Select>
        {periodo === "custom" && (
          <>
            <input type="date" value={ini} onChange={(e) => setIni(e.target.value)} className="h-9 rounded-xl border border-line bg-surface px-3 text-sm" aria-label="De" />
            <input type="date" value={fim} onChange={(e) => setFim(e.target.value)} className="h-9 rounded-xl border border-line bg-surface px-3 text-sm" aria-label="Até" />
          </>
        )}
        <Select aria-label="Equipe" value={grupo} onChange={(e) => setGrupo(e.target.value)} className="w-56">
          <option value="">Todas as equipes</option>
          {(op?.grupos ?? []).map((g) => (
            <option key={g.nome} value={g.nome}>
              {g.nome}
            </option>
          ))}
        </Select>
        <div className="flex rounded-xl border border-line bg-surface p-0.5 text-sm">
          {(["operador", "equipe"] as const).map((a) => (
            <button key={a} onClick={() => setAgrupar(a)} className={cn("h-8 rounded-lg px-3", agrupar === a ? "bg-raised font-medium text-ink" : "text-ink-muted")}>
              {a === "operador" ? "Por operador" : "Por equipe"}
            </button>
          ))}
        </div>
      </div>

      <section className="card min-w-0 overflow-hidden p-0">
        {isLoading ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 8 }).map((_, i) => (
              <Skeleton key={i} className="h-8" />
            ))}
          </div>
        ) : error ? (
          <p className="p-6 text-sm text-critical">{(error as Error).message}</p>
        ) : !data || data.linhas.length === 0 ? (
          <Empty icon={<Table2 className="h-5 w-5" />} title="Sem ligações no período">
            Escolha outro período ou equipe.
          </Empty>
        ) : (
          <div className="scroll-thin max-h-[70vh] overflow-auto">
            <table className="w-max min-w-full border-separate border-spacing-0 text-xs">
              <thead className="sticky top-0 z-20 bg-surface">
                <tr>
                  <th rowSpan={2} className="sticky left-0 z-30 border-b border-r border-line bg-surface px-3 py-2 text-left font-medium text-ink-muted">
                    <button onClick={() => ordenar("nome")} className="hover:text-ink">
                      {agrupar === "operador" ? "Operador" : "Equipe"} <Seta chave="nome" />
                    </button>
                  </th>
                  {grupos.map((g) => (
                    <th key={g.nome} colSpan={g.cols.length} className="border-b border-l border-line bg-raised/60 px-3 py-1.5 text-center text-[11px] font-semibold uppercase tracking-wide text-ink-2">
                      {g.nome}
                    </th>
                  ))}
                </tr>
                <tr>
                  {colunas.map((c, i) => (
                    <th
                      key={c.chave}
                      title={dicaMeta(c, c.meta, null)}
                      className={cn("whitespace-nowrap border-b border-line px-3 py-2 text-right font-medium text-ink-muted", grupos.some((g) => g.cols[0] === c) && i > 0 && "border-l")}
                    >
                      <button onClick={() => ordenar(c.chave)} className="hover:text-ink">
                        {c.rotulo} <Seta chave={c.chave} />
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {linhas.map((l) => (
                  <Linha key={l.chave} l={l} colunas={colunas} grupos={grupos} agrupar={agrupar} />
                ))}
              </tbody>
              <tfoot className="sticky bottom-0 z-20 bg-surface">
                <Linha l={data.totais} colunas={colunas} grupos={grupos} agrupar={agrupar} total />
              </tfoot>
            </table>
          </div>
        )}
      </section>
      <p className="text-[11px] text-ink-muted">
        Verde: dentro da meta · amarelo: perto do limite · vermelho: fora da meta. Passe o mouse para ver a meta. As metas são ajustadas em Configuração.
      </p>
    </div>
  );
}

function Linha({
  l,
  colunas,
  grupos,
  agrupar,
  total,
}: {
  l: LinhaDesempenho;
  colunas: ColunaDesempenho[];
  grupos: { nome: string; cols: ColunaDesempenho[] }[];
  agrupar: "operador" | "equipe";
  total?: boolean;
}) {
  return (
    <tr className={cn("group", total ? "font-semibold" : "hover:bg-raised/40")}>
      <td className={cn("sticky left-0 z-10 whitespace-nowrap border-r border-line px-3 py-2", total ? "border-t-2 bg-raised" : "border-b bg-surface group-hover:bg-raised")}>
        {total || agrupar === "equipe" ? (
          <span>
            {l.nome}
            {l.operadores != null && <span className="ml-1 font-normal text-ink-muted">· {l.operadores} op.</span>}
          </span>
        ) : (
          <Link href={operadorUrl(l.nome)} className="font-medium hover:text-brand hover:underline">
            {l.nome}
          </Link>
        )}
        {!total && agrupar === "operador" && l.equipe && <div className="text-[11px] font-normal text-ink-muted">{l.equipe}</div>}
      </td>
      {colunas.map((c, i) => {
        const cel = l.celulas[c.chave];
        return (
          <td
            key={c.chave}
            title={dicaMeta(c, cel?.meta ?? null, cel?.status ?? null)}
            className={cn(
              "num whitespace-nowrap px-3 py-2 text-right",
              total ? "border-t-2 border-line bg-raised" : "border-b border-line",
              grupos.some((g) => g.cols[0] === c) && i > 0 && "border-l",
              cel?.status && TOM[cel.status],
            )}
          >
            {fmt(c, cel?.v)}
          </td>
        );
      })}
    </tr>
  );
}
