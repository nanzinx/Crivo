"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, AudioLines, BellRing, Ear, Loader2, PhoneOff, UserRound, Voicemail } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/primitives";
import { api, type AnaliseAudio, type Call, type LadoAudio } from "@/lib/api";
import { catLabel, cn, fmtClock } from "@/lib/utils";

export type Escuta = "ambos" | "operador" | "cliente";
const COR = { operador: "var(--series-1)", cliente: "var(--series-3)", ambos: "var(--series-1)" } as const;

/** Faixas de onda dentro da linha do tempo: operador em cima, cliente embaixo (ou uma só, se mono). */
export function Ondas({
  analise,
  escuta = "ambos",
  progresso = 0,
}: {
  analise?: AnaliseAudio | null;
  escuta?: Escuta;
  progresso?: number; // 0–1: o trecho já tocado fica mais forte
}) {
  if (!analise || analise.erro) return null;
  const lados: [keyof typeof COR, LadoAudio | undefined][] = analise.separado
    ? [["operador", analise.operador], ["cliente", analise.cliente]]
    : [["ambos", analise.ambos]];
  return (
    <div className="pointer-events-none absolute inset-0 flex flex-col">
      {lados.map(([lado, l]) => (
        <div key={lado} className="relative min-h-0 flex-1">
          {l && (
            <Onda
              pontos={l.onda}
              progresso={progresso}
              // ouvindo um lado só: ele fica no azul da marca e o outro apagado
              cor={escuta === "ambos" || lado === "ambos" ? COR[lado] : escuta === lado ? "rgb(var(--brand))" : "rgb(var(--ink-muted))"}
              apagada={escuta !== "ambos" && lado !== "ambos" && escuta !== lado}
            />
          )}
          {analise.separado && (
            <span
              className={cn(
                "absolute left-1.5 top-0.5 rounded px-1 text-[9px] font-semibold uppercase tracking-wide",
                escuta === lado ? "bg-brand text-white" : "bg-surface/80 text-ink-muted",
              )}
            >
              {lado === "operador" ? "Operador" : "Cliente"}
              {escuta === lado && " · ouvindo"}
            </span>
          )}
          {lado !== "operador" &&
            analise.duracao_s &&
            l?.bips_s.map((b) => (
              <span
                key={b}
                className="absolute bottom-0 top-0 w-0.5 bg-accent"
                style={{ left: `${Math.min(100, (100 * b) / analise.duracao_s!)}%` }}
                title={`Bip aos ${fmtClock(b)}`}
              />
            ))}
        </div>
      ))}
    </div>
  );
}

