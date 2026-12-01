"""Utilidades de teste: arquivos de áudio e usuários/login para os testes de perfis."""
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
