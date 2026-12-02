"use client";

import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { AlertTriangle, Ear, FileArchive, FileSpreadsheet, ListMusic, PhoneIncoming, PhoneOutgoing } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { CallDrawer, PlayButton } from "@/components/calls/call-drawer";
import { FilterBar } from "@/components/filters/filter-bar";
import { useFilters } from "@/components/filters/use-filters";
import { Button, Card, CategoryBadge, Empty, GravidadePill, NaoLigarPill, Pill, Skeleton } from "@/components/ui/primitives";
import { Paginacao } from "@/components/ui/paginacao";
import { toast } from "sonner";
import { useAuth } from "@/components/auth-context";
import { api, baixarGravacoesZip, exportUrl, exportXlsxUrl, type Call } from "@/lib/api";
import { DESLIG_AUSENTE_DICA, DESLIG_LABEL, STATUS_LABEL, cn, fmtDateTime, fmtDur, fmtInt, maskPhone } from "@/lib/utils";

const PAGE_SIZE = 50;

export default function Page() {
  return (
    <Suspense>
      <Ligacoes />
    </Suspense>
  );
}

function Ligacoes() {
  const { filters: f, page, setPage, ordenar, setOrdenar, query } = useFilters();
  const { podeEditar } = useAuth();
  const zip = useMutation({
    mutationFn: () => {
      toast(`Montando o .zip com ${fmtInt(data?.total ?? 0)} ligações…`, { id: "zip", duration: 60_000 });
      return baixarGravacoesZip(f, (j) => {
        const txt =
          j.status === "baixando"
            ? `Buscando gravações no Argus: ${fmtInt(j.baixadas)} de ${fmtInt(j.a_baixar)}…`
            : j.status === "compactando"
              ? "Compactando o .zip…"
              : j.status === "na_fila"
                ? "Aguardando outro .zip terminar…"
                : null;
        if (txt) toast(txt, { id: "zip", duration: 60_000 });
      });
    },
    onSuccess: (r) =>
      toast.success(`${fmtInt(r.incluidas)} gravações no .zip`, {
        id: "zip",
        duration: 8000,
        description: r.semAudio ? `${fmtInt(r.semAudio)} ligações sem gravação (motivo na planilha lista_gravacoes.xlsx do .zip)` : undefined,
      }),
    onError: (e) => toast.error((e as Error).message, { id: "zip", duration: 10_000 }),
  });
  const sp = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [cursor, setCursor] = useState(0);
  const { data, isLoading, isFetching } = useQuery({
    queryKey: ["calls", query],
    queryFn: () => api.calls(f, page, PAGE_SIZE, ordenar),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  });

  // A ligação aberta fica na URL (?ligacao=123): dá para mandar o link para alguém
  const openId = Number(sp.get("ligacao")) || null;
  const setOpen = useCallback(
    (id: number | null) => {
      const next = new URLSearchParams(sp.toString());
      if (id) next.set("ligacao", String(id));
      else next.delete("ligacao");
      router.replace(`${pathname}?${next}`, { scroll: false });
    },
    [sp, router, pathname],
  );

  const items = data?.items ?? [];
  const paginas = data?.paginas ?? 1;

  // Filtro que reduz o total pode deixar a página pedida além da última: volta para a última
  useEffect(() => {
    if (data && page > paginas) setPage(paginas);
  }, [data, page, paginas, setPage]);

  // Navegação por teclado: j/k move, Enter abre
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (openId || ["INPUT", "SELECT", "TEXTAREA"].includes(t.tagName)) return;
      if (e.key === "j") setCursor((c) => Math.min(items.length - 1, c + 1));
      else if (e.key === "k") setCursor((c) => Math.max(0, c - 1));
      else if (e.key === "Enter" && items[cursor]) setOpen(items[cursor].id);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [items, cursor, openId, setOpen]);
  useEffect(() => setCursor(0), [query]);

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="mb-1 text-xs font-medium text-ink-muted">
            {data ? `${fmtInt(data.total)} ligações encontradas` : "Carregando…"}
            {isFetching && !isLoading && <span className="ml-2 animate-pulse">· atualizando</span>}
          </p>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Ligações</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          {podeEditar && (
            <Button
              variant="outline"
              size="sm"
              loading={zip.isPending}
              disabled={!data?.total}
              onClick={() => zip.mutate()}
              title="Baixa as gravações filtradas em pastas: Equipe / Operador / Cliente / Tabulação"
            >
              <FileArchive className="h-4 w-4" /> Baixar gravações (.zip)
            </Button>
          )}
          <a href={exportUrl(f)} download title="CSV simples, para outros sistemas">
            <Button variant="ghost" size="sm">
              CSV
            </Button>
          </a>
          <a href={exportXlsxUrl(f)} download title="Planilha com a identidade da BenConsig: resumo, gráficos, filtros e destaques">
            <Button variant="primary" size="sm">
              <FileSpreadsheet className="h-4 w-4" /> Exportar Excel
            </Button>
          </a>
        </div>
      </header>

      <FilterBar showStatus />

      <Card className="p-0 sm:p-0">
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-2.5 text-xs text-ink-muted">
          <span>{data ? `${fmtInt(data.total)} ${data.total === 1 ? "ligação" : "ligações"}` : "Carregando…"}</span>
          <label className="flex items-center gap-2">
            <span>Ordenar</span>
            <select
              value={ordenar}
              onChange={(e) => setOrdenar(e.target.value as "recentes" | "antigas")}
              aria-label="Ordenar ligações"
              className="h-8 rounded-xl border border-line bg-surface px-2.5 text-xs text-ink outline-none transition hover:border-ink/20 focus:border-brand"
            >
              <option value="recentes">Mais recentes</option>
              <option value="antigas">Mais antigas</option>
            </select>
          </label>
        </div>
        {isLoading ? (
          <div className="space-y-2 p-4">
            {Array.from({ length: 8 }).map((_, i) => (
              <Skeleton key={i} className="h-14" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <Empty icon={<ListMusic className="h-5 w-5" />} title="Nenhuma ligação">
            Tente ampliar o período ou limpar os filtros.
          </Empty>
        ) : (
          <>
            {/* Desktop: tabela */}
            <div className="hidden md:block">
              <table className="w-full table-fixed text-sm">
                <thead className="border-b border-line text-left text-[11px] font-medium uppercase tracking-wide text-ink-muted">
                  <tr>
                    <th className="w-14 py-3 pl-4" />
                    <th className="w-[120px] py-3">Quando</th>
                    <th className="py-3">Cliente</th>
                    <th className="hidden w-[150px] py-3 lg:table-cell">Operador</th>
                    <th className="py-3">Tabulação × monitoria</th>
                    <th className="hidden w-[110px] py-3 xl:table-cell">Desligou</th>
                    <th className="w-[80px] py-3 pr-4 text-right">Duração</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {items.map((c, i) => (
                    <Row key={c.id} c={c} items={items} active={i === cursor} onOpen={() => setOpen(c.id)} index={i} />
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile: cartões */}
            <ul className="divide-y divide-line md:hidden">
              {items.map((c, i) => (
                <motion.li
                  key={c.id}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: Math.min(i * 0.015, 0.3) }}
                  onClick={() => setOpen(c.id)}
                  className="flex items-start gap-3 p-4 active:bg-raised"
                >
                  <PlayButton call={c} queue={items} size="sm" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="truncate text-sm font-medium">{c.cliente_identificado || c.nome_esperado || "Sem nome"}</span>
                      <span className="num shrink-0 text-[11px] text-ink-muted">{fmtDateTime(c.data_ligacao)}</span>
                    </div>
                    <div className="mt-0.5 truncate text-xs text-ink-muted">
                      {c.operador_nome} · {fmtDur(c.duracao_segundos)}
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      {c.categoria && <CategoryBadge code={c.categoria} />}
                      {c.divergencia_tabulacao &&
                        (c.divergencia_gravidade ? (
                          <GravidadePill g={c.divergencia_gravidade} />
                        ) : (
                          <Pill tone="critical">
                            <AlertTriangle className="h-3 w-3" /> diverge
                          </Pill>
                        ))}
                      {c.pediu_nao_ligar && <NaoLigarPill />}
                      <StatusPill status={c.status} />
                    </div>
                  </div>
                </motion.li>
              ))}
            </ul>
          </>
        )}

        {data && data.total > 0 && (
          <footer className="flex flex-col gap-2 border-t border-line px-4 py-3">
            <Paginacao page={page} paginas={paginas} total={data.total} pageSize={PAGE_SIZE} onPage={setPage} />
            <span className="hidden text-xs text-ink-muted lg:inline">
              <kbd className="rounded border border-line px-1">j</kbd>/<kbd className="rounded border border-line px-1">k</kbd> navegar ·{" "}
              <kbd className="rounded border border-line px-1">Enter</kbd> abrir · <kbd className="rounded border border-line px-1">espaço</kbd> tocar
            </span>
          </footer>
        )}
      </Card>

      <CallDrawer id={openId} onClose={() => setOpen(null)} queue={items} />
    </div>
  );
}

function Row({ c, items, active, onOpen, index }: { c: Call; items: Call[]; active: boolean; onOpen: () => void; index: number }) {
  return (
    <motion.tr
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ delay: Math.min(index * 0.012, 0.3) }}
      onClick={onOpen}
      className={cn("group cursor-pointer transition-colors hover:bg-raised/60", active && "bg-raised/80")}
    >
      <td className="py-2.5 pl-4">
        <PlayButton call={c} queue={items} size="sm" />
      </td>
      <td className="num py-2.5 text-xs text-ink-2">{fmtDateTime(c.data_ligacao)}</td>
      <td className="py-2.5 pr-3">
        <div className="truncate font-medium text-ink">{c.cliente_identificado || c.nome_esperado || "Sem nome"}</div>
        <div className="num truncate text-xs text-ink-muted">{maskPhone(c.telefone)}</div>
      </td>
      <td className="hidden py-2.5 pr-3 lg:table-cell">
        <div className="truncate text-ink-2">{c.operador_nome}</div>
        <div className="flex items-center gap-1 truncate text-[11px] text-ink-muted">
          {c.tipo_discagem === "URA" ? <PhoneIncoming className="h-3 w-3" /> : <PhoneOutgoing className="h-3 w-3" />}
          {c.tronco ?? "—"}
        </div>
      </td>
      <td className="py-2.5 pr-3">
        <div className="flex items-center gap-2">
          {c.categoria && <CategoryBadge code={c.categoria} sub={c.subcategoria_label !== "-" ? c.subcategoria_label : null} />}
          {c.divergencia_tabulacao && <GravidadePill g={c.divergencia_gravidade} />}
          {c.pediu_nao_ligar && <NaoLigarPill />}
          <StatusPill status={c.status} />
        </div>
        <div className={cn("mt-0.5 flex items-center gap-1 truncate text-xs", c.divergencia_tabulacao ? "text-critical" : "text-ink-muted")}>
          {c.divergencia_tabulacao && <AlertTriangle className="h-3 w-3 shrink-0" />}
          <span className="truncate">Operador: {c.tabulacao_operador || "—"}</span>
        </div>
      </td>
      <td className="hidden py-2.5 text-xs text-ink-2 xl:table-cell" title={c.desligado_por ? undefined : DESLIG_AUSENTE_DICA}>{c.desligado_por ? DESLIG_LABEL[c.desligado_por] ?? c.desligado_por : "—"}</td>
      <td className="num py-2.5 pr-4 text-right text-xs text-ink-2">{fmtDur(c.duracao_segundos)}</td>
    </motion.tr>
  );
}

function StatusPill({ status }: { status: string }) {
  if (status === "avaliada") return null;
  if (status === "pendente_avaliacao")
    return (
      <Pill tone="warn">
        <Ear className="h-3 w-3" /> avaliar
      </Pill>
    );
  return <Pill tone={status === "erro" ? "critical" : "neutral"}>{STATUS_LABEL[status] ?? status}</Pill>;
}
