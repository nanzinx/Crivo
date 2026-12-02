"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type AudioInfo, type MotivoAudio } from "@/lib/api";

const INTERVALO_MS = 1500;

/**
 * Estado da gravação de uma ligação. As gravações são baixadas do Argus sob demanda: com `preparar`, a consulta já
 * pede o download (ouvir, avaliar). Enquanto baixa, consulta a cada 1,5 s; quando fica pronta, recarrega a ligação
 * (a análise do áudio e a duração chegam junto com o primeiro download).
 */
export function useAudio(callId: number | null | undefined, opts: { preparar?: boolean; motivo?: MotivoAudio; ativo?: boolean } = {}) {
  const qc = useQueryClient();
  const preparar = opts.preparar ?? false;
  const motivo = opts.motivo ?? "ouvir";
  const insistir = useRef(false);
  const q = useQuery<AudioInfo>({
    queryKey: ["audio", callId, preparar, motivo],
    queryFn: () => {
      const tentar_de_novo = insistir.current;
      insistir.current = false;
      return api.audioEstado(callId!, { preparar, motivo, tentar_de_novo });
    },
    enabled: !!callId && (opts.ativo ?? true),
    refetchInterval: (query) => (query.state.data?.estado === "baixando" ? INTERVALO_MS : false),
    refetchOnWindowFocus: false,
    staleTime: 0,
    retry: 1,
  });

  const tentarDeNovo = useCallback(() => {
    insistir.current = true;
    void q.refetch();
  }, [q]);

  const estado = q.data?.estado;
  const antes = useRef(estado);
  useEffect(() => {
    if (!callId || !estado || antes.current === estado) return;
    // terminou de baixar: a ligação ganhou o caminho, a duração e a análise do áudio
    if (antes.current === "baixando") void qc.invalidateQueries({ queryKey: ["call", callId] });
    // outras telas olhando a mesma gravação (detalhe da ligação, player) veem a mudança
    void qc.invalidateQueries({
      predicate: (o) => o.queryKey[0] === "audio" && o.queryKey[1] === callId && (o.queryKey[2] !== preparar || o.queryKey[3] !== motivo),
    });
    antes.current = estado;
  }, [estado, callId, preparar, motivo, qc]);

  const segundos = useCronometro(estado === "baixando", q.data?.baixando_ha_s ?? 0);
  return {
    info: q.data,
    estado,
    pronto: !!q.data?.pronto,
    baixando: estado === "baixando",
    falhou: estado === "falhou" || estado === "indisponivel",
    erroConsulta: q.error as Error | null,
    carregando: q.isLoading,
    segundos,
    tentarDeNovo,
    atualizar: q.refetch,
  };
}

/** Segundos desde que o download começou, contando sozinho entre uma consulta e outra. */
export function useCronometro(ativo: boolean, inicial: number) {
  const [s, setS] = useState(inicial);
  useEffect(() => setS(inicial), [inicial]);
  useEffect(() => {
    if (!ativo) return;
    const t = setInterval(() => setS((v) => v + 1), 1000);
    return () => clearInterval(t);
  }, [ativo]);
  return ativo ? s : 0;
}
