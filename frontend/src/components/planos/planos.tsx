"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Plus, Target, TrendingDown, TrendingUp, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useAuth } from "@/components/auth-context";
import { Button, Card, Empty, Pill, Skeleton } from "@/components/ui/primitives";
import { api, type PlanoAcao } from "@/lib/api";
import { cn, fmtDateTime } from "@/lib/utils";

const campo = "w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand";

/** Formulário do combinado com o operador: trecho do script (opcional), o que foi combinado e o prazo. */
export function NovoPlano({
  operador,
  trechos,
  avaliacaoId,
  inicialTrecho,
  onCriado,
  onCancelar,
}: {
  operador: string;
  trechos: string[];
  avaliacaoId?: number;
  inicialTrecho?: string;
  onCriado?: (p: PlanoAcao) => void;
  onCancelar?: () => void;
}) {
  const qc = useQueryClient();
  const [trecho, setTrecho] = useState(inicialTrecho ?? trechos[0] ?? "");
  const [combinado, setCombinado] = useState("");
  const [prazo, setPrazo] = useState("");
  const criar = useMutation({
    mutationFn: () =>
      api.criarPlano({ operador, combinado: combinado.trim(), item_texto: trecho || null, prazo: prazo || null, avaliacao_id: avaliacaoId ?? null }),
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ["planos"] });
      toast.success("Plano de ação registrado: a evolução aparece na página do operador");
      setCombinado("");
      onCriado?.(p);
    },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <div className="space-y-2 rounded-xl border border-line p-3">
      <label className="block">
        <span className="mb-1 block text-[11px] font-medium text-ink-muted">Trecho do script (acompanha se o erro cai)</span>
        <select value={trecho} onChange={(e) => setTrecho(e.target.value)} className={cn(campo, "h-9")}>
          <option value="">Combinado livre (sem trecho do script)</option>
          {trechos.map((t) => (
            <option key={t} value={t}>
              {t.length > 110 ? `${t.slice(0, 110)}…` : t}
            </option>
          ))}
        </select>
      </label>
      <textarea
        value={combinado}
        onChange={(e) => setCombinado(e.target.value)}
        rows={2}
        maxLength={2000}
        placeholder="O que foi combinado (ex.: treinar a abertura com o script na mesa por uma semana)"
        aria-label="Combinado"
        className={cn(campo, "resize-none py-2")}
      />
      <div className="flex flex-wrap items-end justify-between gap-2">
        <label>
          <span className="mb-1 block text-[11px] font-medium text-ink-muted">Prazo (opcional)</span>
          <input type="date" value={prazo} onChange={(e) => setPrazo(e.target.value)} className={cn(campo, "h-9 w-44")} />
        </label>
        <div className="flex gap-2">
          {onCancelar && (
            <Button size="sm" variant="ghost" onClick={onCancelar}>
              Cancelar
            </Button>
          )}
          <Button size="sm" variant="primary" disabled={combinado.trim().length < 3} loading={criar.isPending} onClick={() => criar.mutate()}>
            <Target className="h-3.5 w-3.5" /> Registrar plano
          </Button>
        </div>
      </div>
    </div>
  );
}

const TENDENCIA: Record<string, { txt: string; tom: "good" | "warn" | "critical" | "neutral"; icone?: React.ReactNode }> = {
  melhorou: { txt: "melhorou", tom: "good", icone: <TrendingDown className="h-3 w-3" /> },
  piorou: { txt: "piorou", tom: "critical", icone: <TrendingUp className="h-3 w-3" /> },
  estavel: { txt: "sem mudança", tom: "warn" },
  aguardando: { txt: "aguardando avaliações (mín. 2)", tom: "neutral" },
  sem_base: { txt: "sem avaliações antes para comparar", tom: "neutral" },
};

