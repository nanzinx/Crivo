"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronDown, RotateCcw, Trash2, Users } from "lucide-react";
import Link from "next/link";
import { Fragment, useMemo, useState } from "react";
import { toast } from "sonner";
import { Button, Card, Pill, Skeleton } from "@/components/ui/primitives";
import { api, type MetaCfg } from "@/lib/api";
import { cn } from "@/lib/utils";

const campo = "h-8 rounded-lg border border-line bg-surface px-2 text-sm outline-none focus:border-brand num";

const num = (n: number) => String(Math.round(n * 100) / 100).replace(".", ",");

function lerNumero(txt: string): number | null {
  const v = Number(txt.trim().replace(",", "."));
  return txt.trim() !== "" && Number.isFinite(v) ? v : null;
}

/** Até onde o valor ainda é só "atenção" (e não "ruim"), a partir do limite. */
function limiteAtencao(m: MetaCfg, meta: number) {
  const folga = (Math.abs(meta) * m.faixa_atencao_pct) / 100;
  return m.sentido === "max" ? meta + folga : meta - folga;
}

/** Campo numérico com botão Salvar (aparece só quando mudou) e, opcionalmente, restaurar. */
function ValorEditavel({
  m,
  atual,
  placeholder,
  rotulo,
  onSalvar,
  onRestaurar,
  carregando,
}: {
  m: MetaCfg;
  atual: number | null;
  placeholder?: string;
  rotulo: string;
  onSalvar: (v: number) => void;
  onRestaurar?: () => void;
  carregando?: boolean;
}) {
  const inicial = atual == null ? "" : num(atual);
  const [txt, setTxt] = useState(inicial);
  const v = lerNumero(txt);
  const invalido = txt.trim() !== "" && (v == null || v < m.minimo || v > m.maximo);
  const mudou = txt.trim() !== inicial && v != null && !invalido;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <input
        inputMode="decimal"
        value={txt}
        onChange={(e) => setTxt(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && mudou && onSalvar(v!)}
        placeholder={placeholder}
        aria-label={rotulo}
        aria-invalid={invalido}
        className={cn(campo, "w-24", invalido && "border-critical focus:border-critical")}
      />
      <span className="w-14 text-xs text-ink-muted">{m.unidade}</span>
      {mudou && (
        <Button variant="primary" size="sm" loading={carregando} onClick={() => onSalvar(v!)}>
          <Check className="h-3.5 w-3.5" /> Salvar
        </Button>
      )}
      {!mudou && onRestaurar && atual != null && (
        <Button variant="ghost" size="sm" onClick={onRestaurar} loading={carregando} title="Voltar ao padrão">
          <RotateCcw className="h-3.5 w-3.5" /> Restaurar padrão
        </Button>
      )}
      {invalido && (
        <span className="text-[11px] text-critical">
          Entre {num(m.minimo)} e {num(m.maximo)}
        </span>
      )}
    </div>
  );
}

