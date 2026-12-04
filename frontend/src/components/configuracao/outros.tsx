"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Layers, Sparkles } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Card, Empty, Pill, Skeleton } from "@/components/ui/primitives";
import { api, type GrupoOutros } from "@/lib/api";
import { cn, fmtDateTime, fmtInt, registrarCategorias } from "@/lib/utils";

/** Descrições de "Outros" agrupadas: o admin cria um resultado novo com um grupo, ou junta num que já existe. */
export function OutrosConfig() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["outros"], queryFn: api.outros });
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [modo, setModo] = useState<"novo" | "existente">("novo");
  const [nome, setNome] = useState("");
  const [conversa, setConversa] = useState(true);
  const [destino, setDestino] = useState("");
  const [subNova, setSubNova] = useState("");

  const grupos = data?.grupos ?? [];
  const escolhidos = grupos.filter((g) => sel.has(g.chave));
  const ids = escolhidos.flatMap((g) => g.ids);
  const aplicar = useMutation({
    mutationFn: () => api.aplicarOutros(
        modo === "novo" ? { ids, novo: { label: nome.trim(), conversa } } : { ids, destino, subcategoria: subNova.trim() || undefined },
      ),
    onSuccess: async (r) => {
      qc.setQueryData(["outros"], r);
      registrarCategorias(await api.taxonomy());
      qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "outros" });
      toast.success(`${fmtInt(r.movidas)} ligações passaram para “${r.destinos.find((d) => d.codigo === r.destino)?.label ?? r.destino}”`);
      setSel(new Set());
      setNome("");
      setSubNova("");
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const alternar = (g: GrupoOutros) =>
    setSel((s) => {
      const n = new Set(s);
      if (n.has(g.chave)) n.delete(g.chave);
      else n.add(g.chave);
      return n;
    });
  const pode = ids.length > 0 && (modo === "novo" ? nome.trim().length > 0 : !!destino);

  return (
    <div className="space-y-4">
      <Card
        title="Resultados a partir de “Outros”"
        subtitle="Quando nenhum resultado serve, a monitora marca “Outros” e descreve. Aqui as descrições parecidas ficam juntas: escolha os grupos e crie um resultado novo (ou junte num que já existe)."
      >
        {!data ? (
          <Skeleton className="h-40" />
        ) : !grupos.length ? (
          <Empty icon={<Layers className="h-5 w-5" />} title="Nenhuma ligação em “Outros” agora" />
        ) : (
          <ul className="divide-y divide-line">
            {grupos.map((g) => (
              <li key={g.chave}>
                <label className={cn("flex cursor-pointer items-start gap-3 py-3", sel.has(g.chave) && "bg-brand/5")}>
                  <input type="checkbox" checked={sel.has(g.chave)} onChange={() => alternar(g)} className="mt-1 accent-brand" />
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-center gap-2">
                      <b className="text-sm font-semibold">{g.rotulo}</b>
                      <Pill tone="brand">{fmtInt(g.total)} ligações</Pill>
                    </span>
                    {g.textos.length > 1 && (
                      <span className="mt-1 block text-[11px] text-ink-muted">
                        Também escrito como: {g.textos.slice(1, 6).map((t) => `“${t.texto}” (${t.n})`).join(" · ")}
                      </span>
                    )}
                    <span className="mt-1 block text-[11px] text-ink-muted">
                      Ex.: {g.exemplos.slice(0, 3).map((e) => `${e.operador ?? "—"} · ${fmtDateTime(e.data)}`).join("  |  ")}
                    </span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {grupos.length > 0 && (
        <Card title={`Aplicar a ${fmtInt(ids.length)} ligações selecionadas`} subtitle="A descrição original fica guardada em cada ligação; a divergência é recalculada">
          <div className="flex flex-wrap gap-2 text-sm">
            {(["novo", "existente"] as const).map((m) => (
              <button
                key={m}
                onClick={() => setModo(m)}
                className={cn("h-8 rounded-lg border px-3", modo === m ? "border-ink/40 bg-surface font-medium" : "border-line text-ink-muted")}
              >
                {m === "novo" ? "Criar resultado novo" : "Juntar num resultado que existe"}
              </button>
            ))}
          </div>
          <div className="mt-3 flex flex-wrap items-end gap-3">
            {modo === "novo" ? (
              <>
                <label className="min-w-[240px] flex-1">
                  <span className="mb-1 block text-[11px] font-medium text-ink-muted">Nome do resultado</span>
                  <input
                    value={nome}
                    onChange={(e) => setNome(e.target.value)}
                    placeholder={escolhidos[0]?.rotulo ?? "ex.: Pediu boleto"}
                    maxLength={80}
                    className="h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand"
                  />
                </label>
                <label className="flex items-center gap-2 pb-2 text-xs text-ink-2">
                  <input type="checkbox" checked={conversa} onChange={(e) => setConversa(e.target.checked)} className="accent-brand" />
                  Houve conversa com uma pessoa
                </label>
              </>
            ) : (
              <>
                <label className="min-w-[220px] flex-1">
                  <span className="mb-1 block text-[11px] font-medium text-ink-muted">Resultado</span>
                  <select value={destino} onChange={(e) => setDestino(e.target.value)} className="h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm">
                    <option value="">Escolha…</option>
                    {data?.destinos.map((d) => (
                      <option key={d.codigo} value={d.codigo}>
                        {d.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="min-w-[220px] flex-1">
                  <span className="mb-1 block text-[11px] font-medium text-ink-muted">Subcategoria nova (opcional)</span>
                  <input
                    value={subNova}
                    onChange={(e) => setSubNova(e.target.value)}
                    maxLength={80}
                    placeholder={escolhidos[0]?.rotulo ?? "ex.: Portou para outro banco"}
                    className="h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand"
                  />
                </label>
              </>
            )}
            <Button variant="primary" size="sm" disabled={!pode} loading={aplicar.isPending} onClick={() => aplicar.mutate()}>
              <Sparkles className="h-3.5 w-3.5" /> Aplicar
            </Button>
          </div>
        </Card>
      )}

      {data && <ResultadosESubs destinos={data.destinos} criados={data.criados.map((c) => c.codigo)} />}
    </div>
  );
}

/** Todos os resultados com as subcategorias; o admin cria subcategorias novas (aparecem na avaliação e nos filtros). */
function ResultadosESubs({ destinos, criados }: { destinos: { codigo: string; label: string; subs: { codigo: string; label: string }[] }[]; criados: string[] }) {
  const qc = useQueryClient();
  const [aberta, setAberta] = useState<string | null>(null);
  const [nome, setNome] = useState("");
  const criar = useMutation({
    mutationFn: () => api.novaSubcategoria(aberta!, nome.trim()),
    onSuccess: async (r) => {
      qc.setQueryData(["outros"], r);
      registrarCategorias(await api.taxonomy());
      qc.invalidateQueries({ queryKey: ["taxonomy"] });
      toast.success(`Subcategoria “${nome.trim()}” criada`);
      setNome("");
      setAberta(null);
    },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Card title="Resultados e subcategorias" subtitle="O que a monitora pode escolher na avaliação. Crie subcategorias novas dentro de qualquer resultado.">
      <ul className="divide-y divide-line">
        {destinos.map((d) => (
          <li key={d.codigo} className="py-3">
            <div className="flex flex-wrap items-center gap-2">
              <b className="text-sm font-semibold">{d.label}</b>
              {criados.includes(d.codigo) && <Pill tone="brand">criado por vocês</Pill>}
              <button onClick={() => (setAberta(aberta === d.codigo ? null : d.codigo), setNome(""))} className="ml-auto text-xs font-medium text-brand-ink hover:underline">
                + subcategoria
              </button>
            </div>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {d.subs.length ? (
                d.subs.map((s) => (
                  <span key={s.codigo} className="rounded-md bg-raised px-2 py-0.5 text-[11px] text-ink-2">
                    {s.label}
                  </span>
                ))
              ) : (
                <span className="text-[11px] text-ink-muted">Sem subcategorias</span>
              )}
            </div>
            {aberta === d.codigo && (
              <div className="mt-2 flex gap-2">
                <input
                  autoFocus
                  value={nome}
                  onChange={(e) => setNome(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && nome.trim() && criar.mutate()}
                  maxLength={80}
                  placeholder={`Nova subcategoria em ${d.label}`}
                  className="h-9 flex-1 rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand"
                />
                <Button size="sm" variant="primary" disabled={!nome.trim()} loading={criar.isPending} onClick={() => criar.mutate()}>
                  Criar
                </Button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
