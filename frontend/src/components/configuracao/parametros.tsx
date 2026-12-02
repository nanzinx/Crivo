"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Card, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Parâmetros da operação (hoje: a meta diária de avaliações por monitora). */
export function ParametrosConfig() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["parametros"], queryFn: api.parametros });
  const [edit, setEdit] = useState<string | null>(null);
  const salvar = useMutation({
    mutationFn: (v: string) => api.salvarParametros({ meta_diaria: v }),
    onSuccess: (r) => {
      qc.setQueryData(["parametros"], r);
      setEdit(null);
      toast.success("Parâmetro salvo");
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const p = data?.meta_diaria;
  const txt = edit ?? p?.valor ?? "";
  const ok = /^\d+$/.test(txt.trim());
  const mudou = ok && txt.trim() !== p?.valor;
  return (
    <Card title="Parâmetros da operação" subtitle="Valores gerais usados nas telas da monitoria">
      {!p ? (
        <Skeleton className="h-16" />
      ) : (
        <div className="flex flex-wrap items-end gap-3">
          <label className="block">
            <span className="mb-1 block text-sm font-medium">{p.descricao}</span>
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
              <span className="text-xs text-ink-muted">avaliações por dia</span>
            </span>
          </label>
          {mudou && (
            <Button variant="primary" size="sm" loading={salvar.isPending} onClick={() => salvar.mutate(txt.trim())}>
              <Check className="h-3.5 w-3.5" /> Salvar
            </Button>
          )}
          {!ok && <span className="text-xs text-critical">Informe um número inteiro.</span>}
        </div>
      )}
    </Card>
  );
}
