"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertOctagon, AlertTriangle, Ban, Bot, Info, PhoneCall } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { useAuth } from "@/components/auth-context";
import { Button, Empty, Select } from "@/components/ui/primitives";
import { api, operadorUrl, type Apontamento, type GravidadeEvento } from "@/lib/api";
import { cn, fmtDateTime } from "@/lib/utils";

export const GRAVIDADE_EVENTO = {
  info: { label: "Informativo", icon: Info, ponto: "bg-brand-soft text-brand-ink", pill: "bg-brand-soft text-brand-ink" },
  atencao: { label: "Atenção", icon: AlertTriangle, ponto: "bg-warn/20 text-ink", pill: "bg-warn/15 text-ink" },
  critico: { label: "Crítico", icon: AlertOctagon, ponto: "bg-critical/10 text-critical", pill: "bg-critical/10 text-critical" },
} as const;

/** Unidade do valor/meta de cada tipo automático (sem unidade = só contagem, não mostra "valor × meta"). */
const UNIDADE_EVENTO: Record<string, string> = {
  atraso: "min",
  pausa_excedida: "min",
  tma_acima: "s",
  tempo_reacao_alto: "s",
  nota_baixa: "pts",
  divergencia_tabulacao: "%",
  ligacoes_curtas: "%",
  mudas_excesso: "%",
  baixo_volume: "ligações",
};

const num = (v: number) => v.toLocaleString("pt-BR", { maximumFractionDigits: 1 });

/** "Valor 25 min · meta 10 min" dos apontamentos automáticos que têm meta; null quando não se aplica. */
export function valorContraMeta(e: Pick<Apontamento, "tipo" | "valor" | "meta">): string | null {
  const un = UNIDADE_EVENTO[e.tipo];
  if (un === undefined || e.valor == null || e.meta == null) return null;
  return `${num(e.valor)} ${un} · meta ${num(e.meta)} ${un}`;
}

/** AAAA-MM-DD -> dd/mm/aaaa (sem passar por fuso). */
export const fmtData = (iso: string) => iso.split("-").reverse().join("/");

export function GravidadeEventoPill({ g, className }: { g: GravidadeEvento; className?: string }) {
  const { label, icon: Icon, pill } = GRAVIDADE_EVENTO[g] ?? GRAVIDADE_EVENTO.info;
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium", pill, className)}>
      <Icon className="h-3 w-3" /> {label}
    </span>
  );
}

export type FiltroEvento = { tipo: string; gravidade: string; origem: string };
export const SEM_FILTRO: FiltroEvento = { tipo: "", gravidade: "", origem: "" };

export function filtrarEventos(itens: Apontamento[], f: FiltroEvento) {
  return itens.filter((e) => (!f.tipo || e.tipo === f.tipo) && (!f.gravidade || e.gravidade === f.gravidade) && (!f.origem || e.origem === f.origem));
}

/** Filtros por tipo, gravidade e origem (controlado: quem usa decide se filtra no cliente ou no servidor). */
export function FiltrosEvento({ valor, onChange }: { valor: FiltroEvento; onChange: (f: FiltroEvento) => void }) {
  const { data: tipos } = useQuery({ queryKey: ["eventos", "tipos"], queryFn: api.eventoTipos, staleTime: 300_000 });
  const set = (k: keyof FiltroEvento) => (e: React.ChangeEvent<HTMLSelectElement>) => onChange({ ...valor, [k]: e.target.value });
  return (
    <div className="flex flex-wrap gap-2">
      <Select aria-label="Tipo de apontamento" value={valor.tipo} onChange={set("tipo")} className="w-48">
        <option value="">Todos os tipos</option>
        {tipos?.map((t) => (
          <option key={t.codigo} value={t.codigo}>
            {t.nome}
          </option>
        ))}
      </Select>
      <Select aria-label="Gravidade" value={valor.gravidade} onChange={set("gravidade")} className="w-40">
        <option value="">Toda gravidade</option>
        {(Object.keys(GRAVIDADE_EVENTO) as GravidadeEvento[]).map((g) => (
          <option key={g} value={g}>
            {GRAVIDADE_EVENTO[g].label}
          </option>
        ))}
      </Select>
      <Select aria-label="Origem" value={valor.origem} onChange={set("origem")} className="w-40">
        <option value="">Toda origem</option>
        <option value="manual">Manual</option>
        <option value="automatico">Automático</option>
      </Select>
    </div>
  );
}

/** Lista cronológica (mais recente primeiro) dos apontamentos. Anulados aparecem riscados, com o motivo. */
export function Timeline({ itens, mostrarOperador = false, vazio }: { itens: Apontamento[]; mostrarOperador?: boolean; vazio?: string }) {
  if (!itens.length) return <Empty title={vazio ?? "Nenhum apontamento"} />;
  return (
    <ol className="relative">
      {itens.map((e, i) => (
        <ItemEvento key={e.id} e={e} ultimo={i === itens.length - 1} mostrarOperador={mostrarOperador} />
      ))}
    </ol>
  );
}

