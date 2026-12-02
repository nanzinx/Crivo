"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Plus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useAuth } from "@/components/auth-context";
import { Button, Card, Skeleton } from "@/components/ui/primitives";
import { api, type SupervisaoFiltros } from "@/lib/api";
import { NovoEvento } from "./novo-evento";
import { FiltrosEvento, SEM_FILTRO, Timeline } from "./timeline";

const MAX_DIAS_GERAR = 31;
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Período a gerar: o da página (no máximo os últimos 31 dias, que é o limite do servidor), até hoje. */
function periodoParaGerar(filtros: SupervisaoFiltros) {
  const hoje = new Date();
  const limite = new Date();
  limite.setDate(hoje.getDate() - (MAX_DIAS_GERAR - 1));
  const ini = filtros.data_inicio && filtros.data_inicio > iso(limite) ? filtros.data_inicio : iso(limite);
  const fim = filtros.data_fim && filtros.data_fim < iso(hoje) ? filtros.data_fim : iso(hoje);
  return { ini, fim };
}

/** Seção "Apontamentos" da Supervisão: a lista filtrável da equipe (período, equipe e operador vêm da página). */
export function ApontamentosEquipe({ filtros }: { filtros: SupervisaoFiltros }) {
  const { podeApontar, admin } = useAuth();
  const qc = useQueryClient();
  const { ini, fim } = periodoParaGerar(filtros);
  const gerar = useMutation({
    mutationFn: () => api.gerarEventos(ini, fim),
    onSuccess: (r) => {
      toast.success(`Apontamentos gerados: ${r.criados} novo(s), ${r.atualizados + r.reabertos} atualizado(s), ${r.anulados} anulado(s)`);
      qc.invalidateQueries({ queryKey: ["eventos"] });
      qc.invalidateQueries({ queryKey: ["notificacoes"] });
    },
    onError: (err) => toast.error((err as Error).message),
  });
  const [filtro, setFiltro] = useState(SEM_FILTRO);
  const [page, setPage] = useState(1);
  const [novo, setNovo] = useState(false);
  const f = { ...filtros, ...filtro };
  const { data, isLoading } = useQuery({
    queryKey: ["eventos", "lista", f, page],
    queryFn: () => api.eventos({ ...f, page, page_size: 20 }),
    placeholderData: keepPreviousData,
  });
  const paginas = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <Card
      title="Apontamentos"
      subtitle="Elogios, orientações, advertências e ocorrências da equipe · usa o período, a equipe e o operador acima"
      action={
        <div className="flex flex-wrap justify-end gap-2">
          {admin && (
            <Button
              variant="outline"
              size="sm"
              loading={gerar.isPending}
              onClick={() => gerar.mutate()}
              title={`Refaz os apontamentos automáticos de ${ini.split("-").reverse().join("/")} a ${fim.split("-").reverse().join("/")} (máximo de ${MAX_DIAS_GERAR} dias)`}
            >
              <Bot className="h-3.5 w-3.5" /> Gerar apontamentos do período
            </Button>
          )}
          {podeApontar && (
            <Button variant="primary" size="sm" onClick={() => setNovo(true)}>
              <Plus className="h-3.5 w-3.5" /> Novo apontamento
            </Button>
          )}
        </div>
      }
    >
      <div className="mb-4">
        <FiltrosEvento valor={filtro} onChange={(v) => (setFiltro(v), setPage(1))} />
      </div>
      {isLoading || !data ? (
        <Skeleton className="h-40" />
      ) : (
        <Timeline itens={data.itens} mostrarOperador vazio="Nenhum apontamento neste filtro" />
      )}
      {data && paginas > 1 && (
        <div className="mt-3 flex items-center justify-end gap-2 text-xs text-ink-muted">
          <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
            Anterior
          </Button>
          <span className="num">
            {page} / {paginas}
          </span>
          <Button size="sm" variant="ghost" disabled={page >= paginas} onClick={() => setPage((p) => p + 1)}>
            Próxima
          </Button>
        </div>
      )}
      <NovoEvento aberto={novo} onClose={() => setNovo(false)} operador={filtros.operador} />
    </Card>
  );
}
