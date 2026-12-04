"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { EyeOff, Plus, X } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { Button, Card, Empty, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/utils";

/** Logins desconsiderados: supervisores, testes e logins administrativos somem do ponto, alertas, apontamentos e desempenho. */
export function IgnoradosConfig() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["ignorados"], queryFn: api.ignorados });
  const { data: ponto } = useQuery({ queryKey: ["ponto-operadores"], queryFn: api.operadoresDoPonto });
  const { data: op } = useQuery({ queryKey: ["filters-options"], queryFn: api.options });
  const [nome, setNome] = useState("");
  const [motivo, setMotivo] = useState("");
  const nomes = useMemo(
    () => Array.from(new Set([...(ponto?.itens ?? []), ...(op?.operadores ?? []).map((o) => o.nome)])).sort((a, b) => a.localeCompare(b)),
    [ponto, op],
  );
  const depois = (r: { itens: unknown }) => {
    qc.setQueryData(["ignorados"], r);
    qc.invalidateQueries({ predicate: (q) => ["ponto", "desempenho", "alertas"].some((k) => String(q.queryKey[0]).startsWith(k)) });
  };
  const add = useMutation({
    mutationFn: () => api.ignorar(nome.trim(), motivo.trim() || undefined),
    onSuccess: (r) => {
      depois(r);
      toast.success(`${nome.trim()} desconsiderado`);
      setNome("");
      setMotivo("");
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const rem = useMutation({
    mutationFn: (id: number) => api.voltarConsiderar(id),
    onSuccess: (r) => (depois(r), toast.success("Login volta a ser considerado")),
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Card
      title="Logins desconsiderados"
      subtitle="Supervisores, testes e logins administrativos: somem do ponto, dos alertas, dos apontamentos automáticos e do Desempenho"
    >
      <div className="flex flex-wrap items-end gap-2">
        <label className="min-w-[260px] flex-1">
          <span className="mb-1 block text-[11px] font-medium text-ink-muted">Login (nome no Argus)</span>
          <input
            list="logins-ignorar"
            value={nome}
            onChange={(e) => setNome(e.target.value)}
            placeholder="Comece a digitar o nome…"
            className="h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand"
          />
          <datalist id="logins-ignorar">
            {nomes.map((n) => (
              <option key={n} value={n} />
            ))}
          </datalist>
        </label>
        <label className="min-w-[200px] flex-1">
          <span className="mb-1 block text-[11px] font-medium text-ink-muted">Motivo (opcional)</span>
          <input
            value={motivo}
            onChange={(e) => setMotivo(e.target.value)}
            placeholder="ex.: supervisora"
            className="h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand"
          />
        </label>
        <Button variant="primary" size="sm" disabled={!nome.trim()} loading={add.isPending} onClick={() => add.mutate()}>
          <Plus className="h-3.5 w-3.5" /> Desconsiderar
        </Button>
      </div>
      <div className="mt-4">
        {!data ? (
          <Skeleton className="h-16" />
        ) : !data.itens.length ? (
          <Empty icon={<EyeOff className="h-5 w-5" />} title="Nenhum login desconsiderado" />
        ) : (
          <ul className="divide-y divide-line">
            {data.itens.map((i) => (
              <li key={i.id} className="flex items-center gap-3 py-2.5 text-sm">
                <EyeOff className="h-4 w-4 shrink-0 text-ink-muted" />
                <span className="min-w-0 flex-1">
                  <span className="font-medium">{i.nome}</span>
                  <span className="block text-[11px] text-ink-muted">
                    {i.motivo ? `${i.motivo} · ` : ""}
                    {i.criado_por ? `por ${i.criado_por} · ` : ""}
                    {fmtDateTime(i.criado_em)}
                  </span>
                </span>
                <Button size="sm" variant="ghost" onClick={() => rem.mutate(i.id)} title="Voltar a considerar">
                  <X className="h-3.5 w-3.5" /> Voltar a considerar
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
