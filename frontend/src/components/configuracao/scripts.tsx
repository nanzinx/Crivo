"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, ScrollText, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Card, Empty, Pill, Skeleton } from "@/components/ui/primitives";
import { api, type CampoRegraScript, type FilterOptions, type ScriptModelo, type ScriptRegra } from "@/lib/api";
import { cn } from "@/lib/utils";

const CAMPOS: Record<CampoRegraScript, string> = { campanha: "Campanha", grupo: "Grupo", tipo_discagem: "Tipo de discagem" };
const campo = "h-8 rounded-lg border border-line bg-surface px-2 text-sm outline-none focus:border-brand";

function opcoesDe(c: CampoRegraScript, o?: FilterOptions): string[] {
  if (!o) return [];
  if (c === "campanha") return o.campanhas.map((x) => String(x.nome));
  if (c === "grupo") return (o.grupos ?? []).map((x) => x.nome);
  return o.tipos_discagem;
}

/** Qual script vale para cada campanha, grupo ou tipo de discagem (campanha > grupo > tipo de discagem > padrão). */
export function ScriptsConfig() {
  const { data: modelos } = useQuery({ queryKey: ["script-modelos"], queryFn: api.scriptModelos });
  const { data: opcoes } = useQuery({ queryKey: ["opcoes-filtros"], queryFn: api.options, staleTime: 300_000 });
  return (
    <div className="flex flex-col gap-4">
      <Card
        title="Scripts por campanha"
        subtitle="A avaliação usa o script da regra que casar com a ligação: campanha vence grupo, que vence tipo de discagem. Sem regra, vale o script padrão."
        action={
          <Link href="/script" className="text-xs font-medium text-brand hover:underline">
            Editar os scripts
          </Link>
        }
      >
        {!modelos ? (
          <Skeleton className="h-24" />
        ) : modelos.length < 2 ? (
          <Empty icon={<ScrollText className="h-5 w-5" />} title="Só há o script padrão">
            Crie outro script (ex.: URA) na tela Script e volte aqui para escolher as campanhas ou grupos dele.
          </Empty>
        ) : (
          <p className="text-xs text-ink-muted">
            Uma campanha, grupo ou tipo de discagem só pode apontar para um script. Regras de scripts inativos são ignoradas. Avaliações já
            abertas não mudam de script.
          </p>
        )}
      </Card>
      {modelos?.map((m) => <RegrasModelo key={m.id} m={m} opcoes={opcoes} />)}
    </div>
  );
}

function RegrasModelo({ m, opcoes }: { m: ScriptModelo; opcoes?: FilterOptions }) {
  const qc = useQueryClient();
  const { data: regras } = useQuery({ queryKey: ["script-regras", m.id], queryFn: () => api.scriptRegras(m.id) });
  const [novoCampo, setNovoCampo] = useState<CampoRegraScript>("campanha");
  const [valor, setValor] = useState("");
  const salvar = useMutation({
    mutationFn: (lista: ScriptRegra[]) => api.salvarScriptRegras(m.id, lista.map(({ campo, valor, prioridade }) => ({ campo, valor, prioridade }))),
    onSuccess: (r) => {
      qc.setQueryData(["script-regras", m.id], r);
      qc.invalidateQueries({ queryKey: ["script-modelos"] });
      setValor("");
      toast.success("Regras salvas");
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const lista = regras ?? [];
  const usados = new Set(lista.filter((r) => r.campo === novoCampo).map((r) => r.valor));
  const sugestoes = opcoesDe(novoCampo, opcoes).filter((o) => !usados.has(o));
  const adicionar = () => {
    const v = valor.trim();
    if (!v || usados.has(v)) return;
    salvar.mutate([...lista, { campo: novoCampo, valor: v }]);
  };
  const listaId = `script-${m.id}-${novoCampo}`;

  return (
    <Card
      title={
        <span className="flex flex-wrap items-center gap-2">
          {m.nome}
          {m.padrao && <Pill tone="brand">padrão</Pill>}
          {!m.ativo && <Pill tone="warn">inativo</Pill>}
          {m.versao_ativa ? <Pill tone="good">v{m.versao_ativa.numero} publicada</Pill> : <Pill tone="warn">sem versão publicada</Pill>}
        </span>
      }
      subtitle={m.padrao ? "Vale para toda ligação sem regra. Também pode receber regras explícitas." : undefined}
    >
      {!regras ? (
        <Skeleton className="h-12" />
      ) : (
        <div className="space-y-3">
          {lista.length ? (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-[11px] text-ink-muted">
                  <th className="pb-1 font-medium">Critério</th>
                  <th className="pb-1 font-medium">Valor</th>
                  <th className="w-10" />
                </tr>
              </thead>
              <tbody>
                {lista.map((r) => (
                  <tr key={`${r.campo}-${r.valor}`} className="border-t border-line">
                    <td className="py-1.5 text-ink-2">{CAMPOS[r.campo]}</td>
                    <td className="py-1.5 font-medium">{r.valor}</td>
                    <td className="py-1.5 text-right">
                      <Button
                        size="icon"
                        variant="ghost"
                        aria-label={`Remover ${CAMPOS[r.campo]} ${r.valor}`}
                        disabled={salvar.isPending}
                        onClick={() => salvar.mutate(lista.filter((x) => x !== r))}
                      >
                        <X className="h-3.5 w-3.5" />
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="text-sm text-ink-muted">{m.padrao ? "Sem regras: usado quando nenhuma outra regra se aplica." : "Nenhuma regra: este script ainda não é usado."}</p>
          )}
          {m.chave === "ura" && !lista.length && (
            <p className="rounded-lg border border-brand/30 bg-brand/5 px-3 py-2 text-xs text-ink-2">Sugestão: vincule as campanhas/grupos da URA</p>
          )}
          <form
            className="flex flex-wrap items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              adicionar();
            }}
          >
            <select value={novoCampo} onChange={(e) => setNovoCampo(e.target.value as CampoRegraScript)} aria-label="Critério" className={campo}>
              {Object.entries(CAMPOS).map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
            <input
              list={listaId}
              value={valor}
              onChange={(e) => setValor(e.target.value)}
              placeholder={novoCampo === "campanha" ? "Id da campanha" : novoCampo === "grupo" ? "Grupo" : "Ex.: URA"}
              aria-label="Valor"
              className={cn(campo, "w-56")}
            />
            <datalist id={listaId}>
              {sugestoes.map((o) => (
                <option key={o} value={o} />
              ))}
            </datalist>
            <Button type="submit" size="sm" variant="soft" loading={salvar.isPending} disabled={!valor.trim() || usados.has(valor.trim())}>
              <Plus className="h-3.5 w-3.5" /> Adicionar
            </Button>
          </form>
        </div>
      )}
    </Card>
  );
}
