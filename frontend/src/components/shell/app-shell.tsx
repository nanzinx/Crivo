"use client";

import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { Bot, KeyRound, LogOut, PanelLeftClose, PanelLeftOpen, Users, Table2 } from "lucide-react";
import { useAuth } from "@/components/auth-context";
import { Activity, Bell, BellRing, ClipboardCheck, Clock, LayoutDashboard, ScrollText, ListMusic, Moon, Settings2, Sun, MonitorSmartphone } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { useEffect, useState, type ReactNode } from "react";
import { fmtData, valorContraMeta } from "@/components/eventos/timeline";
import { PlayerBar } from "@/components/player/player-bar";
import { usePlayer } from "@/components/player/player-context";
import { PAPEIS_SISTEMA } from "@/components/so-para";
import { api, operadorUrl, type Alerta, type Apontamento, type Papel } from "@/lib/api";
import { cn, fmtAgo, registrarCategorias } from "@/lib/utils";

type ItemNav = { href: string; label: string; short: string; icon: typeof LayoutDashboard; soDesktop?: boolean; papeis?: Papel[] };

/** `papeis`: só esses perfis veem o item (com o login desligado, todos). Sem `papeis`, todo mundo vê. */
const NAV: ItemNav[] = [
  { href: "/", label: "Visão geral", short: "Visão", icon: LayoutDashboard },
  { href: "/ligacoes", label: "Ligações", short: "Ligações", icon: ListMusic },
  { href: "/monitoria", label: "Monitoria", short: "Monitoria", icon: ClipboardCheck },
  { href: "/supervisao", label: "Supervisão", short: "Supervisão", icon: Users },
  { href: "/desempenho", label: "Desempenho", short: "Desempenho", icon: Table2, soDesktop: true },
  { href: "/ponto", label: "Controle de ponto", short: "Ponto", icon: Clock },
  { href: "/script", label: "Scripts", short: "Script", icon: ScrollText, soDesktop: true },
  { href: "/alertas", label: "Alertas e relatórios", short: "Alertas", icon: BellRing, papeis: PAPEIS_SISTEMA },
  { href: "/saude", label: "Saúde do sistema", short: "Saúde", icon: Activity, soDesktop: true, papeis: PAPEIS_SISTEMA },
  { href: "/configuracao", label: "Configuração", short: "Config", icon: Settings2, soDesktop: true, papeis: ["admin"] },
];

export function Logo({ className }: { className?: string }) {
  // monograma da BenConsig (o mesmo do site benconsig.com)
  // eslint-disable-next-line @next/next/no-img-element
  return <img src="/benconsig-logo.png" alt="" aria-hidden className={cn("rounded-full object-contain", className)} />;
}

/** "BenCrivo": Ben em azul-marinho, Crivo no azul da marca. */
export function Marca({ className }: { className?: string }) {
  return (
    <span className={cn("font-bold tracking-tight", className)}>
      Ben<span className="text-brand">Crivo</span>
    </span>
  );
}

