"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Card, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const UNIDADE: Record<string, string> = {
  meta_diaria: "avaliações por dia",
  cota_semanal: "por operador na semana",
  fila_sorteio_pct: "% da fila",
};

/** Parâmetros da operação: meta diária da monitora, cota semanal por operador e sorteio da fila. */
export function ParametrosConfig() {
  const { data } = useQuery({ queryKey: ["parametros"], queryFn: api.parametros });
  return (
    <Card title="Parâmetros da operação" subtitle="Valores gerais da monitoria. A fila (ordem Prioridade) usa a cota e o sorteio.">
      {!data ? (
        <Skeleton className="h-16" />
      ) : (
        <div className="space-y-4">
          {Object.entries(data).map(([k, p]) => (
            <Parametro key={k} chave={k} descricao={p.descricao} valor={p.valor} />
          ))}
        </div>
      )}
    </Card>
  );
}

function Parametro({ chave, descricao, valor }: { chave: string; descricao: string; valor: string }) {
  const qc = useQueryClient();
  const [edit, setEdit] = useState<string | null>(null);
  const salvar = useMutation({
    mutationFn: (v: string) => api.salvarParametros({ [chave]: v }),
    onSuccess: (r) => {
      qc.setQueryData(["parametros"], r);
      qc.invalidateQueries({ queryKey: ["fila"] });
      setEdit(null);
      toast.success("Parâmetro salvo");
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const txt = edit ?? valor;
  const ok = /^\d+$/.test(txt.trim());
  const mudou = ok && txt.trim() !== valor;
  return (
    <div className="flex flex-wrap items-end gap-3">
      <label className="block">
        <span className="mb-1 block text-sm font-medium">{descricao}</span>
        <span className="flex items-center gap-2">
          <input
            inputMode="numeric"
            value={txt}
            onChange={(e) => setEdit(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && mudou && salvar.mutate(txt.trim())}
            aria-invalid={!ok}
            className={cn(
              "num h-8 w-24 rounded-lg border border-line bg-surface px-2 text-sm outline-none focus:border-brand",
              !ok && "border-critical focus:border-critical",
            )}
          />
          <span className="text-xs text-ink-muted">{UNIDADE[chave] ?? ""}</span>
        </span>
      </label>
      {mudou && (
        <Button variant="primary" size="sm" loading={salvar.isPending} onClick={() => salvar.mutate(txt.trim())}>
          <Check className="h-3.5 w-3.5" /> Salvar
        </Button>
      )}
      {!ok && <span className="text-xs text-critical">Informe um número inteiro.</span>}
    </div>
  );
}