function ItemEvento({ e, ultimo, mostrarOperador }: { e: Apontamento; ultimo: boolean; mostrarOperador: boolean }) {
  const { podeAnularEvento } = useAuth();
  const qc = useQueryClient();
  const [anulando, setAnulando] = useState(false);
  const [motivo, setMotivo] = useState("");
  const g = GRAVIDADE_EVENTO[e.gravidade] ?? GRAVIDADE_EVENTO.info;
  const auto = e.origem === "automatico";
  const Icone = e.anulado ? Ban : auto ? Bot : g.icon;
  const vsMeta = auto ? valorContraMeta(e) : null;
  const anular = useMutation({
    mutationFn: () => api.anularEvento(e.id, motivo.trim()),
    onSuccess: () => {
      toast.success("Apontamento anulado");
      setAnulando(false);
      setMotivo("");
      qc.invalidateQueries({ queryKey: ["eventos"] });
    },
    onError: (err) => toast.error((err as Error).message),
  });

  return (
    <li className="relative flex gap-3 pb-5 last:pb-0">
      {!ultimo && <span className="absolute left-[15px] top-8 h-[calc(100%-2rem)] w-px bg-line" aria-hidden />}
      <span className={cn("z-[1] grid h-8 w-8 shrink-0 place-items-center rounded-full", e.anulado ? "bg-raised text-ink-muted" : g.ponto)} aria-hidden>
        <Icone className="h-4 w-4" />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className={cn("text-sm font-medium", e.anulado && "text-ink-muted line-through")}>{e.titulo}</span>
          <span className="rounded-full bg-raised px-2 py-0.5 text-[11px] font-medium text-ink-2">{e.tipo_nome}</span>
          {!e.anulado && <GravidadeEventoPill g={e.gravidade} />}
          {auto && (
            <span className="inline-flex items-center gap-1 rounded-full bg-raised px-2 py-0.5 text-[11px] text-ink-muted" title="Registrado pelo sistema a partir dos dados do dia">
              <Bot className="h-3 w-3" /> automático
            </span>
          )}
          {e.anulado && <span className="rounded-full bg-raised px-2 py-0.5 text-[11px] font-medium text-ink-muted">anulado</span>}
        </div>
        <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[11px] text-ink-muted">
          <span className="num">{fmtData(e.data)}</span>
          {mostrarOperador && (
            <>
              ·
              <Link href={operadorUrl(e.operador)} className="font-medium text-ink-2 hover:underline">
                {e.operador}
              </Link>
              {e.grupo && <span>({e.grupo})</span>}
            </>
          )}
          {e.autor_nome && !auto && <>· por {e.autor_nome}</>}
          {vsMeta && <span className="num font-medium text-ink-2">· {vsMeta}</span>}
        </p>
        {e.descricao && <p className={cn("mt-1 whitespace-pre-line text-sm text-ink-2", e.anulado && "text-ink-muted line-through")}>{e.descricao}</p>}
        {e.call_id && (
          <Link href={`/ligacoes?ligacao=${e.call_id}`} className="mt-1.5 inline-flex items-center gap-1 text-xs font-medium text-brand-ink hover:underline">
            <PhoneCall className="h-3 w-3" /> Ligação {e.call_data ? `de ${fmtDateTime(e.call_data)}` : `#${e.call_id}`}
          </Link>
        )}
        {e.anulado && (
          <p className="mt-1 text-xs text-ink-muted">
            Anulado{e.anulado_por ? ` por ${e.anulado_por}` : ""}
            {e.anulado_em ? ` em ${fmtDateTime(e.anulado_em)}` : ""}: {e.anulado_motivo}
          </p>
        )}
        {podeAnularEvento && !e.anulado && !anulando && (
          <button onClick={() => setAnulando(true)} className="mt-1.5 block text-[11px] text-ink-muted hover:text-critical hover:underline">
            Anular
          </button>
        )}
        {anulando && (
          <form
            className="mt-2 flex flex-wrap gap-2"
            onSubmit={(ev) => {
              ev.preventDefault();
              if (motivo.trim().length >= 3) anular.mutate();
            }}
          >
            <input
              autoFocus
              value={motivo}
              onChange={(ev) => setMotivo(ev.target.value)}
              maxLength={1000}
              placeholder="Motivo da anulação (obrigatório, fica registrado)"
              aria-label="Motivo da anulação"
              className="h-9 min-w-0 flex-1 rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand"
              onKeyDown={(ev) => ev.key === "Escape" && setAnulando(false)}
            />
            <Button type="submit" variant="danger" size="md" loading={anular.isPending} disabled={motivo.trim().length < 3}>
              Anular
            </Button>
            <Button type="button" variant="ghost" size="md" onClick={() => setAnulando(false)}>
              Cancelar
            </Button>
          </form>
        )}
      </div>
    </li>
  );
}
