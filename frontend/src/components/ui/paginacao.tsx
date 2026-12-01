"use client";

import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/primitives";
import { fmtInt } from "@/lib/utils";

/** Paginação reutilizável: primeira/última, ±5, anterior/próxima e "ir para página". Páginas começam em 1. */
export function Paginacao({
  page,
  paginas,
  total,
  pageSize,
  onPage,
  className,
}: {
  page: number;
  paginas: number;
  total: number;
  pageSize: number;
  onPage: (p: number) => void;
  className?: string;
}) {
  const ultima = Math.max(1, paginas);
  const atual = Math.min(Math.max(1, page), ultima);
  const [alvo, setAlvo] = useState(String(atual));
  useEffect(() => setAlvo(String(atual)), [atual]);

  const ir = (p: number) => {
    const n = Math.min(ultima, Math.max(1, Math.trunc(p)));
    if (n !== atual) onPage(n);
  };
  const confirmar = () => {
    const n = Number(alvo);
    if (Number.isFinite(n) && alvo.trim() !== "") ir(n);
    else setAlvo(String(atual));
  };

  const de = total === 0 ? 0 : (atual - 1) * pageSize + 1;
  const ate = Math.min(atual * pageSize, total);
  const noInicio = atual <= 1;
  const noFim = atual >= ultima;

  return (
    <div className={`flex flex-wrap items-center justify-between gap-x-4 gap-y-2 text-xs text-ink-muted ${className ?? ""}`}>
      <span className="num">
        {fmtInt(de)}–{fmtInt(ate)} de {fmtInt(total)} · página {fmtInt(atual)} de {fmtInt(ultima)}
      </span>
      <nav aria-label="Paginação" className="flex flex-wrap items-center gap-1">
        <Button size="icon" variant="ghost" disabled={noInicio} onClick={() => ir(1)} aria-label="Primeira página" title="Primeira página">
          <ChevronsLeft className="h-4 w-4" />
        </Button>
        <Button size="sm" variant="ghost" disabled={noInicio} onClick={() => ir(atual - 5)} aria-label="Voltar 5 páginas" title="Voltar 5 páginas">
          −5
        </Button>
        <Button size="icon" variant="ghost" disabled={noInicio} onClick={() => ir(atual - 1)} aria-label="Página anterior" title="Página anterior">
          <ChevronLeft className="h-4 w-4" />
        </Button>
        <Button size="icon" variant="ghost" disabled={noFim} onClick={() => ir(atual + 1)} aria-label="Próxima página" title="Próxima página">
          <ChevronRight className="h-4 w-4" />
        </Button>
        <Button size="sm" variant="ghost" disabled={noFim} onClick={() => ir(atual + 5)} aria-label="Avançar 5 páginas" title="Avançar 5 páginas">
          +5
        </Button>
        <Button size="icon" variant="ghost" disabled={noFim} onClick={() => ir(ultima)} aria-label="Última página" title="Última página">
          <ChevronsRight className="h-4 w-4" />
        </Button>
        <label className="ml-2 flex items-center gap-1.5">
          <span>Ir para página</span>
          <input
            type="number"
            inputMode="numeric"
            min={1}
            max={ultima}
            value={alvo}
            onChange={(e) => setAlvo(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && confirmar()}
            onBlur={() => setAlvo(String(atual))}
            aria-label="Ir para página"
            className="num h-8 w-16 rounded-xl border border-line bg-surface px-2 text-center text-xs text-ink outline-none transition hover:border-ink/20 focus:border-brand"
          />
        </label>
      </nav>
    </div>
  );
}
