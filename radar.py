"""Verifica as páginas, lê novidades com IA e avisa no Telegram."""
import csv, io, json, os, re
from datetime import datetime, timezone, timedelta
from urllib.parse import urljoin
import pdfplumber, requests
from bs4 import BeautifulSoup

PALAVRAS = re.compile(r"edital|sele[cç][aã]o|seletivo|inscri|mestrado", re.I)
HEADERS = {"User-Agent": "RadarMestrado/1.0 (uso pessoal)"}


def baixar(url):
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r


def analisar_pagina(url):
    sopa = BeautifulSoup(baixar(url).content, "html.parser")
    links = {}
    for a in sopa.find_all("a", href=True):
        nome = a.get_text(" ", strip=True)
        if PALAVRAS.search(nome + " " + a["href"]):
            links[urljoin(url, a["href"])] = nome
    linhas = [l for l in sopa.get_text("\n", strip=True).splitlines() if PALAVRAS.search(l)]
    return links, "\n".join(linhas)


def ler_pdf(url):
    with pdfplumber.open(io.BytesIO(baixar(url).content)) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages[:8])


def perguntar_ia(texto):
    chave, modelo = os.getenv("GEMINI_API_KEY"), os.getenv("GEMINI_MODEL")
    if not (chave and modelo):
        return None
    pedido = (
        "Extraia do texto o edital de MESTRADO em Ciências Farmacêuticas mais recente. "
        "Responda em JSON com: inicio e fim (AAAA-MM-DD ou null), vagas (número ou null). "
        "Não invente datas.\n\n" + texto[:20000]
    )
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent",
        headers={"x-goog-api-key": chave},
        json={"contents": [{"parts": [{"text": pedido}]}],
              "generationConfig": {"responseMimeType": "application/json"}},
        timeout=90,
    )
    r.raise_for_status()
    dados = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
    return dados if isinstance(dados, dict) else None


def avisar(msg):
    token, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if token and chat:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      data={"chat_id": chat, "text": msg}, timeout=30).raise_for_status()
    else:
        print(msg)


def main():
    try:
        with open("status.json", encoding="utf-8") as f:
            status = json.load(f)
    except FileNotFoundError:
        status = {}
    agora = datetime.now(timezone(timedelta(hours=-3))).strftime("%d/%m/%Y %H:%M")

    with open("programas.csv", encoding="utf-8") as f:
        programas = list(csv.DictReader(f))

    for p in programas:
        if not p["url"]:
            continue
        item = status.get(p["universidade"], {})
        try:
            links, texto = analisar_pagina(p["url"])
            novos = [u for u in links if u not in item.get("links", [])]
            mudou = bool(novos) or texto != item.get("texto")
            if mudou or item.get("pendente"):
                pdfs = [u for u in links if ".pdf" in u.lower() and (u in novos or item.get("pendente"))]
                extra = ""
                for u in pdfs[:2]:
                    try:
                        extra += ler_pdf(u)
                    except Exception as e:
                        print("PDF não lido:", u, e)
                try:
                    info = perguntar_ia(extra + "\n" + texto)
                    if info:
                        item["edital"] = info
                    item["pendente"] = False
                except Exception as e:
                    print("IA falhou:", p["universidade"], e)
                    item["pendente"] = True
            if mudou and "links" in item:
                avisar(f"Novidade em {p['universidade']} ({p['uf']}). Confira: {p['url']}")
            item.update(links=list(links), texto=texto, erro=None, verificado=agora)
        except Exception as e:
            item["erro"] = str(e)[:200]
            print("Erro:", p["universidade"], e)
        status[p["universidade"]] = item

    with open("status.json", "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
