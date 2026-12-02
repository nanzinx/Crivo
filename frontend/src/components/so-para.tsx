"use client";

import { ShieldAlert } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { useAuth } from "@/components/auth-context";
import { Card, Empty } from "@/components/ui/primitives";
import type { Papel } from "@/lib/api";

/** Perfis que veem Alertas e relatórios e Saúde do sistema (igual a `exigir_sistema` no backend). */
export const PAPEIS_SISTEMA: Papel[] = ["admin", "leitura"];

/**
 * Protege uma página contra acesso direto pela URL: só renderiza (e só busca dados) para os perfis indicados.
 * Com o login desligado, todos são administradores.
 */
export function SoPara({ papeis, children }: { papeis: Papel[]; children: ReactNode }) {
  const { estado, usuario } = useAuth();
  const semLogin = estado ? !estado.auth_ativo : false;
  if (semLogin || (usuario && papeis.includes(usuario.papel))) return <>{children}</>;
  return (
    <Card>
      <Empty icon={<ShieldAlert className="h-5 w-5" />} title="Sem acesso">
        Seu perfil não tem acesso a esta página.{" "}
        <Link href="/" className="text-brand-ink underline">
          Voltar ao início
        </Link>
        .
      </Empty>
    </Card>
  );
}
