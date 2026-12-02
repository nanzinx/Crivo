"""Utilidades de teste: arquivos de áudio, usuários/login para os testes de perfis e um Argus falso para o download."""
import threading
import time
import wave


def wav(path, segundos: float, taxa: int = 8000, canais: int = 1) -> str:
    """Grava um WAV 16 bits em silêncio com a duração pedida (para testar a leitura da duração)."""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(canais)
        w.setsampwidth(2)
        w.setframerate(taxa)
        w.writeframes(b"\x00\x00" * canais * int(taxa * segundos))
    return str(path)


SENHA = "senha-forte-1"


def criar(email, papel, senha=SENHA, nome=None, grupos: list[str] | None = None) -> int:
    """Cria o usuário (ou reaproveita o que já existe com este e-mail) e, se pedido, vincula as equipes."""
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models import Usuario
    from app.services import auth, equipes

    with SessionLocal() as db:
        u = db.scalars(select(Usuario).where(Usuario.email == auth.normalizar_email(email))).first()
        u = u or auth.criar_usuario(db, email, nome or email.split("@")[0].title(), senha, papel)
        db.flush()
        if grupos is not None:
            equipes.definir(db, u.id, grupos)
        db.commit()
        return u.id


def login(c, email, senha=SENHA):
    return c.post("/api/v1/auth/login", json={"email": email, "senha": senha})


class ArgusFalso:
    """Faz o papel de argus_client.download_gravacao: escreve o arquivo na pasta do Argus e conta as chamadas.

    `erro` vale para todas; `erros` = {id da ligação: exceção} só para algumas. `max_ativos`: downloads simultâneos."""

    def __init__(self, pasta):
        self.pasta, self.chamadas, self.atraso, self.erro, self.erros = pasta, [], 0.0, None, {}
        self.ativos = self.max_ativos = 0
        self._lock = threading.Lock()

    def __call__(self, camp, lig, pre_atendimento=False):
        with self._lock:
            self.chamadas.append(lig)
            self.ativos += 1
            self.max_ativos = max(self.max_ativos, self.ativos)
        try:
            time.sleep(self.atraso)
            if self.erro or lig in self.erros:
                raise self.erros.get(lig) or self.erro
            out = self.pasta / f"c{camp}_id{lig}.mp3"
            out.write_bytes(b"ID3" + bytes(997))
            return out
        finally:
            with self._lock:
                self.ativos -= 1
