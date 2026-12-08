from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
from datetime import datetime
import fitz  # PyMuPDF
import os, io, traceback

app = Flask(__name__)

# Origens permitidas a chamar este back-end.
# Inclui o ambiente local de desenvolvimento e a URL do GitHub Pages.
CORS(app, origins=[
    "http://127.0.0.1:5500",
    "http://localhost:5500",
    "https://matheusdev521.github.io",
])

BASE = os.path.dirname(os.path.abspath(__file__))
MODELO_PDF = os.path.join(BASE, "designacao.pdf")

# Tamanho de fonte fixo dos campos de texto.
# Antes o tamanho ficava a critério do leitor de PDF, e cada um decidia diferente.
TAMANHO_FONTE = 11
TAMANHO_MINIMO = 7

CHECKBOX_MAP = {
    "900_5_CheckBox": "principal",
    "900_6_CheckBox": "salaB",
    "900_7_CheckBox": "salaC",
}


# ------------------------------------------------------------
# FUNÇÕES AUXILIARES
# ------------------------------------------------------------
def formatar_semana(semana_raw):
    """Converte AAAA-MM-DD para DD/MM/AAAA (ou devolve como veio)."""
    try:
        return datetime.strptime(semana_raw, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return semana_raw


def fonte_que_cabe(texto, largura):
    """Diminui a fonte até o texto caber na largura do campo."""
    tamanho = TAMANHO_FONTE
    while (tamanho > TAMANHO_MINIMO and
           fitz.get_text_length(texto, fontname="helv", fontsize=tamanho) > largura - 4):
        tamanho -= 0.5
    return tamanho


def preencher_pagina(page, d, semana, locais):
    """Preenche os campos de uma página do modelo com uma designação."""
    texto_map = {
        "900_1_Text_SanSerif": d.get("nome", ""),
        "900_2_Text_SanSerif": d.get("ajudante", ""),
        "900_3_Text_SanSerif": semana,
        "900_4_Text_SanSerif": f"{d.get('numero', '')}. {d.get('parte', '')}".strip(". "),
    }

    marcar = []  # retângulos das checkboxes que recebem o ✓

    for widget in page.widgets():
        nome = widget.field_name

        if nome in texto_map:
            valor = texto_map[nome]
            widget.field_value = valor
            widget.text_font = "Helv"
            widget.text_fontsize = fonte_que_cabe(valor, widget.rect.width)
            widget.update()

        elif nome in CHECKBOX_MAP:
            # A caixa fica sempre desmarcada (só o quadrado vazio);
            # o ✓ é desenhado à mão logo abaixo, no tamanho certo.
            if CHECKBOX_MAP[nome] in locais:
                marcar.append(widget.rect)
            widget.field_value = False
            widget.update()

    for r in marcar:
        desenhar_check(page, r)


def desenhar_check(page, r):
    """Desenha um ✓ proporcional dentro do retângulo da checkbox."""
    w, h = r.width, r.height
    pontos = [
        fitz.Point(r.x0 + 0.22 * w, r.y0 + 0.52 * h),  # início, à esquerda
        fitz.Point(r.x0 + 0.42 * w, r.y0 + 0.74 * h),  # ponta de baixo
        fitz.Point(r.x0 + 0.80 * w, r.y0 + 0.24 * h),  # fim, em cima à direita
    ]
    page.draw_polyline(
        pontos,
        color=(0, 0, 0),
        width=max(1, w * 0.12),
        lineCap=1,   # pontas arredondadas
        lineJoin=1,  # dobra arredondada
    )


def gerar_pdf_bytes(itens):
    """
    Recebe uma lista de (designacao, semana, locais) e devolve
    um único PDF (bytes) com uma página por designação.
    """
    saida = fitz.open()

    for d, semana, locais in itens:
        doc = fitz.open(MODELO_PDF)
        preencher_pagina(doc[0], d, semana, locais)

        # "Assa" os campos na página: o texto vira conteúdo fixo,
        # então todo leitor (celular, PC, impressora) mostra igual.
        # Também evita conflito de campos com o mesmo nome ao juntar páginas.
        doc.bake()

        saida.insert_pdf(doc)
        doc.close()

    dados = saida.tobytes(garbage=3, deflate=True)
    paginas = len(saida)
    saida.close()
    return dados, paginas


# ------------------------------------------------------------
# PNG de uma designação
# ------------------------------------------------------------
@app.route("/gerar-png", methods=["POST"])
def gerar_png():
    try:
        dados = request.get_json()

        semana     = formatar_semana(dados.get("semana", ""))
        locais     = dados.get("locais", [])
        designacao = dados.get("designacao", {})

        doc = fitz.open(MODELO_PDF)
        page = doc[0]
        preencher_pagina(page, designacao, semana, locais)

        # Renderiza direto para PNG via PyMuPDF (sem Poppler)
        mat = fitz.Matrix(300 / 72, 300 / 72)  # 300 dpi
        pix = page.get_pixmap(matrix=mat, alpha=False)

        img_buffer = io.BytesIO(pix.tobytes("png"))
        img_buffer.seek(0)
        doc.close()

        return send_file(
            img_buffer,
            mimetype="image/png",
            as_attachment=False,
            download_name="designacao.png"
        )

    except Exception as e:
        traceback.print_exc()
        return jsonify({"erro": str(e)}), 500


# ------------------------------------------------------------
# PDF de uma semana
# ------------------------------------------------------------
@app.route("/gerar-pdf", methods=["POST"])
def gerar_pdf():
    try:
        dados = request.get_json()

        semana      = formatar_semana(dados.get("semana", ""))
        locais      = dados.get("locais", [])
        designacoes = dados.get("designacoes", [])

        if not designacoes:
            return jsonify({"erro": "Nenhuma designação enviada"}), 400

        itens = [(d, semana, locais) for d in designacoes]
        pdf_bytes, _ = gerar_pdf_bytes(itens)

        nome = "designacao.pdf" if len(designacoes) == 1 else "designacoes.pdf"

        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=nome
        )

    except Exception as e:
        traceback.print_exc()
        return jsonify({"erro": str(e)}), 500


# ------------------------------------------------------------
# IMPRIMIR TODOS: um único PDF com todas as datas salvas
# ------------------------------------------------------------
@app.route("/gerar-pdf-todos", methods=["POST"])
def gerar_pdf_todos():
    try:
        dados  = request.get_json()
        blocos = dados.get("blocos", [])

        if not blocos:
            return jsonify({"erro": "Nenhum bloco enviado"}), 400

        itens = []
        # Ordena por data (formato AAAA-MM-DD ordena corretamente como texto)
        for bloco in sorted(blocos, key=lambda b: b.get("semana", "")):
            semana = formatar_semana(bloco.get("semana", ""))
            locais = bloco.get("locais", [])
            for d in bloco.get("designacoes", []):
                itens.append((d, semana, locais))

        if not itens:
            return jsonify({"erro": "Nenhuma designação para gerar"}), 400

        pdf_bytes, _ = gerar_pdf_bytes(itens)

        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name="designacoes-todas.pdf"
        )

    except Exception as e:
        traceback.print_exc()
        return jsonify({"erro": str(e)}), 500


if __name__ == "__main__":
    # Porta dinâmica: o Render injeta a variável de ambiente PORT.
    # Localmente, sem essa variável, cai no 5000 de sempre.
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)