function Onda({ pontos, cor, progresso, apagada }: { pontos: number[]; cor: string; progresso: number; apagada?: boolean }) {
  if (!pontos.length) return null;
  const n = pontos.length;
  const tocado = Math.round(progresso * n);
  return (
    <svg viewBox={`0 0 ${n} 100`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-hidden>
      {pontos.map((v, i) => {
        const h = Math.max(2, v * 0.9);
        const op = apagada ? 0.18 : i < tocado ? 0.95 : 0.5;
        return <rect key={i} x={i + 0.15} width={0.7} y={50 - h / 2} height={h} rx={0.3} fill={cor} opacity={op} />;
      })}
    </svg>
  );
}

/** Ouvir só um lado (estéreo separado): Web Audio separa os canais e manda o escolhido para os dois ouvidos. */
export function useEscuta(audio: RefObject<HTMLAudioElement | null>, canalOperador = 0) {
  const grafo = useRef<{ ctx: AudioContext; split: ChannelSplitterNode; merge: ChannelMergerNode; ganhos: GainNode[] } | null>(null);
  const [escuta, setEscuta] = useState<Escuta>("ambos");

  const montar = useCallback(() => {
    if (grafo.current || !audio.current) return grafo.current;
    try {
      const ctx = new AudioContext();
      const src = ctx.createMediaElementSource(audio.current);
      const split = ctx.createChannelSplitter(2);
      const merge = ctx.createChannelMerger(2);
      const ganhos = [ctx.createGain(), ctx.createGain()];
      src.connect(split);
      merge.connect(ctx.destination);
      grafo.current = { ctx, split, merge, ganhos };
    } catch {
      grafo.current = null; // navegador sem Web Audio: segue tocando normal
    }
    return grafo.current;
  }, [audio]);

  useEffect(() => {
    const g = escuta === "ambos" && !grafo.current ? null : montar();
    if (!g) return;
    const { split, merge, ganhos } = g;
    split.disconnect();
    ganhos.forEach((x) => x.disconnect());
    if (escuta === "ambos") {
      split.connect(merge, 0, 0);
      split.connect(merge, 1, 1);
      return;
    }
    const canal = escuta === "operador" ? canalOperador : 1 - canalOperador;
    const ganho = ganhos[canal];
    ganho.gain.value = escuta === "cliente" ? 2.2 : 1.4; // reforça a voz baixa do cliente
    split.connect(ganho, canal);
    ganho.connect(merge, 0, 0);
    ganho.connect(merge, 0, 1);
  }, [escuta, montar, canalOperador]);

  const retomar = () => grafo.current?.ctx.state === "suspended" && grafo.current.ctx.resume();
  return { escuta, setEscuta, retomar };
}

const ICONE: Record<string, typeof PhoneOff> = {
  muda_total: PhoneOff,
  sem_conversa: PhoneOff,
  cliente_sem_som: PhoneOff,
  cliente_calado: Ear,
  caixa_postal: Voicemail,
  bip: Voicemail,
  sem_fala: PhoneOff,
  so_cliente: UserRound,
};

/** Painel "Análise do áudio": sugestão (nunca decisão), quanto cada lado falou e o seletor de escuta. */
export function AnalisePainel({
  call,
  pronto = true,
  escuta,
  setEscuta,
  leitura,
  onUsarSugestao,
}: {
  call: Call;
  /** a gravação já chegou do Argus (a análise precisa do arquivo) */
  pronto?: boolean;
  escuta: Escuta;
  setEscuta: (e: Escuta) => void;
  leitura: boolean;
  onUsarSugestao: (categoria: string) => void;
}) {
  const qc = useQueryClient();
  const a = call.analise_audio;
  const analisar = useMutation({
    mutationFn: () => api.analisarAudio(call.id, true),
    onSuccess: (r) => qc.setQueryData(["call", call.id], r),
    onError: (e) => toast.error((e as Error).message),
  });
  // a análise roda no primeiro download; se a gravação chegou sem ela, analisa sozinha (uma vez)
  const pediu = useRef(false);
  useEffect(() => {
    if (pronto && call.tem_audio && !a && !pediu.current) {
      pediu.current = true;
      analisar.mutate();
    }
  }, [pronto, call.tem_audio, a, analisar]);
  if (!call.tem_audio) return null;
  if (!pronto && !a) {
    return (
      <p className="mt-3 rounded-xl border border-dashed border-line p-3 text-xs text-ink-muted">
        A análise do áudio aparece depois que a gravação chegar do Argus.
      </p>
    );
  }
  if (analisar.isPending && !a) {
    return (
      <p className="mt-3 flex items-center gap-2 rounded-xl border border-dashed border-line p-3 text-xs text-ink-muted">
        <Loader2 className="h-3.5 w-3.5 animate-spin" /> Analisando o áudio (fala de cada lado, bip de caixa postal)…
      </p>
    );
  }
  if (!a || a.erro) {
    return (
      <div className="mt-3 flex items-center justify-between gap-2 rounded-xl border border-dashed border-line p-3 text-xs text-ink-muted">
        <span>{a?.erro ? "Não foi possível analisar este áudio." : "Este áudio ainda não foi analisado."}</span>
        <Button size="sm" variant="soft" onClick={() => analisar.mutate()} loading={analisar.isPending}>
          <AudioLines className="h-3.5 w-3.5" /> Analisar
        </Button>
      </div>
    );
  }
  const sug = a.sugestao;
  const Icone = (sug && ICONE[sug.codigo]) || AudioLines;
  return (
    <div className="mt-3 space-y-2">
      {call.alerta_audio && (
        <p className="flex items-start gap-2 rounded-xl bg-warn/15 p-2.5 text-xs text-ink">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warn" />
          <span>{call.alerta_audio}</span>
        </p>
      )}
      {sug && (
        <div className="rounded-xl border border-line bg-raised/50 p-3 text-xs">
          <div className="mb-1 flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 font-semibold text-ink">
              <Icone className="h-3.5 w-3.5 text-brand" /> Análise do áudio
            </span>
            <span className="text-[10px] uppercase tracking-wide text-ink-muted">sugestão · a decisão é sua</span>
          </div>
          <p className="text-ink-2">{sug.texto}</p>
          {a.separado && a.operador && a.cliente && (
            <div className="mt-2 grid grid-cols-2 gap-2">
              <Lado nome="Operador" l={a.operador} cor={COR.operador} />
              <Lado nome="Cliente" l={a.cliente} cor={COR.cliente} />
            </div>
          )}
          {sug.categoria && !leitura && (
            <Button size="sm" variant="ghost" className="mt-2" onClick={() => onUsarSugestao(sug.categoria!)}>
              Usar sugestão: {catLabel(sug.categoria)}
            </Button>
          )}
        </div>
      )}
      {a.separado && (
        <div className="flex items-center gap-2 text-[11px]">
          <span className="text-ink-muted">Ouvir:</span>
          <div className="flex rounded-lg bg-raised p-0.5" role="radiogroup" aria-label="Lado da ligação">
            {(["ambos", "operador", "cliente"] as const).map((e) => (
              <button
                key={e}
                role="radio"
                aria-checked={escuta === e}
                onClick={() => setEscuta(e)}
                className={cn("rounded-md px-2 py-0.5 text-ink-muted", escuta === e && "bg-surface font-medium text-ink shadow-sm")}
              >
                {e === "ambos" ? "Os dois" : e === "operador" ? "Só operador" : "Só cliente (+volume)"}
              </button>
            ))}
          </div>
        </div>
      )}
      {!a.separado && (
        <p className="flex items-center gap-1.5 text-[11px] text-ink-muted">
          <BellRing className="h-3 w-3" /> Gravação mono: operador e cliente no mesmo canal.
        </p>
      )}
      {analisar.isPending && <Loader2 className="h-3.5 w-3.5 animate-spin text-ink-muted" />}
    </div>
  );
}

function Lado({ nome, l, cor }: { nome: string; l: LadoAudio; cor: string }) {
  return (
    <div className="rounded-lg bg-surface p-2">
      <div className="flex items-center gap-1.5 font-medium text-ink">
        <span className="h-2 w-2 rounded-full" style={{ background: cor }} /> {nome}
      </div>
      <div className="num mt-0.5 text-ink-2">
        {l.fala_s.toLocaleString("pt-BR")} s de fala
        {l.primeira_fala_s != null && ` · começa ${fmtClock(l.primeira_fala_s)}`}
      </div>
      <div className="text-[10px] text-ink-muted">
        {l.linha_aberta ? "linha aberta (som de ambiente)" : "sem som de linha"}
        {l.bips_s.length > 0 && ` · bip ${fmtClock(l.bips_s[0])}`}
      </div>
    </div>
  );
}
