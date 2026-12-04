"use client";

import { Check, ChevronDown, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/utils";

/** Seleção múltipla com busca, "todos" e chips. Vazio = todos. */
export function MultiSelect({
  opcoes,
  valor,
  onChange,
  rotulo,
  todos = "Todos",
  className,
}: {
  opcoes: { valor: string; rotulo?: string; extra?: string }[];
  valor: string[];
  onChange: (v: string[]) => void;
  rotulo: string;
  todos?: string;
  className?: string;
}) {
  const [aberto, setAberto] = useState(false);
  const [busca, setBusca] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!aberto) return;
    const fora = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setAberto(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setAberto(false);
    document.addEventListener("mousedown", fora);
    document.addEventListener("keydown", esc);
    return () => (document.removeEventListener("mousedown", fora), document.removeEventListener("keydown", esc));
  }, [aberto]);
  const filtradas = useMemo(() => {
    const b = busca.trim().toLowerCase();
    return b ? opcoes.filter((o) => (o.rotulo ?? o.valor).toLowerCase().includes(b)) : opcoes;
  }, [busca, opcoes]);
  const sel = new Set(valor);
  const alternar = (v: string) => onChange(sel.has(v) ? valor.filter((x) => x !== v) : [...valor, v]);
  const texto =
    valor.length === 0 ? todos : valor.length === 1 ? (opcoes.find((o) => o.valor === valor[0])?.rotulo ?? valor[0]) : `${valor.length} selecionadas`;

  return (
    <div ref={ref} className={cn("relative", className)}>
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={aberto}
        aria-label={rotulo}
        onClick={() => setAberto((a) => !a)}
        className={cn(
          "flex h-9 w-full items-center gap-2 rounded-xl border bg-surface pl-3 pr-2 text-left text-sm transition hover:border-ink/20",
          valor.length ? "border-brand/40 bg-brand-soft/40" : "border-line",
        )}
      >
        <span className="min-w-0 flex-1 truncate">{texto}</span>
        {valor.length > 0 && (
          <span
            role="button"
            tabIndex={-1}
            aria-label="Limpar"
            onClick={(e) => (e.stopPropagation(), onChange([]))}
            className="grid h-5 w-5 place-items-center rounded-md text-ink-muted hover:bg-raised hover:text-ink"
          >
            <X className="h-3.5 w-3.5" />
          </span>
        )}
        <ChevronDown className="h-4 w-4 text-ink-muted" />
      </button>
      {aberto && (
        <div className="absolute z-40 mt-1 w-full min-w-[240px] overflow-hidden rounded-xl border border-line bg-surface shadow-pop" role="listbox" aria-multiselectable>
          {opcoes.length > 6 && (
            <input
              autoFocus
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              placeholder="Buscar…"
              className="h-9 w-full border-b border-line bg-transparent px-3 text-sm outline-none"
            />
          )}
          <div className="scroll-thin max-h-72 overflow-y-auto py-1">
            <button
              type="button"
              onClick={() => onChange([])}
              className={cn("flex w-full items-center gap-2 px-3 py-1.5 text-sm hover:bg-raised", !valor.length && "font-medium")}
            >
              <span className={cn("grid h-4 w-4 place-items-center rounded border", !valor.length ? "border-brand bg-brand text-white" : "border-line")}>
                {!valor.length && <Check className="h-3 w-3" />}
              </span>
              {todos}
            </button>
            {filtradas.map((o) => (
              <button
                key={o.valor}
                type="button"
                role="option"
                aria-selected={sel.has(o.valor)}
                onClick={() => alternar(o.valor)}
                className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm hover:bg-raised"
              >
                <span className={cn("grid h-4 w-4 shrink-0 place-items-center rounded border", sel.has(o.valor) ? "border-brand bg-brand text-white" : "border-line")}>
                  {sel.has(o.valor) && <Check className="h-3 w-3" />}
                </span>
                <span className="min-w-0 flex-1 truncate">{o.rotulo ?? o.valor}</span>
                {o.extra && <span className="num text-[11px] text-ink-muted">{o.extra}</span>}
              </button>
            ))}
            {!filtradas.length && <p className="px-3 py-2 text-xs text-ink-muted">Nada encontrado</p>}
          </div>
        </div>
      )}
    </div>
  );
}
