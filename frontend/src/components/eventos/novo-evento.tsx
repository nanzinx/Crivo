"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PhoneCall, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { toast } from "sonner";
import { Button, Select } from "@/components/ui/primitives";
import { api, type GravidadeEvento } from "@/lib/api";
import { fmtDateTime, isoDate } from "@/lib/utils";
import { GRAVIDADE_EVENTO } from "./timeline";

const CAMPO = "h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none transition hover:border-ink/20 focus:border-brand";

function Campo({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block min-w-0">
      <span className="mb-1 block text-[11px] font-medium text-ink-muted">{label}</span>
      {children}
    </label>
  );
}

/**
 * Diálogo "Novo apontamento". Com `operador` já definido (página do operador, gaveta da ligação) ele vem fixo;
 * sem ele (Supervisão), aparece a lista de operadores. `callId` vincula a ligação (opcional).
 */
export function NovoEvento({ aberto, onClose, operador, callId }: { aberto: boolean; onClose: () => void; operador?: string; callId?: number | null }) {
  const [montado, setMontado] = useState(false);
  useEffect(() => setMontado(true), []);
  useEffect(() => {
    if (!aberto) return;
    // captura: o Esc fecha só o diálogo (e não a gaveta da ligação aberta por baixo)
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopImmediatePropagation();
      onClose();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [aberto, onClose]);
  if (!montado || !aberto) return null;
  return createPortal(<Formulario onClose={onClose} operadorFixo={operador} callIdInicial={callId ?? null} />, document.body);
}

function Formulario({ onClose, operadorFixo, callIdInicial }: { onClose: () => void; operadorFixo?: string; callIdInicial: number | null }) {
  const qc = useQueryClient();
  const hoje = isoDate(new Date());
  const [operador, setOperador] = useState(operadorFixo ?? "");
  const [tipo, setTipo] = useState("");
  const [gravidade, setGravidade] = useState<GravidadeEvento>("info");
  const [titulo, setTitulo] = useState("");
  const [descricao, setDescricao] = useState("");
  const [data, setData] = useState(hoje);
  const [callId, setCallId] = useState<number | null>(callIdInicial);

  const { data: tipos } = useQuery({ queryKey: ["eventos", "tipos"], queryFn: api.eventoTipos, staleTime: 300_000 });
  const manuais = (tipos ?? []).filter((t) => t.origem === "manual" && t.ativo);
  const { data: opts } = useQuery({ queryKey: ["options"], queryFn: api.options, staleTime: 300_000, enabled: !operadorFixo });
  // ligações recentes do operador, para vincular (só quando a ligação não veio pronta)
  const { data: ligacoes } = useQuery({
    queryKey: ["eventos", "ligacoes", operador],
    queryFn: () => api.calls({ operador }, 1, 30),
    enabled: !!operador && callIdInicial == null,
    staleTime: 60_000,
  });

  useEffect(() => {
    if (!tipo && manuais.length) escolherTipo(manuais[0].codigo);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [manuais.length]);

  function escolherTipo(codigo: string) {
    setTipo(codigo);
    const t = manuais.find((x) => x.codigo === codigo);
    if (t) setGravidade(t.gravidade_padrao); // preenche pela gravidade padrão do tipo; dá para trocar depois
  }

  const salvar = useMutation({
    mutationFn: () =>
      api.criarEvento({ operador, tipo, titulo: titulo.trim(), descricao: descricao.trim() || null, gravidade, data, call_id: callId }),
    onSuccess: () => {
      toast.success("Apontamento registrado");
      qc.invalidateQueries({ queryKey: ["eventos"] });
      onClose();
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const valido = !!operador.trim() && !!tipo && !!titulo.trim() && !!data;

  return (
    <div className="fixed inset-0 z-[70] flex items-end justify-center bg-black/40 p-0 backdrop-blur-[2px] sm:items-center sm:p-4" onClick={onClose}>
      <form
        role="dialog"
        aria-modal
        aria-label="Novo apontamento"
        onClick={(e) => e.stopPropagation()}
        onSubmit={(e) => {
          e.preventDefault();
          if (valido) salvar.mutate();
        }}
        className="flex max-h-[92dvh] w-full max-w-lg flex-col overflow-hidden rounded-t-3xl border border-line bg-surface shadow-pop sm:rounded-3xl"
      >
        <header className="flex items-start justify-between gap-3 border-b border-line p-4 sm:p-5">
          <div className="min-w-0">
            <h2 className="text-lg font-semibold tracking-tight">Novo apontamento</h2>
            {operadorFixo && <p className="truncate text-xs text-ink-muted">{operadorFixo}</p>}
          </div>
          <Button type="button" variant="ghost" size="icon" onClick={onClose} aria-label="Fechar (Esc)">
            <X className="h-5 w-5" />
          </Button>
        </header>

        <div className="scroll-thin flex-1 space-y-3 overflow-y-auto p-4 sm:p-5">
          {!operadorFixo && (
            <Select label="Operador" value={operador} onChange={(e) => (setOperador(e.target.value), setCallId(null))} required>
              <option value="">Escolha o operador</option>
              {opts?.operadores.map((o) => (
                <option key={o.nome} value={o.nome}>
                  {o.nome}
                </option>
              ))}
            </Select>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <Select label="Tipo" value={tipo} onChange={(e) => escolherTipo(e.target.value)} required>
              {manuais.map((t) => (
                <option key={t.codigo} value={t.codigo}>
                  {t.nome}
                </option>
              ))}
            </Select>
            <Select label="Gravidade" value={gravidade} onChange={(e) => setGravidade(e.target.value as GravidadeEvento)}>
              {(Object.keys(GRAVIDADE_EVENTO) as GravidadeEvento[]).map((g) => (
                <option key={g} value={g}>
                  {GRAVIDADE_EVENTO[g].label}
                </option>
              ))}
            </Select>
          </div>
          <Campo label="Título">
            <input value={titulo} onChange={(e) => setTitulo(e.target.value)} maxLength={160} placeholder="Resumo em uma linha" required autoFocus className={CAMPO} />
          </Campo>
          <Campo label="Descrição (opcional)">
            <textarea
              value={descricao}
              onChange={(e) => setDescricao(e.target.value)}
              rows={4}
              maxLength={5000}
              placeholder="O que aconteceu, o que foi combinado..."
              className="w-full resize-none rounded-xl border border-line bg-surface p-3 text-sm outline-none transition hover:border-ink/20 focus:border-brand"
            />
          </Campo>
          <div className="grid gap-3 sm:grid-cols-2">
            <Campo label="Data">
              <input type="date" value={data} max={hoje} onChange={(e) => setData(e.target.value)} required className={CAMPO} />
            </Campo>
            {callIdInicial != null ? (
              <div>
                <span className="mb-1 block text-[11px] font-medium text-ink-muted">Ligação</span>
                <div className="flex h-9 items-center justify-between gap-2 rounded-xl bg-brand-soft px-3 text-xs text-brand-ink">
                  <span className="inline-flex items-center gap-1.5 truncate">
                    <PhoneCall className="h-3.5 w-3.5 shrink-0" /> {callId ? `Ligação #${callId} vinculada` : "Sem ligação"}
                  </span>
                  {callId && (
                    <button type="button" onClick={() => setCallId(null)} className="shrink-0 underline">
                      remover
                    </button>
                  )}
                </div>
              </div>
            ) : (
              <Select label="Ligação (opcional)" value={callId ? String(callId) : ""} onChange={(e) => setCallId(e.target.value ? Number(e.target.value) : null)} disabled={!operador}>
                <option value="">Nenhuma</option>
                {ligacoes?.items.map((c) => (
                  <option key={c.id} value={c.id}>
                    {fmtDateTime(c.data_ligacao)} · {c.categoria_label ?? c.tabulacao_operador ?? `#${c.id}`}
                  </option>
                ))}
              </Select>
            )}
          </div>
          <p className="text-[11px] text-ink-muted">Não inclua dados pessoais do cliente (nome, CPF, telefone, endereço). Fale do atendimento, não da pessoa atendida.</p>
        </div>

        <footer className="flex justify-end gap-2 border-t border-line p-3 sm:p-4">
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button type="submit" variant="primary" loading={salvar.isPending} disabled={!valido}>
            Registrar apontamento
          </Button>
        </footer>
      </form>
    </div>
  );
}
