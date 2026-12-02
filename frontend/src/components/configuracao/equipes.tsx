"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Power, Trash2, Users, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { toast } from "sonner";
import { Button, Card, Empty, Pill, Skeleton } from "@/components/ui/primitives";
import { api, type EquipeAdmin, type Equipes } from "@/lib/api";
import { cn } from "@/lib/utils";

const CAMPO = "h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none transition hover:border-ink/20 focus:border-brand";

export function EquipesConfig() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["equipes"], queryFn: api.equipes });
  // `null` = diálogo fechado; `"nova"` = criando; objeto = editando
  const [editando, setEditando] = useState<EquipeAdmin | "nova" | null>(null);

  const refrescar = () => qc.invalidateQueries();
  const alternar = useMutation({
    mutationFn: (e: EquipeAdmin) => api.editarEquipe(e.id, { ativa: !e.ativa }),
    onSuccess: (e) => {
      toast.success(e.ativa ? `Equipe ${e.nome} reativada` : `Equipe ${e.nome} desativada`, {
        description: e.ativa ? undefined : "Os supervisores dela deixam de ver estes grupos até a equipe voltar.",
      });
      refrescar();
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const excluir = useMutation({
    mutationFn: (e: EquipeAdmin) => api.excluirEquipe(e.id),
    onSuccess: () => {
      toast.success("Equipe excluída");
      refrescar();
    },
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="max-w-2xl">
          <p className="mb-1 flex items-center gap-2 text-xs font-medium text-ink-muted">
            <Users className="h-3.5 w-3.5 text-brand" /> Quem acompanha cada grupo do Argus
          </p>
          <h2 className="text-xl font-semibold tracking-tight">Equipes</h2>
          <p className="mt-2 text-sm text-ink-2">
            Uma equipe reúne grupos do Argus e os supervisores que a acompanham. Cada grupo fica em uma equipe só. O supervisor vê as ligações,
            avaliações e feedbacks dos grupos das equipes ativas dele.
          </p>
        </div>
        <Button variant="primary" size="sm" onClick={() => setEditando("nova")} className="shrink-0">
          <Plus className="h-4 w-4" /> Nova equipe
        </Button>
      </header>

      {isLoading || !data ? (
        <Skeleton className="h-48" />
      ) : (
        <>
          <Card title="Equipes cadastradas" subtitle={`${data.equipes.length} equipe(s)`}>
            {!data.equipes.length ? (
              <Empty icon={<Users className="h-5 w-5" />} title="Nenhuma equipe criada ainda">
                Crie uma equipe para reunir grupos do Argus e ligar supervisores a ela.
              </Empty>
            ) : (
              <ul className="divide-y divide-line">
                {data.equipes.map((e) => (
                  <li key={e.id} className={cn("grid gap-3 py-3 sm:grid-cols-[1fr_auto] sm:items-start", !e.ativa && "opacity-70")}>
                    <div className="min-w-0">
                      <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
                        {e.nome} {!e.ativa && <Pill tone="warn">desativada</Pill>}
                      </p>
                      {e.descricao && <p className="mt-0.5 text-xs text-ink-muted">{e.descricao}</p>}
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {e.grupos.length ? (
                          e.grupos.map((g) => (
                            <span key={g} className="rounded-lg border border-line bg-raised px-2 py-0.5 text-xs text-ink-2">
                              {g}
                            </span>
                          ))
                        ) : (
                          <span className="text-xs text-ink-muted">Nenhum grupo</span>
                        )}
                      </div>
                      <p className="mt-2 text-xs text-ink-muted">
                        <b className="font-medium text-ink-2">Supervisores:</b>{" "}
                        {e.supervisores.length ? e.supervisores.map((s) => s.nome).join(", ") : "nenhum"}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button size="sm" variant="outline" onClick={() => setEditando(e)}>
                        <Pencil className="h-3.5 w-3.5" /> Editar
                      </Button>
                      <Button size="sm" variant={e.ativa ? "ghost" : "soft"} onClick={() => alternar.mutate(e)} loading={alternar.isPending && alternar.variables?.id === e.id}>
                        <Power className="h-3.5 w-3.5" /> {e.ativa ? "Desativar" : "Reativar"}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-critical"
                        onClick={() => {
                          if (window.confirm(`Excluir a equipe "${e.nome}"?\n\nOs grupos ficam sem equipe e os supervisores deixam de vê-los por ela. Isso não apaga ligações.`)) excluir.mutate(e);
                        }}
                        aria-label={`Excluir ${e.nome}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" /> Excluir
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card title="Grupos sem equipe" subtitle="Vistos nas ligações e nos operadores do Argus, ainda fora de qualquer equipe">
            {data.grupos_sem_equipe.length ? (
              <div className="flex flex-wrap gap-1.5">
                {data.grupos_sem_equipe.map((g) => (
                  <span key={g} className="rounded-lg border border-dashed border-line px-2 py-0.5 text-xs text-ink-muted">
                    {g}
                  </span>
                ))}
              </div>
            ) : (
              <p className="text-sm text-ink-muted">Todos os grupos conhecidos já estão em uma equipe.</p>
            )}
          </Card>
        </>
      )}

      {data && editando && <Dialogo dados={data} equipe={editando === "nova" ? null : editando} onClose={() => setEditando(null)} />}
    </div>
  );
}

function Chip({ marcado, onClick, children, disabled }: { marcado: boolean; onClick: () => void; children: React.ReactNode; disabled?: boolean }) {
  return (
    <button
      type="button"
      aria-pressed={marcado}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "rounded-lg border px-2.5 py-1 text-xs transition disabled:cursor-not-allowed disabled:opacity-50",
        marcado ? "border-brand bg-brand-soft font-medium text-brand-ink" : "border-line text-ink-muted hover:text-ink",
      )}
    >
      {children}
    </button>
  );
}

function alternarItem<T>(lista: T[], item: T): T[] {
  return lista.includes(item) ? lista.filter((x) => x !== item) : [...lista, item];
}

function Dialogo({ dados, equipe, onClose }: { dados: Equipes; equipe: EquipeAdmin | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [montado, setMontado] = useState(false);
  useEffect(() => setMontado(true), []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const [nome, setNome] = useState(equipe?.nome ?? "");
  const [descricao, setDescricao] = useState(equipe?.descricao ?? "");
  const [grupos, setGrupos] = useState<string[]>(equipe?.grupos ?? []);
  const inicialSups = useMemo(() => (equipe ? equipe.supervisores.map((s) => s.id) : []), [equipe]);
  const [sups, setSups] = useState<number[]>(inicialSups);

  // grupos desta equipe + os sem equipe (grupo de outra equipe não pode ser escolhido aqui)
  const disponiveis = useMemo(() => [...new Set([...(equipe?.grupos ?? []), ...dados.grupos_sem_equipe])].sort((a, b) => a.localeCompare(b)), [equipe, dados]);
  const supervisores = dados.supervisores.filter((s) => s.ativo || inicialSups.includes(s.id));

  const salvar = useMutation({
    mutationFn: async () => {
      const corpo = { nome: nome.trim(), descricao: descricao.trim() || null, grupos };
      const salva = equipe ? await api.editarEquipe(equipe.id, corpo) : await api.criarEquipe(corpo);
      // vínculo é por supervisor: só mexe em quem mudou
      for (const s of dados.supervisores) {
        const tinha = inicialSups.includes(s.id);
        const quer = sups.includes(s.id);
        if (tinha === quer) continue;
        await api.definirEquipesDoSupervisor(s.id, quer ? [...new Set([...s.equipe_ids, salva.id])] : s.equipe_ids.filter((x) => x !== salva.id));
      }
      return salva;
    },
    onSuccess: (e) => {
      toast.success(equipe ? `Equipe ${e.nome} atualizada` : `Equipe ${e.nome} criada`);
      qc.invalidateQueries();
      onClose();
    },
    onError: (e) => {
      toast.error((e as Error).message);
      qc.invalidateQueries({ queryKey: ["equipes"] });
    },
  });

  if (!montado) return null;
  return createPortal(
    <div className="fixed inset-0 z-[70] flex items-end justify-center bg-black/40 p-0 backdrop-blur-[2px] sm:items-center sm:p-4" onClick={onClose}>
      <form
        role="dialog"
        aria-modal
        aria-label={equipe ? "Editar equipe" : "Nova equipe"}
        onClick={(e) => e.stopPropagation()}
        onSubmit={(e) => {
          e.preventDefault();
          if (nome.trim()) salvar.mutate();
        }}
        className="flex max-h-[92dvh] w-full max-w-xl flex-col overflow-hidden rounded-t-3xl border border-line bg-surface shadow-pop sm:rounded-3xl"
      >
        <header className="flex items-start justify-between gap-3 border-b border-line p-4 sm:p-5">
          <h2 className="text-lg font-semibold tracking-tight">{equipe ? "Editar equipe" : "Nova equipe"}</h2>
          <Button type="button" variant="ghost" size="icon" onClick={onClose} aria-label="Fechar (Esc)">
            <X className="h-5 w-5" />
          </Button>
        </header>

        <div className="scroll-thin flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">
          <label className="block">
            <span className="mb-1 block text-[11px] font-medium text-ink-muted">Nome</span>
            <input value={nome} onChange={(e) => setNome(e.target.value)} required maxLength={128} autoFocus className={CAMPO} />
          </label>
          <label className="block">
            <span className="mb-1 block text-[11px] font-medium text-ink-muted">Descrição (opcional)</span>
            <input value={descricao} onChange={(e) => setDescricao(e.target.value)} maxLength={500} className={CAMPO} />
          </label>

          <div>
            <p className="mb-1.5 text-[11px] font-medium text-ink-muted">Grupos do Argus ({grupos.length} marcado(s))</p>
            {disponiveis.length ? (
              <div className="flex flex-wrap gap-1.5">
                {disponiveis.map((g) => (
                  <Chip key={g} marcado={grupos.includes(g)} onClick={() => setGrupos((x) => alternarItem(x, g))}>
                    {g}
                  </Chip>
                ))}
              </div>
            ) : (
              <p className="text-xs text-ink-muted">Nenhum grupo livre: todos os grupos conhecidos já estão em outras equipes.</p>
            )}
            <p className="mt-1.5 text-[11px] text-ink-muted">Aparecem só os grupos desta equipe e os que ainda estão sem equipe.</p>
          </div>

          <div>
            <p className="mb-1.5 text-[11px] font-medium text-ink-muted">Supervisores</p>
            {supervisores.length ? (
              <div className="flex flex-wrap gap-1.5">
                {supervisores.map((s) => (
                  <Chip key={s.id} marcado={sups.includes(s.id)} onClick={() => setSups((x) => alternarItem(x, s.id))}>
                    {s.nome}
                    {!s.ativo && " (inativo)"}
                  </Chip>
                ))}
              </div>
            ) : (
              <p className="text-xs text-ink-muted">Nenhum supervisor cadastrado (crie em Usuários, com o perfil Supervisor).</p>
            )}
          </div>
        </div>

        <footer className="flex justify-end gap-2 border-t border-line p-4 sm:p-5">
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button type="submit" variant="primary" loading={salvar.isPending} disabled={!nome.trim()}>
            {equipe ? "Salvar" : "Criar equipe"}
          </Button>
        </footer>
      </form>
    </div>,
    document.body,
  );
}
