"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot } from "lucide-react";
import { toast } from "sonner";
import { GRAVIDADE_EVENTO } from "@/components/eventos/timeline";
import { Card, Select, Skeleton } from "@/components/ui/primitives";
import { api, type EventoTipo, type GravidadeEvento } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Tipos de apontamento automático: o administrador liga/desliga cada um e escolhe a gravidade padrão. */
export function ApontamentosConfig() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["eventos", "tipos"], queryFn: api.eventoTipos });
  const salvar = useMutation({
    mutationFn: ({ codigo, ...d }: { codigo: string; ativo?: boolean; gravidade_padrao?: GravidadeEvento }) => api.salvarEventoTipo(codigo, d),
    onSuccess: (t) => {
      qc.setQueryData<EventoTipo[]>(["eventos", "tipos"], (ts) => ts?.map((x) => (x.codigo === t.codigo ? t : x)));
      toast.success(t.ativo ? `"${t.nome}" ligado` : `"${t.nome}" desligado`);
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const auto = data?.filter((t) => t.origem === "automatico") ?? [];

  return (
    <Card
      title="Apontamentos automáticos"
      subtitle="O sistema registra na linha do tempo do operador o que os dados do dia mostram, comparando com as metas da equipe (aba Metas). Tipo desligado deixa de gerar novos apontamentos."
    >
      {isLoading ? (
        <Skeleton className="h-64" />
      ) : (
        <ul className="divide-y divide-line">
          {auto.map((t) => (
            <li key={t.codigo} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
              <button
                role="switch"
                aria-checked={t.ativo}
                aria-label={`${t.ativo ? "Desligar" : "Ligar"} ${t.nome}`}
                disabled={salvar.isPending}
                onClick={() => salvar.mutate({ codigo: t.codigo, ativo: !t.ativo })}
                className={cn("relative h-6 w-11 shrink-0 rounded-full transition", t.ativo ? "bg-brand" : "bg-line")}
              >
                <span className={cn("absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all", t.ativo ? "left-[22px]" : "left-0.5")} />
              </button>
              <div className="min-w-0 flex-1 basis-60">
                <p className="flex items-center gap-1.5 text-sm font-medium">
                  <Bot className="h-3.5 w-3.5 text-ink-muted" aria-hidden /> {t.nome}
                  {!t.ativo && <span className="rounded-full bg-raised px-2 py-0.5 text-[11px] font-normal text-ink-muted">desligado</span>}
                </p>
                {t.descricao && <p className="text-xs text-ink-muted">{t.descricao}</p>}
              </div>
              <Select
                aria-label={`Gravidade padrão de ${t.nome}`}
                value={t.gravidade_padrao}
                disabled={salvar.isPending}
                onChange={(e) => salvar.mutate({ codigo: t.codigo, gravidade_padrao: e.target.value as GravidadeEvento })}
                className="w-40"
              >
                {(Object.keys(GRAVIDADE_EVENTO) as GravidadeEvento[]).map((g) => (
                  <option key={g} value={g}>
                    {GRAVIDADE_EVENTO[g].label}
                  </option>
                ))}
              </Select>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-xs text-ink-muted">
        O atraso tem gravidade pelos minutos (até 10 informativo, até 30 atenção, acima crítico). O TMO ainda não é medido: o Argus não informa o tempo
        de pós-atendimento.
      </p>
    </Card>
  );
}
