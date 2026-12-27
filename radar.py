"""Vigia as páginas oficiais, usa as datas do CSV e avisa no Telegram."""
import csv, io, json, os, re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin
import pdfplumber, requests
from bs4 import BeautifulSoup

PALAVRAS = re.compile(r"edital|sele[cç][aã]o|seletivo|inscri|mestrado", re.I)
HEADERS = {"User-Agent": "RadarMestrado/2.0 (uso pessoal)"}
BRT = timezone(timedelta(hours=-3))


def data(texto):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime((texto or "").strip(), fmt).date()
        except ValueError:
            pass
    return None


def chave(p):
    return f"{p['universidade']} | {p['programa']}"


def carregar():
    with open("programas.csv", encoding="utf-8") as f:
        return [{k: (v or "").strip() for k, v in l.items()} for l in csv.DictReader(f)]


def situacao(p, hoje):
    i, f = data(p["inicio"]), data(p["fim"])
    if f and hoje > f:
        return "Encerrado"
    if i and f and i <= hoje <= f:
        return "Aberto"
    if i and hoje < i:
        return "Em breve"
    return "Conferir"


def validar(programas):
    avisos, vistos = [], set()
    for p in programas:
        k = chave(p)
        if k in vistos:
            avisos.append(f"Linha duplicada: {k}")
        vistos.add(k)
        for c in ("url", "url_edital"):
            if p[c] and not p[c].startswith("https://"):
                avisos.append(f"{k}: {c} sem https")
        for c in ("inicio", "fim", "verificado_em"):
            if p[c] and not data(p[c]):
                avisos.append(f"{k}: {c} com formato inválido ({p[c]})")
        i, f = data(p["inicio"]), data(p["fim"])
        if i and f and i > f:
            avisos.append(f"{k}: início depois do fim")
    return avisos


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


def sugerir_datas(texto):
    """A IA só sugere; nunca altera as datas do CSV."""
    chave_api, modelo = os.getenv("GEMINI_API_KEY"), os.getenv("GEMINI_MODEL")
    if not (chave_api and modelo):
        return None
    pedido = ("Extraia do texto o edital de MESTRADO mais recente. Responda em JSON com "
              "inicio e fim (AAAA-MM-DD ou null) e vagas (número ou null). "
              "Não invente datas.\n\n" + texto[:20000])
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent",
        headers={"x-goog-api-key": chave_api},
        json={"contents": [{"parts": [{"text": pedido}]}],
              "generationConfig": {"responseMimeType": "application/json"}},
        timeout=90)
    r.raise_for_status()
    d = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
    return d if isinstance(d, dict) else None


def avisar(msg):
    token, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if token and chat:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      data={"chat_id": chat, "text": msg}, timeout=30).raise_for_status()
    else:
        print(msg)


def avisos_de_calendario(p, item, hoje):
    """Avisa uma vez quando abre e uma vez quando faltam 7 dias ou menos."""
    nome = f"{p['universidade']} ({p['programa']})"
    f = data(p["fim"])
    link = p["url_edital"] or p["url"]
    feitos = item.setdefault("avisado", [])
    eventos = []
    if situacao(p, hoje) == "Aberto":
        vagas = f", {p['vagas']} vagas" if p["vagas"] else ""
        eventos.append((f"aberto:{p['inicio']}",
                        f"Inscrições abertas: {nome}{vagas}. Prazo até {f:%d/%m/%Y}. {link}"))
        if (f - hoje).days <= 7:
            eventos.append((f"fecha:{p['fim']}",
                            f"Faltam {(f - hoje).days} dia(s) para encerrar: {nome}. {link}"))
    for ev, msg in eventos:
        if ev not in feitos:
            avisar(msg)
            feitos.append(ev)


def vigiar(p, item, hoje):
    links, texto = analisar_pagina(p["url"])
    primeira = "links" not in item
    novos = [u for u in links if u not in item.get("links", [])]
    mudou = bool(novos) or texto != item.get("texto")
    if mudou and not primeira:
        extra = ""
        for u in [u for u in novos if ".pdf" in u.lower()][:2]:
            try:
                extra += ler_pdf(u)
            except Exception as e:
                print("PDF não lido:", u, e)
        try:
            item["sugestao"] = sugerir_datas(extra + "\n" + texto)
        except Exception as e:
            print("IA falhou:", chave(p), e)
        item["mudou_em"] = hoje.isoformat()
        avisar(f"A página mudou: {p['universidade']} ({p['programa']}). Confira: {p['url']}")
    item.update(links=list(links), texto=texto, erro=None)


def main():
    hoje = datetime.now(BRT).date()
    programas = carregar()
    for a in validar(programas):
        print("ATENÇÃO:", a)
    try:
        with open("status.json", encoding="utf-8") as f:
            status = json.load(f)
    except FileNotFoundError:
        status = {}
    for p in programas:
        item = status.setdefault(chave(p), {})
        avisos_de_calendario(p, item, hoje)
        if not p["url"]:
            continue
        try:
            vigiar(p, item, hoje)
        except Exception as e:
            item["erro"] = str(e)[:200]
            print("Erro:", chave(p), e)
        item["verificado"] = hoje.isoformat()
    with open("status.json", "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()