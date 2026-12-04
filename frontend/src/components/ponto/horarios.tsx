"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Clock, Plus, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Card, Empty, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";

const campo = "h-9 rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand";

/** Horário próprio de cada operador (segunda a sexta). Quem não tem segue o horário previsto da equipe. */
export function HorariosOperadores() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["ponto-horarios"], queryFn: api.horarios });
  const { data: nomes } = useQuery({ queryKey: ["ponto-operadores"], queryFn: api.operadoresDoPonto });
  const [nome, setNome] = useState("");
  const [entrada, setEntrada] = useState("08:00");
  const [saida, setSaida] = useState("");
  const depois = (r: { itens: unknown }) => {
    qc.setQueryData(["ponto-horarios"], r);
    qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith("ponto-rel") || q.queryKey[0] === "ponto" });
  };
  const salvar = useMutation({
    mutationFn: (h: { nome: string; entrada: string; saida?: string | null }) => api.salvarHorario(h),
    onSuccess: (r, h) => {
      depois(r);
      toast.success(`Horário de ${h.nome} salvo: os atrasos já usam ele`);
      setNome("");
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const remover = useMutation({
    mutationFn: (id: number) => api.removerHorario(id),
    onSuccess: (r) => (depois(r), toast.success("Volta a seguir o horário da equipe")),
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Card title="Horário de cada operador" subtitle="Segunda a sexta. Quem não estiver aqui segue o horário previsto da equipe. Sábado e domingo não contam atraso.">
      <div className="flex flex-wrap items-end gap-2">
        <label className="min-w-[240px] flex-1">
          <span className="mb-1 block text-[11px] font-medium text-ink-muted">Operador</span>
          <input list="ponto-nomes" value={nome} onChange={(e) => setNome(e.target.value)} placeholder="Nome como aparece no ponto" className={`${campo} w-full`} />
          <datalist id="ponto-nomes">
            {(nomes?.itens ?? []).map((n) => (
              <option key={n} value={n} />
            ))}
          </datalist>
        </label>
        <label>
          <span className="mb-1 block text-[11px] font-medium text-ink-muted">Entrada</span>
          <input type="time" value={entrada} onChange={(e) => setEntrada(e.target.value)} className={campo} />
        </label>
        <label>
          <span className="mb-1 block text-[11px] font-medium text-ink-muted">Saída</span>
          <input type="time" value={saida} onChange={(e) => setSaida(e.target.value)} className={campo} />
        </label>
        <Button variant="primary" size="sm" disabled={!nome.trim() || !entrada} loading={salvar.isPending} onClick={() => salvar.mutate({ nome: nome.trim(), entrada, saida: saida || null })}>
          <Plus className="h-3.5 w-3.5" /> Salvar horário
        </Button>
      </div>
      <div className="mt-4">
        {!data ? (
          <Skeleton className="h-16" />
        ) : !data.itens.length ? (
          <Empty icon={<Clock className="h-5 w-5" />} title="Todos seguem o horário da equipe" />
        ) : (
          <ul className="divide-y divide-line">
            {data.itens.map((h) => (
              <li key={h.id} className="flex items-center gap-3 py-2.5 text-sm">
                <span className="min-w-0 flex-1 font-medium">{h.nome}</span>
                <span className="num text-ink-2">
                  {h.entrada}
                  {h.saida ? ` – ${h.saida}` : ""}
                </span>
                <Button size="sm" variant="ghost" onClick={() => (setNome(h.nome), setEntrada(h.entrada), setSaida(h.saida ?? ""))}>
                  Editar
                </Button>
                <Button size="sm" variant="ghost" onClick={() => remover.mutate(h.id)} title="Voltar ao horário da equipe">
                  <X className="h-3.5 w-3.5" />
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