function ThemeToggle({ compact }: { compact?: boolean }) {
  const { theme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  const opts = [
    { v: "light", icon: Sun, label: "Claro" },
    { v: "dark", icon: Moon, label: "Escuro" },
    { v: "system", icon: MonitorSmartphone, label: "Sistema" },
  ];
  if (compact) {
    const i = opts.findIndex((o) => o.v === theme);
    const cur = opts[i < 0 ? 2 : i];
    const Icon = cur.icon;
    return (
      <button
        onClick={() => setTheme(opts[(opts.indexOf(cur) + 1) % 3].v)}
        className="grid h-9 w-9 place-items-center rounded-xl text-ink-2 hover:bg-raised"
        aria-label={`Tema: ${cur.label}`}
      >
        {mounted && <Icon className="h-[18px] w-[18px]" />}
      </button>
    );
  }
  return (
    <div className="flex rounded-xl bg-raised p-1" role="radiogroup" aria-label="Tema">
      {opts.map(({ v, icon: Icon, label }) => (
        <button
          key={v}
          role="radio"
          aria-checked={mounted && theme === v}
          onClick={() => setTheme(v)}
          title={label}
          className={cn(
            "grid h-7 flex-1 place-items-center rounded-lg text-ink-muted transition",
            mounted && theme === v && "bg-surface text-ink shadow-sm",
          )}
        >
          <Icon className="h-4 w-4" />
        </button>
      ))}
    </div>
  );
}

function LiveBadge({ compacto }: { compacto?: boolean }) {
  const { veSistema } = useAuth();
  const { data } = useQuery({ queryKey: ["saude"], queryFn: api.saude, refetchInterval: 30_000, enabled: veSistema });
  const criticos = data?.alertas.filter((a) => a.nivel === "critico").length ?? 0;
  const atencao = data?.alertas.filter((a) => a.nivel === "atencao").length ?? 0;
  const tone = !data ? "bg-ink-muted" : criticos ? "bg-critical" : atencao ? "bg-warn" : "bg-good";
  const label = !data ? "Conectando…" : criticos ? `${criticos} crítico(s)` : atencao ? `${atencao} alerta(s)` : "Tudo certo";
  return (
    <Link
      href="/saude"
      title={label}
      className={cn("flex items-center gap-2 rounded-xl py-1.5 text-xs text-ink-2 hover:bg-raised", compacto ? "justify-center px-0" : "px-2")}
    >
      <span className="relative flex h-2.5 w-2.5">
        <span className={cn("absolute inline-flex h-full w-full animate-pulse-ring rounded-full", tone)} />
        <span className={cn("relative inline-flex h-2.5 w-2.5 rounded-full", tone)} />
      </span>
      {!compacto && label}
    </Link>
  );
}

const VISTAS = "bencrivo.notificacoes.vistas";
const VISTAS_APONT = "bencrivo.notificacoes.apontamentos.vistos";

function lerVistas(chave: string): number[] {
  try {
    const v = JSON.parse(localStorage.getItem(chave) ?? "[]");
    return Array.isArray(v) ? v.filter((x): x is number => typeof x === "number") : [];
  } catch {
    return []; // navegação privada ou valor estranho: tudo conta como novo
  }
}

/** Sino de supervisor e monitora: alertas abertos da equipe (sem os de sistema). "Visto" fica só neste navegador. */
function Notificacoes({ compacto, lateral }: { compacto?: boolean; lateral?: boolean }) {
  const { usuario } = useAuth();
  const { data } = useQuery({ queryKey: ["notificacoes"], queryFn: api.notificacoes, refetchInterval: 60_000 });
  const [aberto, setAberto] = useState(false);
  const [vistas, setVistas] = useState<number[]>([]);
  const [vistasApont, setVistasApont] = useState<number[]>([]);
  useEffect(() => {
    setVistas(lerVistas(VISTAS));
    setVistasApont(lerVistas(VISTAS_APONT));
  }, []);
  const itens = data?.itens ?? [];
  const apontamentos = data?.apontamentos ?? [];
  const novas = itens.filter((a) => !vistas.includes(a.id));
  const novosApont = apontamentos.filter((a) => !vistasApont.includes(a.id));
  const total = novas.length + novosApont.length;
  const critica = novas.some((a) => a.nivel === "critico") || novosApont.length > 0; // os apontamentos do sino são sempre críticos
  const abrir = () => {
    setAberto((v) => !v);
    if (!itens.length && !apontamentos.length) return;
    const ids = itens.map((a) => a.id); // guarda só as atuais: a lista não cresce para sempre
    const idsApont = apontamentos.map((a) => a.id);
    setVistas(ids);
    setVistasApont(idsApont);
    try {
      localStorage.setItem(VISTAS, JSON.stringify(ids));
      localStorage.setItem(VISTAS_APONT, JSON.stringify(idsApont));
    } catch {
      /* sem armazenamento: só não lembra */
    }
  };
  const rotulo = total ? `${total} notificação(ões) nova(s)` : "Notificações";
  return (
    <div className="relative">
      <button
        onClick={abrir}
        aria-expanded={aberto}
        aria-label={rotulo}
        title={rotulo}
        className={cn(
          "relative flex items-center gap-2 rounded-xl text-xs text-ink-2 transition hover:bg-raised",
          compacto ? (lateral ? "w-full justify-center py-1.5" : "h-9 w-9 justify-center") : "w-full px-2 py-1.5",
        )}
      >
        <span className="relative">
          <Bell className="h-[18px] w-[18px]" />
          {total > 0 && (
            <span
              className={cn(
                "absolute -right-1.5 -top-1.5 grid h-4 min-w-4 place-items-center rounded-full px-1 text-[9px] font-bold",
                critica ? "bg-critical text-white" : "bg-warn text-[#0b0b0b]",
              )}
            >
              {total}
            </span>
          )}
        </span>
        {!compacto && <span>{rotulo}</span>}
      </button>
      <AnimatePresence>
        {aberto && (
          <>
            <div className="fixed inset-0 z-40" onClick={() => setAberto(false)} />
            <motion.div
              initial={{ opacity: 0, y: compacto && !lateral ? -4 : 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className={cn(
                "card absolute z-50 w-80 max-w-[calc(100vw-2rem)] p-1.5 text-sm shadow-pop",
                lateral ? "bottom-0 left-12" : compacto ? "right-0 top-11" : "bottom-12 left-0",
              )}
            >
              <div className="flex items-baseline justify-between px-2.5 py-1.5">
                <span className="font-semibold">Notificações</span>
                <span className="text-[11px] text-ink-muted">
                  {usuario?.papel === "supervisor" ? "das suas equipes" : "alertas abertos"}
                </span>
              </div>
              {itens.length === 0 && apontamentos.length === 0 ? (
                <p className="px-2.5 py-4 text-center text-xs text-ink-muted">{data ? "Nenhum alerta aberto. Tudo certo." : "Carregando…"}</p>
              ) : (
                <div className="max-h-[60vh] overflow-y-auto">
                  {itens.length > 0 && (
                    <ul>
                      {itens.map((a) => (
                        <ItemNotificacao key={a.id} a={a} fechar={() => setAberto(false)} />
                      ))}
                    </ul>
                  )}
                  {apontamentos.length > 0 && (
                    <>
                      <p className="px-2.5 pb-0.5 pt-2 text-[11px] font-medium uppercase tracking-wide text-ink-muted">Apontamentos críticos · 3 dias</p>
                      <ul>
                        {apontamentos.map((e) => (
                          <ItemApontamento key={e.id} e={e} fechar={() => setAberto(false)} />
                        ))}
                      </ul>
                    </>
                  )}
                </div>
              )}
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </div>
  );
}

function ItemApontamento({ e, fechar }: { e: Apontamento; fechar: () => void }) {
  const vsMeta = valorContraMeta(e);
  return (
    <li>
      <Link href={operadorUrl(e.operador)} onClick={fechar} className="flex gap-2.5 rounded-lg px-2.5 py-2 hover:bg-raised">
        <Bot className="mt-0.5 h-3.5 w-3.5 shrink-0 text-critical" aria-hidden />
        <span className="min-w-0">
          <span className="block font-medium leading-snug">{e.titulo}</span>
          <span className="line-clamp-2 block text-xs text-ink-2">
            {e.operador}
            {vsMeta ? ` · ${vsMeta}` : ""}
          </span>
          <span className="block text-[11px] text-ink-muted">
            {e.grupo ? `${e.grupo} · ` : ""}
            {fmtData(e.data)}
          </span>
        </span>
      </Link>
    </li>
  );
}

function ItemNotificacao({ a, fechar }: { a: Alerta; fechar: () => void }) {
  const corpo = (
    <>
      <span className={cn("mt-1.5 h-2 w-2 shrink-0 rounded-full", a.nivel === "critico" ? "bg-critical" : "bg-warn")} aria-hidden />
      <span className="min-w-0">
        <span className="block font-medium leading-snug">{a.titulo}</span>
        <span className="line-clamp-2 block text-xs text-ink-2">{a.mensagem}</span>
        <span className="block text-[11px] text-ink-muted">
          {a.grupo ? `${a.grupo} · ` : ""}
          {fmtAgo(a.aberto_em)}
        </span>
      </span>
    </>
  );
  const cls = "flex gap-2.5 rounded-lg px-2.5 py-2";
  return (
    <li>
      {a.link ? (
        <Link href={a.link} onClick={fechar} className={cn(cls, "hover:bg-raised")}>
          {corpo}
        </Link>
      ) : (
        <div className={cls}>{corpo}</div>
      )}
    </li>
  );
}

/** Portaria: sem sessão (com o login ligado), manda para /login; a tela de login não tem menu. */
export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { carregando, estado, usuario } = useAuth();
  const naLogin = pathname.startsWith("/login");
  const barrado = !carregando && !!estado?.auth_ativo && !usuario;
  // resultados criados pelo admin (a partir de "Outros") valem em todas as telas
  const { data: tax } = useQuery({ queryKey: ["taxonomy"], queryFn: api.taxonomy, staleTime: 5 * 60_000, enabled: !barrado && !naLogin });
  if (tax) registrarCategorias(tax);
  useEffect(() => {
    if (barrado && !naLogin) router.replace(`/login?voltar=${encodeURIComponent(window.location.pathname + window.location.search)}`);
  }, [barrado, naLogin, router]);

  if (naLogin) return <>{children}</>;
  if (carregando || barrado) {
    return (
      <div className="grid min-h-dvh place-items-center">
        <Logo className="h-10 w-10 animate-pulse" />
      </div>
    );
  }
  return <Chrome>{children}</Chrome>;
}

function UserMenu({ compacto, lateral }: { compacto?: boolean; lateral?: boolean }) {
  const { usuario, estado, admin, sair } = useAuth();
  const [aberto, setAberto] = useState(false);
  const nome = usuario?.nome ?? "Acesso local";
  const iniciais = nome.split(/\s+/).slice(0, 2).map((p) => p[0]?.toUpperCase()).join("");
  return (
    <div className="relative">
      <button
        onClick={() => setAberto((v) => !v)}
        aria-expanded={aberto}
        aria-label="Menu da conta"
        className={cn("flex w-full items-center gap-2.5 rounded-xl text-left transition hover:bg-raised", compacto ? "p-1" : "px-2 py-1.5")}
      >
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-brand-soft text-[11px] font-bold text-brand-ink">{iniciais}</span>
        {!compacto && (
          <span className="min-w-0 leading-tight">
            <span className="block truncate text-sm font-medium">{nome}</span>
            <span className="block truncate text-[11px] text-ink-muted">{usuario?.papel_label ?? (estado?.auth_ativo === false ? "Login desligado" : "")}</span>
          </span>
        )}
      </button>
      <AnimatePresence>
        {aberto && (
          <>
            <div className="fixed inset-0 z-40" onClick={() => setAberto(false)} />
            <motion.div
              initial={{ opacity: 0, y: compacto ? -4 : 4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className={cn(
                "card absolute z-50 w-56 p-1.5 text-sm shadow-pop",
                lateral ? "bottom-0 left-12" : compacto ? "right-0 top-11" : "bottom-12 left-0",
              )}
              onClick={() => setAberto(false)}
            >
              {usuario && <div className="truncate px-2.5 py-1.5 text-xs text-ink-muted">{usuario.email}</div>}
              {usuario && (
                <Link href="/conta" className="flex items-center gap-2 rounded-lg px-2.5 py-2 hover:bg-raised">
                  <KeyRound className="h-4 w-4 text-ink-muted" /> Trocar senha
                </Link>
              )}
              {admin && usuario && (
                <Link href="/usuarios" className="flex items-center gap-2 rounded-lg px-2.5 py-2 hover:bg-raised">
                  <Users className="h-4 w-4 text-ink-muted" /> Usuários
                </Link>
              )}
              {usuario ? (
                <button onClick={() => sair()} className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-critical hover:bg-critical/10">
                  <LogOut className="h-4 w-4" /> Sair
                </button>
              ) : (
                <p className="px-2.5 py-2 text-xs text-ink-muted">Login desligado (AUTH_ATIVO=false). Use só em desenvolvimento.</p>
              )}
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </div>
  );
}

function Chrome({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { current } = usePlayer();
  const { estado, usuario, veSistema } = useAuth();
  const semLogin = estado ? !estado.auth_ativo : false;
  const nav = NAV.filter((n) => !n.papeis || semLogin || (!!usuario && n.papeis.includes(usuario.papel)));
  const navMobile = nav.filter((n) => !n.soDesktop);
  // só administrador e leitura acessam saúde e alertas: para os demais, nem pergunta (evita 403 a cada intervalo)
  const { data: al } = useQuery({ queryKey: ["alertas"], queryFn: api.alertas, refetchInterval: 60_000, enabled: veSistema });
  const abertos = al?.abertos.length ?? 0;
  const criticos = al?.abertos.some((a) => a.nivel === "critico") ?? false;
  const isActive = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));
  const [recolhido, setRecolhido] = useState(false);
  useEffect(() => {
    try {
      setRecolhido(localStorage.getItem("bencrivo.menu") === "recolhido");
    } catch {
      /* navegação privada: começa aberto */
    }
  }, []);
  useEffect(() => {
    // a largura do menu é usada pelo conteúdo, pelo player e pela barra da avaliação
    document.documentElement.style.setProperty("--lateral", recolhido ? "4.5rem" : "15rem");
  }, [recolhido]);
  const alternarMenu = () =>
    setRecolhido((r) => {
      try {
        localStorage.setItem("bencrivo.menu", r ? "aberto" : "recolhido");
      } catch {
        /* sem armazenamento: só não lembra */
      }
      return !r;
    });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable)) return;
      if (e.key === "[" && !e.ctrlKey && !e.metaKey && !e.altKey) alternarMenu();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <div className="min-h-dvh">
      {/* Sidebar (desktop) */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-30 hidden flex-col border-r border-line bg-surface/80 py-4 backdrop-blur transition-[width] duration-200 lg:flex",
          recolhido ? "w-[4.5rem] px-2" : "w-60 px-3",
        )}
      >
        <span className="absolute inset-x-0 top-0 h-1 bg-accent" aria-hidden />
        <Link href="/" className={cn("mb-6 flex items-center gap-2.5", recolhido ? "justify-center" : "px-2")} title="BenCrivo">
          <Logo className="h-8 w-8 shrink-0" />
          {!recolhido && (
            <div className="min-w-0 leading-tight">
              <Marca className="block text-[16px]" />
              <div className="truncate text-[11px] text-ink-muted">Monitoria de qualidade · BenConsig</div>
            </div>
          )}
        </Link>
        <nav className="flex flex-col gap-0.5">
          {nav.map(({ href, label, icon: Icon }) => (
            <Link
              key={href}
              href={href}
              title={recolhido ? label : undefined}
              aria-label={recolhido ? label : undefined}
              className={cn(
                "relative flex items-center gap-3 rounded-xl py-2 text-sm font-medium text-ink-2 transition hover:text-ink",
                recolhido ? "justify-center px-0" : "px-3",
                isActive(href) && "text-ink",
              )}
            >
              {isActive(href) && (
                <motion.span layoutId="nav-active" className="absolute inset-0 rounded-xl bg-raised" transition={{ type: "spring", stiffness: 500, damping: 40 }}>
                  <span className="absolute inset-y-2 left-0 w-1 rounded-r-full bg-accent" />
                </motion.span>
              )}
              <Icon className={cn("relative h-[18px] w-[18px]", isActive(href) && "text-brand")} />
              {!recolhido && <span className="relative">{label}</span>}
              {href === "/alertas" && abertos > 0 && (
                <span
                  className={cn(
                    "grid h-5 min-w-5 place-items-center rounded-full px-1.5 text-[10px] font-bold",
                    recolhido ? "absolute -right-0.5 -top-0.5 h-4 min-w-4 px-1 text-[9px]" : "relative ml-auto",
                    criticos ? "bg-critical text-white" : "bg-warn text-[#0b0b0b]",
                  )}
                  title={`${abertos} alerta(s) aberto(s)`}
                >
                  {abertos}
                </span>
              )}
            </Link>
          ))}
        </nav>
        <div className="mt-auto space-y-3">
          <button
            onClick={alternarMenu}
            title={recolhido ? "Expandir o menu ( [ )" : "Recolher o menu ( [ )"}
            aria-label={recolhido ? "Expandir o menu" : "Recolher o menu"}
            aria-expanded={!recolhido}
            className={cn(
              "flex w-full items-center gap-2 rounded-xl py-1.5 text-xs text-ink-muted transition hover:bg-raised hover:text-ink",
              recolhido ? "justify-center px-0" : "px-2",
            )}
          >
            {recolhido ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
            {!recolhido && "Recolher menu"}
          </button>
          <UserMenu compacto={recolhido} lateral={recolhido} />
          {veSistema ? <LiveBadge compacto={recolhido} /> : <Notificacoes compacto={recolhido} lateral={recolhido} />}
          <ThemeToggle compact={recolhido} />
        </div>
      </aside>

      {/* Topbar (mobile/tablet) */}
      <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-line bg-surface/85 px-4 backdrop-blur lg:hidden">
        <Link href="/" className="flex items-center gap-2">
          <Logo className="h-7 w-7" />
          <Marca />
        </Link>
        <div className="flex items-center gap-1">
          {veSistema ? <LiveBadge /> : <Notificacoes compacto />}
          <ThemeToggle compact />
          <UserMenu compacto />
        </div>
      </header>

      <main className={cn("transition-[padding] duration-200 lg:pl-[var(--lateral,15rem)]", current ? "pb-40 lg:pb-28" : "pb-24 lg:pb-10")}>
        <AnimatePresence mode="wait">
          <motion.div
            key={pathname}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="mx-auto w-full max-w-[1440px] px-4 py-5 sm:px-6 lg:px-8 lg:py-8"
          >
            {children}
          </motion.div>
        </AnimatePresence>
      </main>

      <PlayerBar />

      {/* Bottom nav (mobile/tablet) */}
      <nav
        className="fixed inset-x-0 bottom-0 z-40 grid border-t border-line bg-surface/90 pb-[env(safe-area-inset-bottom)] backdrop-blur lg:hidden"
        style={{ gridTemplateColumns: `repeat(${navMobile.length}, minmax(0, 1fr))` }}
      >
        {navMobile.map(({ href, short, icon: Icon }) => (
          <Link
            key={href}
            href={href}
            className={cn(
              "flex flex-col items-center gap-0.5 py-2 text-[11px] font-medium text-ink-muted transition",
              isActive(href) && "text-ink",
            )}
          >
            <span className="relative">
              <Icon className={cn("h-5 w-5", isActive(href) && "text-brand")} />
              {href === "/alertas" && abertos > 0 && (
                <span className={cn("absolute -right-1 -top-0.5 h-2 w-2 rounded-full", criticos ? "bg-critical" : "bg-warn")} />
              )}
            </span>
            {short}
          </Link>
        ))}
      </nav>
    </div>
  );
}
