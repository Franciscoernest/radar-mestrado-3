import json
from datetime import date, datetime, timedelta, timezone
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Radar Mestrado Farma", layout="wide")
st.title("Radar Mestrado Farma")

programas = pd.read_csv("programas.csv").fillna("")
try:
    with open("status.json", encoding="utf-8") as f:
        status = json.load(f)
except FileNotFoundError:
    status = {}
hoje = datetime.now(timezone(timedelta(hours=-3))).date()


def situacao(p):
    s = status.get(p.universidade, {})
    if not p.url:
        return "Falta cadastrar o link", None
    if s.get("erro"):
        return "Página com erro", None
    e = s.get("edital") or {}
    try:
        inicio, fim = date.fromisoformat(e["inicio"]), date.fromisoformat(e["fim"])
    except (KeyError, TypeError, ValueError):
        return "Conferir no site", None
    if inicio <= hoje <= fim:
        return "Aberto", fim
    return ("Em breve" if hoje < inicio else "Encerrado"), fim


res = [situacao(p) for p in programas.itertuples()]
programas["situacao"] = [r[0] for r in res]
programas["prazo"] = [r[1].strftime("%d/%m/%Y") if r[1] else "" for r in res]

c1, c2 = st.columns(2)
ufs = c1.multiselect("Estado", sorted(programas.uf.unique()))
sit = c2.multiselect("Situação", sorted(programas.situacao.unique()))
tabela = programas
if ufs:
    tabela = tabela[tabela.uf.isin(ufs)]
if sit:
    tabela = tabela[tabela.situacao.isin(sit)]

st.metric("Inscrições abertas", int((tabela.situacao == "Aberto").sum()))
st.dataframe(
    tabela[["universidade", "uf", "programa", "situacao", "prazo", "url"]],
    hide_index=True, use_container_width=True,
    column_config={"url": st.column_config.LinkColumn("Página oficial")},
)
st.caption("Datas lidas por IA podem estar erradas. Confirme sempre no edital.")
