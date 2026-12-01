"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useAuth } from "@/components/auth-context";
import { Button, Card, Skeleton } from "@/components/ui/primitives";
import { api, type SupervisaoFiltros } from "@/lib/api";
import { NovoEvento } from "./novo-evento";
import { FiltrosEvento, SEM_FILTRO, Timeline } from "./timeline";

/** Seção "Apontamentos" da Supervisão: a lista filtrável da equipe (período, equipe e operador vêm da página). */
export function ApontamentosEquipe({ filtros }: { filtros: SupervisaoFiltros }) {
  const { podeApontar } = useAuth();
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
        podeApontar && (
          <Button variant="primary" size="sm" onClick={() => setNovo(true)}>
            <Plus className="h-3.5 w-3.5" /> Novo apontamento
          </Button>
        )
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
