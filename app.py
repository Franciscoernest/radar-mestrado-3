import json
from datetime import date, datetime
import pandas as pd
import streamlit as st
from radar import BRT, UF_REGIAO, carregar, chave, data, situacao

st.set_page_config(page_title="Radar Mestrado Farma", layout="wide")
st.title("Radar Mestrado Farma")

hoje = datetime.now(BRT).date()
try:
    with open("status.json", encoding="utf-8") as f:
        status = json.load(f)
except FileNotFoundError:
    status = {}

ORDEM = {"Aberto": 0, "Em breve": 1, "Conferir": 2, "Encerrado": 3}
linhas = []
for p in carregar():
    s = status.get(chave(p), {})
    verif, fim = data(p["verificado_em"]), data(p["fim"])
    aviso = ""
    if s.get("erro"):
        aviso = "Página com erro"
    elif s.get("mudou_em") and (not verif or verif < date.fromisoformat(s["mudou_em"])):
        aviso = "Página mudou: conferir"
    linhas.append({
        "Situação": situacao(p, hoje), "Universidade": p["universidade"], "UF": p["uf"],
        "Região": UF_REGIAO.get(p["uf"], ""),
        "Programa": p["programa"], "Área": p["area"],
        "Prazo": fim.strftime("%d/%m/%Y") if fim else "",
        "Dias p/ fechar": (fim - hoje).days if fim and fim >= hoje else None,
        "Vagas": p["vagas"],
        "Edital": p["url_edital"], "Página": p["url"], "Aviso": aviso,
        "Conferido em": verif.strftime("%d/%m/%Y") if verif else "",
        "_fim": fim or date.max,
    })

df = pd.DataFrame(linhas)
df["_o"] = df["Situação"].map(ORDEM)
df = df.sort_values(["_o", "_fim", "Universidade"])

c1, c2, c3, c4 = st.columns(4)
regioes = c1.multiselect("Região", sorted(df["Região"].unique()))
ufs = c2.multiselect("Estado", sorted(df["UF"].unique()))
areas = c3.multiselect("Área", sorted(df["Área"].unique()))
sits = c4.multiselect("Situação", list(ORDEM))
if regioes:
    df = df[df["Região"].isin(regioes)]
if ufs:
    df = df[df["UF"].isin(ufs)]
if areas:
    df = df[df["Área"].isin(areas)]
if sits:
    df = df[df["Situação"].isin(sits)]

st.metric("Inscrições abertas", int((df["Situação"] == "Aberto").sum()))
st.dataframe(
    df.drop(columns=["_o", "_fim"]), hide_index=True, use_container_width=True,
    column_config={"Edital": st.column_config.LinkColumn("Edital", display_text="abrir"),
                   "Página": st.column_config.LinkColumn("Página", display_text="abrir")},
)
st.caption("As datas vêm de conferência manual. Confirme sempre no edital oficial.")