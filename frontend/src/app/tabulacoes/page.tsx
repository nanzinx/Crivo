import { redirect } from "next/navigation";

/** A tela de tabulações virou uma seção da Configuração (só administradores). */
export default function TabulacoesRedirect() {
  redirect("/configuracao?aba=tabulacoes");
}
