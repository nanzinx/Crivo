"use client";

import { motion } from "framer-motion";
import { Settings2 } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ApontamentosConfig } from "@/components/configuracao/apontamentos";
import { EquipesConfig } from "@/components/configuracao/equipes";
import { IgnoradosConfig } from "@/components/configuracao/ignorados";
import { MetasConfig } from "@/components/configuracao/metas";
import { OutrosConfig } from "@/components/configuracao/outros";
import { ParametrosConfig } from "@/components/configuracao/parametros";
import { ScriptsConfig } from "@/components/configuracao/scripts";
import { TabulacoesConfig } from "@/components/configuracao/tabulacoes";
import { SoPara } from "@/components/so-para";
import { Skeleton } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

const ABAS = [
  { id: "metas", label: "Metas" },
  { id: "equipes", label: "Equipes" },
  { id: "ignorados", label: "Logins ignorados" },
  { id: "apontamentos", label: "Apontamentos" },
  { id: "tabulacoes", label: "Tabulações" },
  { id: "outros", label: "Outros" },
  { id: "scripts", label: "Scripts por campanha" },
  { id: "parametros", label: "Parâmetros" },
] as const;
type AbaId = (typeof ABAS)[number]["id"];

export default function ConfiguracaoPage() {
  return (
    <SoPara papeis={["admin"]}>
      <Suspense fallback={<Skeleton className="h-96" />}>
        <Conteudo />
      </Suspense>
    </SoPara>
  );
}

function Conteudo() {
  const router = useRouter();
  const pathname = usePathname();
  const sp = useSearchParams();
  const pedida = sp.get("aba");
  const aba: AbaId = ABAS.find((a) => a.id === pedida)?.id ?? "metas";
  const trocar = (id: AbaId) => router.replace(`${pathname}?aba=${id}`, { scroll: false });

  return (
    <div className="flex flex-col gap-5">
      <header>
        <p className="mb-1 flex items-center gap-2 text-xs font-medium text-ink-muted">
          <Settings2 className="h-3.5 w-3.5 text-brand" /> Só administradores
        </p>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Configuração</h1>
      </header>

      <div className="flex w-fit max-w-full overflow-x-auto rounded-xl border border-line bg-surface p-1" role="tablist">
        {ABAS.map(({ id, label }) => (
          <button
            key={id}
            role="tab"
            aria-selected={aba === id}
            onClick={() => trocar(id)}
            className={cn("relative h-8 shrink-0 rounded-lg px-4 text-sm font-medium text-ink-2", aba === id && "text-ink")}
          >
            {aba === id && <motion.span layoutId="config-tab" className="absolute inset-0 rounded-lg bg-raised" />}
            <span className="relative">{label}</span>
          </button>
        ))}
      </div>

      {aba === "metas" && <MetasConfig />}
      {aba === "tabulacoes" && <TabulacoesConfig />}
      {aba === "outros" && <OutrosConfig />}
      {aba === "apontamentos" && <ApontamentosConfig />}
      {aba === "scripts" && <ScriptsConfig />}
      {aba === "parametros" && <ParametrosConfig />}
      {aba === "equipes" && <EquipesConfig />}
      {aba === "ignorados" && <IgnoradosConfig />}
    </div>
  );
}
