"use client";

import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { useAuth } from "@/components/auth-context";
import { Button, Card, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { NovoEvento } from "./novo-evento";
import { FiltrosEvento, filtrarEventos, SEM_FILTRO, Timeline } from "./timeline";

/** Seção "Histórico de apontamentos" da página do operador. */
export function HistoricoOperador({ nome }: { nome: string }) {
  const { podeApontar } = useAuth();
  const [novo, setNovo] = useState(false);
  const [filtro, setFiltro] = useState(SEM_FILTRO);
  const { data, isLoading, error } = useQuery({ queryKey: ["eventos", "operador", nome], queryFn: () => api.eventosOperador(nome) });
  const itens = useMemo(() => filtrarEventos(data?.itens ?? [], filtro), [data, filtro]);

  return (
    <Card
      title="Histórico de apontamentos"
      subtitle="Elogios, orientações, advertências e ocorrências · do mais recente para o mais antigo"
      action={
        podeApontar && (
          <Button variant="primary" size="sm" onClick={() => setNovo(true)}>
            <Plus className="h-3.5 w-3.5" /> Novo apontamento
          </Button>
        )
      }
    >
      {(data?.itens.length ?? 0) > 0 && (
        <div className="mb-4">
          <FiltrosEvento valor={filtro} onChange={setFiltro} />
        </div>
      )}
      {isLoading ? (
        <Skeleton className="h-32" />
      ) : error ? (
        <p className="text-sm text-critical">{(error as Error).message}</p>
      ) : (
        <Timeline itens={itens} vazio={data?.itens.length ? "Nenhum apontamento neste filtro" : "Nenhum apontamento registrado"} />
      )}
      <NovoEvento aberto={novo} onClose={() => setNovo(false)} operador={nome} />
    </Card>
  );
}
