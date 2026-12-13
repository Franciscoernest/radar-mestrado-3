# Como colocar no ar
1. Crie uma conta no GitHub e um repositório **público**. Envie todos os arquivos, inclusive a pasta `.github`.
2. No Telegram, fale com @BotFather, envie `/newbot` e guarde o token. Mande "oi" ao seu bot e abra `https://api.telegram.org/botSEU_TOKEN/getUpdates` para ver o `chat id`.
3. No Google AI Studio, crie uma chave e escolha um modelo com nível gratuito.
4. No GitHub: Settings > Secrets and variables > Actions. Cadastre GEMINI_API_KEY, GEMINI_MODEL, TELEGRAM_TOKEN e TELEGRAM_CHAT_ID.
5. Aba Actions > Verificação diária > Run workflow.
6. Em share.streamlit.io, conecte o repositório e escolha `app.py`.

Para completar a lista, edite `programas.csv`.
