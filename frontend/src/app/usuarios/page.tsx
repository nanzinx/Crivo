"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, ShieldAlert, UserPlus, Users } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useAuth } from "@/components/auth-context";
import { Button, Card, Empty, Pill, Skeleton } from "@/components/ui/primitives";
import { api, type Usuario } from "@/lib/api";
import { cn, fmtAgo } from "@/lib/utils";

const PAPEIS: Record<string, { label: string; desc: string }> = {
  admin: { label: "Administrador", desc: "Tudo, inclusive usuários, alertas e saúde do sistema" },
  monitora: { label: "Monitora de qualidade", desc: "Ouve as ligações, registra o resultado da avaliação e recebe as notificações" },
  supervisor: { label: "Supervisor", desc: "Consulta a equipe dele, confirma tabulações e recebe as notificações da equipe" },
  leitura: { label: "Só leitura", desc: "Só consulta (inclusive alertas e saúde do sistema)" },
};

export default function UsuariosPage() {
  const { admin, usuario: eu } = useAuth();
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["usuarios"], queryFn: api.usuarios, enabled: admin });
  const [novo, setNovo] = useState({ email: "", nome: "", papel: "supervisor", senha: "" });

  const criar = useMutation({
    mutationFn: () => api.criarUsuario(novo),
    onSuccess: (u) => {
      toast.success(`${u.nome} cadastrado`, { description: "Passe a senha provisória por um canal seguro e peça para trocar no primeiro acesso." });
      setNovo({ email: "", nome: "", papel: "supervisor", senha: "" });
      qc.invalidateQueries({ queryKey: ["usuarios"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const editar = useMutation({
    mutationFn: ({ id, dados }: { id: number; dados: Parameters<typeof api.editarUsuario>[1] }) => api.editarUsuario(id, dados),
    onSuccess: () => {
      toast.success("Usuário atualizado");
      qc.invalidateQueries({ queryKey: ["usuarios"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });

  if (!admin) {
    return (
      <Card>
        <Empty icon={<ShieldAlert className="h-5 w-5" />} title="Só administradores gerenciam usuários" />
      </Card>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <header>
        <p className="mb-1 flex items-center gap-2 text-xs font-medium text-ink-muted">
          <Users className="h-3.5 w-3.5 text-brand" /> Acesso ao painel
        </p>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Usuários</h1>
      </header>

      <Card title="Cadastrar pessoa" subtitle="A senha é provisória: a pessoa troca em Minha conta">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            criar.mutate();
          }}
          className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1.3fr_180px_1fr_auto] lg:items-end"
        >
          {(
            [
              ["Nome", "nome", "text"],
              ["E-mail", "email", "email"],
            ] as const
          ).map(([label, k, type]) => (
            <label key={k} className="block">
              <span className="mb-1 block text-xs font-medium text-ink-2">{label}</span>
              <input
                type={type}
                required
                value={novo[k]}
                onChange={(e) => setNovo((x) => ({ ...x, [k]: e.target.value }))}
                className="h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand"
              />
            </label>
          ))}
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-ink-2">Perfil</span>
            <select
              value={novo.papel}
              onChange={(e) => setNovo((x) => ({ ...x, papel: e.target.value }))}
              className="h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand"
            >
              {Object.entries(PAPEIS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v.label}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-ink-2">Senha provisória</span>
            <input
              type="text"
              required
              minLength={8}
              autoComplete="off"
              value={novo.senha}
              onChange={(e) => setNovo((x) => ({ ...x, senha: e.target.value }))}
              className="h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none focus:border-brand"
            />
          </label>
          <Button type="submit" variant="primary" loading={criar.isPending}>
            <UserPlus className="h-4 w-4" /> Cadastrar
          </Button>
        </form>
        <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-[11px] text-ink-muted">
          {Object.values(PAPEIS).map((p) => (
            <li key={p.label}>
              <b className="font-medium text-ink-2">{p.label}:</b> {p.desc}
            </li>
          ))}
        </ul>
      </Card>

      <Card title="Usuários" subtitle={data ? `${data.length} usuário(s)` : undefined}>
        {isLoading || !data ? (
          <Skeleton className="h-40" />
        ) : (
          <ul className="divide-y divide-line">
            {data.map((u) => (
              <Linha key={u.id} u={u} eu={eu?.id === u.id} onEditar={(dados) => editar.mutate({ id: u.id, dados })} />
            ))}
          </ul>
        )}
      </Card>

      <EquipesCard />
    </div>
  );
}

function EquipesCard() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["equipes"], queryFn: api.equipes });
  const salvar = useMutation({
    mutationFn: ({ id, grupos }: { id: number; grupos: string[] }) => api.definirGrupos(id, grupos),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["equipes"] }),
    onError: (e) => toast.error((e as Error).message),
  });
  const salvarEquipes = useMutation({
    mutationFn: ({ id, ids }: { id: number; ids: number[] }) => api.definirEquipesDoSupervisor(id, ids),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["equipes"] }),
    onError: (e) => toast.error((e as Error).message),
  });
  if (!data) return <Skeleton className="h-32" />;
  return (
    <Card title="Equipes dos supervisores" subtitle="Cada supervisor vê só as ligações, avaliações e feedbacks das equipes e grupos marcados">
      {!data.supervisores.length ? (
        <p className="text-sm text-ink-muted">Nenhum supervisor cadastrado.</p>
      ) : !data.grupos.length ? (
        <p className="text-sm text-ink-muted">Nenhuma equipe conhecida ainda: elas vêm do relatório da discadora (grupo do Argus).</p>
      ) : (
        <ul className="divide-y divide-line">
          {data.supervisores.map((sup) => (
            <li key={sup.id} className={cn("py-3", !sup.ativo && "opacity-60")}>
              <p className="mb-1.5 flex items-center gap-2 text-sm font-medium">
                {sup.nome} {!sup.grupos.length && !sup.equipe_ids.length && <Pill tone="warn">sem equipe: não vê nada</Pill>}
              </p>
              {data.equipes.length > 0 && (
                <div className="mb-2 flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] font-medium text-ink-muted">Equipes:</span>
                  {data.equipes.map((e) => {
                    const marcado = sup.equipe_ids.includes(e.id);
                    return (
                      <button
                        key={e.id}
                        aria-pressed={marcado}
                        onClick={() =>
                          salvarEquipes.mutate({ id: sup.id, ids: marcado ? sup.equipe_ids.filter((x) => x !== e.id) : [...sup.equipe_ids, e.id] })
                        }
                        className={cn(
                          "rounded-lg border px-2.5 py-1 text-xs transition",
                          marcado ? "border-brand bg-brand-soft font-medium text-brand-ink" : "border-line text-ink-muted hover:text-ink",
                          !e.ativa && "opacity-60",
                        )}
                      >
                        {e.nome}
                        {!e.ativa && " (desativada)"}
                      </button>
                    );
                  })}
                </div>
              )}
              <div className="flex flex-wrap gap-1.5">
                {data.grupos.map((g) => {
                  const marcado = sup.grupos.includes(g.nome);
                  return (
                    <button
                      key={g.nome}
                      aria-pressed={marcado}
                      onClick={() =>
                        salvar.mutate({ id: sup.id, grupos: marcado ? sup.grupos.filter((x) => x !== g.nome) : [...sup.grupos, g.nome] })
                      }
                      className={cn(
                        "rounded-lg border px-2.5 py-1 text-xs transition",
                        marcado ? "border-brand bg-brand-soft font-medium text-brand-ink" : "border-line text-ink-muted hover:text-ink",
                      )}
                    >
                      {g.nome}
                      {g.supervisores_argus?.length ? <span className="ml-1 text-[10px] text-ink-muted">· Argus: {g.supervisores_argus.join(", ")}</span> : null}
                    </button>
                  );
                })}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Linha({ u, eu, onEditar }: { u: Usuario; eu: boolean; onEditar: (d: Parameters<typeof api.editarUsuario>[1]) => void }) {
  return (
    <li className={cn("grid gap-2 py-3 sm:grid-cols-[1fr_auto] sm:items-center", !u.ativo && "opacity-60")}>
      <div className="min-w-0">
        <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
          {u.nome} {eu && <Pill tone="brand">você</Pill>} {!u.ativo && <Pill>inativo</Pill>}
        </p>
        <p className="truncate text-xs text-ink-muted">
          {u.email} · último acesso {u.ultimo_login_em ? fmtAgo(u.ultimo_login_em) : "nunca"}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <select
          value={u.papel}
          onChange={(e) => onEditar({ papel: e.target.value })}
          aria-label={`Perfil de ${u.nome}`}
          className="h-8 rounded-lg border border-line bg-surface px-2 text-xs"
        >
          {Object.entries(PAPEIS).map(([k, v]) => (
            <option key={k} value={k}>
              {v.label}
            </option>
          ))}
        </select>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => {
            const s = window.prompt(`Nova senha provisória para ${u.nome} (mínimo 8 caracteres):`);
            if (s) onEditar({ senha: s });
          }}
        >
          <KeyRound className="h-3.5 w-3.5" /> Redefinir senha
        </Button>
        {!eu && (
          <Button size="sm" variant={u.ativo ? "ghost" : "soft"} onClick={() => onEditar({ ativo: !u.ativo })}>
            {u.ativo ? "Desativar" : "Reativar"}
          </Button>
        )}
      </div>
    </li>
  );
}
