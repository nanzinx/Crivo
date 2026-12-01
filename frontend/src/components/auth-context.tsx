"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, type ReactNode } from "react";
import { api, type EstadoAuth, type Usuario } from "@/lib/api";

type Auth = {
  carregando: boolean;
  estado: EstadoAuth | undefined;
  usuario: Usuario | null;
  /** Pode alterar dados (confirmar tabulação, importar, alertas...). Falso para o perfil "só leitura". */
  podeEditar: boolean;
  /** Registra o resultado das ligações (monitora de qualidade ou administrador). */
  podeAvaliar: boolean;
  admin: boolean;
  /** Registra apontamentos do operador (administrador, supervisor da equipe ou monitora). */
  podeApontar: boolean;
  /** Anula apontamentos (administrador ou supervisor da equipe). */
  podeAnularEvento: boolean;
  /** Vê Alertas e relatórios e Saúde do sistema (administrador, só leitura ou login desligado). Os demais veem as notificações. */
  veSistema: boolean;
  sair: () => Promise<void>;
};

const Ctx = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["auth"], queryFn: api.estadoAuth, staleTime: 60_000, retry: 0 });
  const usuario = data?.usuario ?? null;
  const semLogin = data ? !data.auth_ativo : false;
  const value: Auth = {
    carregando: isLoading,
    estado: data,
    usuario,
    podeEditar: semLogin || (!!usuario && usuario.papel !== "leitura"),
    podeAvaliar: semLogin || usuario?.papel === "monitora" || usuario?.papel === "admin",
    admin: semLogin || usuario?.papel === "admin",
    podeApontar: semLogin || (!!usuario && ["admin", "supervisor", "monitora"].includes(usuario.papel)),
    podeAnularEvento: semLogin || usuario?.papel === "admin" || usuario?.papel === "supervisor",
    veSistema: semLogin || usuario?.papel === "admin" || usuario?.papel === "leitura",
    sair: async () => {
      await api.logout().catch(() => undefined);
      qc.clear();
      window.location.href = "/login";
    },
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth fora do AuthProvider");
  return v;
}