/** Planos de ação do operador: combinado, prazo, status e a evolução do erro no trecho (antes × depois). */
export function PlanosOperador({ operador, trechos }: { operador: string; trechos: string[] }) {
  const qc = useQueryClient();
  const { podeApontar } = useAuth();
  const { data } = useQuery({ queryKey: ["planos", operador], queryFn: () => api.planos({ operador }) });
  const [novo, setNovo] = useState<string | null>(null);
  const mudar = useMutation({
    mutationFn: ({ id, status }: { id: number; status: PlanoAcao["status"] }) => api.encerrarPlano(id, status),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["planos"] }),
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Card
      title="Planos de ação"
      subtitle="Combinados da devolutiva e se o operador melhorou no trecho (erro antes × depois do combinado)"
      action={
        podeApontar && novo === null ? (
          <Button size="sm" variant="soft" onClick={() => setNovo("")}>
            <Plus className="h-3.5 w-3.5" /> Novo plano
          </Button>
        ) : undefined
      }
    >
      {novo !== null && <NovoPlano operador={operador} trechos={trechos} inicialTrecho={novo || undefined} onCriado={() => setNovo(null)} onCancelar={() => setNovo(null)} />}
      {!data ? (
        <Skeleton className="h-24" />
      ) : !data.itens.length ? (
        novo === null && <Empty icon={<Target className="h-5 w-5" />} title="Nenhum plano de ação ainda" />
      ) : (
        <ul className="mt-2 divide-y divide-line">
          {data.itens.map((p) => {
            const t = p.evolucao ? TENDENCIA[p.evolucao.tendencia] : null;
            const venceu = p.status === "aberto" && p.prazo && p.prazo < new Date().toISOString().slice(0, 10);
            return (
              <li key={p.id} className={cn("py-3", p.status !== "aberto" && "opacity-70")}>
                <div className="flex flex-wrap items-start gap-2">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-ink">{p.combinado}</p>
                    {p.item_texto && <p className="mt-0.5 line-clamp-2 text-[11px] text-ink-muted">Trecho: {p.item_texto}</p>}
                    <p className="mt-0.5 text-[11px] text-ink-muted">
                      {p.criado_por ? `${p.criado_por} · ` : ""}
                      {fmtDateTime(p.criado_em)}
                      {p.prazo ? ` · prazo ${p.prazo.split("-").reverse().join("/")}` : ""}
                      {p.encerrado_em ? ` · ${p.status === "concluido" ? "concluído" : "cancelado"} por ${p.encerrado_por}` : ""}
                    </p>
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                    {venceu && <Pill tone="critical">prazo vencido</Pill>}
                    {t && (
                      <Pill tone={t.tom}>
                        {t.icone} {t.txt}
                      </Pill>
                    )}
                    {p.status === "aberto" && podeApontar && (
                      <>
                        <Button size="sm" variant="ghost" onClick={() => mudar.mutate({ id: p.id, status: "concluido" })} title="Concluir">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Concluir
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => mudar.mutate({ id: p.id, status: "cancelado" })} title="Cancelar plano">
                          <X className="h-3.5 w-3.5" />
                        </Button>
                      </>
                    )}
                    {p.status !== "aberto" && podeApontar && (
                      <Button size="sm" variant="ghost" onClick={() => mudar.mutate({ id: p.id, status: "aberto" })}>
                        Reabrir
                      </Button>
                    )}
                  </div>
                </div>
                {p.evolucao && p.evolucao.antes.avaliados + p.evolucao.depois.avaliados > 0 && (
                  <div className="mt-2 grid max-w-md grid-cols-2 gap-2 text-[11px]">
                    <Barra rotulo="Antes (30 dias)" taxa={p.evolucao.antes} />
                    <Barra rotulo="Depois do combinado" taxa={p.evolucao.depois} />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

function Barra({ rotulo, taxa }: { rotulo: string; taxa: { avaliados: number; erros: number; erro_pct: number | null } }) {
  return (
    <div className="rounded-lg bg-raised px-2.5 py-1.5">
      <div className="flex justify-between text-ink-muted">
        <span>{rotulo}</span>
        <span className="num">{taxa.avaliados ? `${taxa.erros}/${taxa.avaliados}` : "—"}</span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface">
        <div className="h-full rounded-full bg-red-500/70" style={{ width: `${taxa.erro_pct ?? 0}%` }} />
      </div>
      <div className="num mt-0.5 font-medium text-ink-2">{taxa.erro_pct == null ? "sem avaliações" : `${taxa.erro_pct.toLocaleString("pt-BR")}% de erro`}</div>
    </div>
  );
}
