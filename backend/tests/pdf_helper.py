"""Gera PDFs pequenos em memória para os testes da importação de script (sem depender de reportlab)."""


def pdf_simples(paginas: list[list[tuple[str, float, bool]]]) -> bytes:
    """PDF mínimo escrito à mão: cada página é uma lista de (texto, tamanho, negrito), de cima para baixo.

    Fontes Helvetica / Helvetica-Bold em WinAnsi. Página sem linhas fica em branco (como um PDF escaneado).
    """

    def esc(t: str) -> bytes:
        return t.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")

    n = len(paginas)
    # 1 catálogo, 2 páginas, 3 e 4 fontes; depois, para cada página, o objeto da página e o do conteúdo
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(n))
    objetos: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    for i, linhas in enumerate(paginas):
        y, partes = 800.0, []
        for texto, tamanho, negrito in linhas:
            y -= tamanho * 1.6
            partes.append(f"BT /F{2 if negrito else 1} {tamanho} Tf 50 {round(y, 1)} Td (".encode() + esc(texto) + b") Tj ET")
        conteudo = b"\n".join(partes)
        objetos.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {6 + 2 * i} 0 R "
            "/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>".encode()
        )
        objetos.append(f"<< /Length {len(conteudo)} >>\nstream\n".encode() + conteudo + b"\nendstream")
    saida = bytearray(b"%PDF-1.4\n")
    offsets = []
    for num, corpo in enumerate(objetos, start=1):
        offsets.append(len(saida))
        saida += f"{num} 0 obj\n".encode() + corpo + b"\nendobj\n"
    xref = len(saida)
    saida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    for o in offsets:
        saida += f"{o:010d} 00000 n \n".encode()
    saida += f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(saida)