function Equipes({ m, grupos, salvar, restaurar, ocupado }: {
  m: MetaCfg;
  grupos: string[];
  salvar: (grupo: string, v: number) => void;
  restaurar: (grupo: string) => void;
  ocupado: boolean;
}) {
  const [novo, setNovo] = useState("");
  const [txt, setTxt] = useState("");
  const v = lerNumero(txt);
  const livres = grupos.filter((g) => !(g in m.equipes));
  const pode = novo && v != null && v >= m.minimo && v <= m.maximo;
  return (
    <div className="space-y-3 rounded-xl bg-raised/60 p-3">
      <p className="text-xs text-ink-muted">
        A equipe usa o valor dela; sem valor próprio, vale o global
        {m.global == null ? " (ou o padrão)" : ""}.
      </p>
      {Object.entries(m.equipes).length > 0 && (
        <ul className="space-y-2">
          {Object.entries(m.equipes).map(([g, valor]) => (
            <li key={g} className="flex flex-wrap items-center gap-2">
              <span className="min-w-40 text-sm font-medium">{g}</span>
              <ValorEditavel key={`${g}-${valor}`} m={m} atual={valor} rotulo={`${m.rotulo} de ${g}`} onSalvar={(x) => salvar(g, x)} carregando={ocupado} />
              <Button variant="ghost" size="sm" onClick={() => restaurar(g)} title="Remover a meta desta equipe">
                <Trash2 className="h-3.5 w-3.5" /> Remover
              </Button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <select
          value={novo}
          onChange={(e) => setNovo(e.target.value)}
          aria-label="Equipe"
          className="h-8 rounded-lg border border-line bg-surface px-2 text-sm outline-none focus:border-brand"
        >
          <option value="">Adicionar equipe…</option>
          {livres.map((g) => (
            <option key={g} value={g}>
              {g}
            </option>
          ))}
        </select>
        <input
          inputMode="decimal"
          value={txt}
          onChange={(e) => setTxt(e.target.value)}
          placeholder="valor"
          aria-label={`Valor para a equipe escolhida (${m.unidade})`}
          className={cn(campo, "w-24")}
        />
        <span className="text-xs text-ink-muted">{m.unidade}</span>
        <Button
          variant="soft"
          size="sm"
          disabled={!pode}
          loading={ocupado}
          onClick={() => {
            salvar(novo, v!);
            setNovo("");
            setTxt("");
          }}
        >
          Definir para a equipe
        </Button>
      </div>
    </div>
  );
}

function ToleranciaPonto() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["ponto-config"], queryFn: api.pontoConfig });
  const [edit, setEdit] = useState<Record<string, string>>({});
  const salvar = useMutation({
    mutationFn: (g: NonNullable<typeof data>["grupos"][number] & { tolerancia_min: number }) =>
      api.salvarPontoConfig({
        grupos: [{ grupo: g.grupo, incluir: g.incluir, entrada_prevista: g.entrada_prevista, tolerancia_min: g.tolerancia_min }],
      }),
    onSuccess: () => {
      toast.success("Tolerância salva: os relatórios de ponto já usam o novo valor");
      qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith("ponto") });
      setEdit({});
    },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Card
      title="Tolerância de atraso (ponto)"
      subtitle="Cada equipe tem a sua. O atraso só conta acima da tolerância."
      action={
        <Link href="/ponto" className="text-xs font-medium text-brand-ink hover:underline">
          Horários e pausas no Controle de ponto
        </Link>
      }
    >
      {!data ? (
        <Skeleton className="h-24" />
      ) : data.grupos.length === 0 ? (
        <p className="text-sm text-ink-muted">As equipes aparecem aqui quando o ponto for importado.</p>
      ) : (
        <ul className="divide-y divide-line">
          {data.grupos.map((g) => {
            const txt = edit[g.grupo] ?? String(g.tolerancia_min);
            const v = lerNumero(txt);
            const ok = v != null && Number.isInteger(v) && v >= 0 && v <= 240;
            const mudou = ok && v !== g.tolerancia_min;
            return (
              <li key={g.grupo} className="flex flex-wrap items-center gap-2 py-2">
                <span className="min-w-48 flex-1 text-sm font-medium">{g.grupo}</span>
                <input
                  inputMode="numeric"
                  value={txt}
                  onChange={(e) => setEdit({ ...edit, [g.grupo]: e.target.value })}
                  aria-label={`Tolerância de ${g.grupo}`}
                  aria-invalid={!ok}
                  className={cn(campo, "w-20", !ok && "border-critical")}
                />
                <span className="w-10 text-xs text-ink-muted">min</span>
                {mudou && (
                  <Button variant="primary" size="sm" loading={salvar.isPending} onClick={() => salvar.mutate({ ...g, tolerancia_min: v! })}>
                    <Check className="h-3.5 w-3.5" /> Salvar
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

export function MetasConfig() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["config-metas"], queryFn: api.metas });
  const { data: opcoes } = useQuery({ queryKey: ["opcoes-filtros"], queryFn: api.options, staleTime: 300_000 });
  const { data: ponto } = useQuery({ queryKey: ["ponto-config"], queryFn: api.pontoConfig });
  const [abertas, setAbertas] = useState<Record<string, boolean>>({});

  const grupos = useMemo(() => {
    const s = new Set<string>([...(opcoes?.grupos ?? []).map((g) => g.nome), ...(ponto?.grupos ?? []).map((g) => g.grupo)]);
    return [...s].filter(Boolean).sort((a, b) => a.localeCompare(b, "pt-BR"));
  }, [opcoes, ponto]);

  const onOk = (msg: string) => (r: { metas: MetaCfg[] }) => {
    qc.setQueryData(["config-metas"], r);
    qc.invalidateQueries({ queryKey: ["alertas"] });
    toast.success(msg);
  };
  const salvar = useMutation({
    mutationFn: (p: { chave: string; grupo?: string; valor: number }) => api.salvarMeta(p),
    onSuccess: onOk("Meta salva"),
    onError: (e) => toast.error((e as Error).message),
  });
  const restaurar = useMutation({
    mutationFn: (p: { chave: string; grupo?: string }) => api.restaurarMeta(p.chave, p.grupo),
    onSuccess: onOk("Meta restaurada"),
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-ink-2">
        Metas e limites usados em alertas e telas. O valor da <b className="font-medium">equipe</b> vale no lugar do{" "}
        <b className="font-medium">global</b>, e o global no lugar do <b className="font-medium">padrão</b>. Apagar o valor volta ao padrão.
      </p>
      <Card className="!p-0">
        {isLoading || !data ? (
          <Skeleton className="m-4 h-96" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <thead>
                <tr className="border-b border-line text-left text-[11px] uppercase tracking-wide text-ink-muted">
                  <th className="px-4 py-2.5 font-medium">Meta</th>
                  <th className="py-2.5 font-medium">Padrão</th>
                  <th className="py-2.5 font-medium">Valor global</th>
                  <th className="px-4 py-2.5 font-medium">Equipes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {data.metas.map((m) => {
                  const nEq = Object.keys(m.equipes).length;
                  const aberta = abertas[m.chave];
                  const vigente = m.global ?? m.padrao;
                  return (
                    <Fragment key={m.chave}>
                      <tr className="align-top">
                        <td className="px-4 py-3">
                          <div className="font-medium">{m.rotulo}</div>
                          <div className="mt-0.5 text-[11px] text-ink-muted">
                            {m.so_parametro
                              ? "Parâmetro de cálculo"
                              : `${m.sentido === "max" ? "Não passar de" : "Não ficar abaixo de"} ${num(vigente)} ${m.unidade}` +
                                (m.faixa_atencao_pct ? ` · atenção até ${num(limiteAtencao(m, vigente))} ${m.unidade}` : "")}
                          </div>
                        </td>
                        <td className="num py-3 text-ink-2">
                          {num(m.padrao)} <span className="text-xs text-ink-muted">{m.unidade}</span>
                        </td>
                        <td className="py-3">
                          <ValorEditavel
                            key={`${m.chave}-${m.global ?? "padrao"}`}
                            m={m}
                            atual={m.global}
                            placeholder={num(m.padrao)}
                            rotulo={`${m.rotulo} (global)`}
                            onSalvar={(valor) => salvar.mutate({ chave: m.chave, valor })}
                            onRestaurar={() => restaurar.mutate({ chave: m.chave })}
                            carregando={salvar.isPending || restaurar.isPending}
                          />
                        </td>
                        <td className="px-4 py-3">
                          <button
                            onClick={() => setAbertas({ ...abertas, [m.chave]: !aberta })}
                            aria-expanded={!!aberta}
                            className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2 text-xs font-medium text-ink-2 hover:bg-raised"
                          >
                            <Users className="h-3.5 w-3.5" />
                            {nEq ? <Pill tone="brand">{nEq} equipe(s)</Pill> : "Por equipe"}
                            <ChevronDown className={cn("h-3.5 w-3.5 transition", aberta && "rotate-180")} />
                          </button>
                        </td>
                      </tr>
                      {aberta && (
                        <tr>
                          <td colSpan={4} className="px-4 pb-4">
                            <Equipes
                              m={m}
                              grupos={grupos}
                              ocupado={salvar.isPending || restaurar.isPending}
                              salvar={(grupo, valor) => salvar.mutate({ chave: m.chave, grupo, valor })}
                              restaurar={(grupo) => restaurar.mutate({ chave: m.chave, grupo })}
                            />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <ToleranciaPonto />
    </div>
  );
}
