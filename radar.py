"""Vigia as páginas oficiais, usa as datas do CSV e avisa no Telegram."""
import csv, io, json, os, re, time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin
import requests, urllib3
from bs4 import BeautifulSoup

PALAVRAS = re.compile(r"edital|sele[cç][aã]o|seletivo|inscri|mestrado", re.I)
# Alguns sites (ex.: UNIFESP) bloqueiam User-Agent de robô; usamos um de navegador comum.
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 RadarMestrado/2.1"),
    "Accept-Language": "pt-BR,pt;q=0.9",
}
BRT = timezone(timedelta(hours=-3))
TENTATIVAS, ESPERA = 3, 4
REGIOES = {
    "Norte": "AC AP AM PA RO RR TO", "Nordeste": "AL BA CE MA PB PE PI RN SE",
    "Centro-Oeste": "DF GO MT MS", "Sudeste": "ES MG RJ SP", "Sul": "PR RS SC",
}
UF_REGIAO = {uf: r for r, ufs in REGIOES.items() for uf in ufs.split()}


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
    """Baixa com tentativas. Se o certificado do site estiver quebrado (comum em
    sites .gov.br sem a cadeia completa), tenta sem verificar: só leitura pública."""
    ultimo = None
    for n in range(TENTATIVAS):
        try:
            r = requests.get(url, headers=HEADERS, timeout=(10, 40))
            r.raise_for_status()
            return r
        except requests.exceptions.SSLError as e:
            ultimo = e
            try:
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                r = requests.get(url, headers=HEADERS, timeout=(10, 40), verify=False)
                r.raise_for_status()
                return r
            except requests.RequestException as e2:
                ultimo = e2
        except requests.exceptions.HTTPError as e:
            ultimo = e
            if e.response is not None and e.response.status_code in (403, 404, 410):
                break  # insistir não adianta
        except requests.RequestException as e:
            ultimo = e
        if n < TENTATIVAS - 1:
            time.sleep(ESPERA * (n + 1))
    raise ultimo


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
    import pdfplumber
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
    i = data(p["inicio"])
    if situacao(p, hoje) == "Em breve" and (i - hoje).days <= 7:
        eventos.append((f"breve:{p['inicio']}",
                        f"Abre em {(i - hoje).days} dia(s) ({i:%d/%m/%Y}): {nome}. {link}"))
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