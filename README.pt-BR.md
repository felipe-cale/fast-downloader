# Fast Downloader (`v0.1 Beta`)

> [🇺🇸 Read in English](README.md)

Gerenciador de downloads leve com interface gráfica em Python (`tkinter` + `requests`), projetado para aproveitar o **máximo de banda disponível** usando múltiplas conexões paralelas (`HTTP Range`), com fila de downloads, caixa de detalhamento editável e pausa/retomada persistente.

## Recursos
- **Máximo de Banda (Multi-Conexão):** Divide os arquivos em até 32 conexões simultâneas (padrão: 16), com fallback automático para 1 conexão quando o servidor não suporta `Accept-Ranges`.
- **Fila de Downloads:** Adicione vários arquivos na fila, escolha quantos baixam ao mesmo tempo (`1–3`) e acompanhe progresso (`%`), tamanho (`baixado / total`), taxa (`MB/s` e `Mbps`) e **tempo restante (ETA)**.
- **Pausa e Retomada Persistente:** O progresso de cada bloco é salvo continuamente em `queue.json` junto com o arquivo `.part`, permitindo pausar, recuperar quedas de rede ou fechar e reabrir o programa sem perder o que já foi baixado.
- **Detalhamento Editável:** Clique em qualquer item da fila para visualizar e editar URL, nome do arquivo, pasta de destino e número de conexões.
- **Resolução Inteligente de Links:** Remove automaticamente wrappers de dereferrer (como `href.li/?...`) e segue redirecionamentos HTML `<meta http-equiv="Refresh">`.
- **Acesso Rápido e Remoção Segura:** Botão **Abrir Diretório** para o item selecionado e confirmação ao remover da fila com opção de enviar o arquivo para a Lixeira.

## Release Pronto (Windows)
O executável pré-compilado disponível em **[GitHub Releases](https://github.com/felipe-cale/fast-downloader/releases)** (`FastDownloader-v0.1-beta-win64.zip`) é **para Windows (64-bit)**.

1. Baixe o arquivo `FastDownloader-v0.1-beta-win64.zip` na página de Releases.
2. Extraia em qualquer pasta e execute `FastDownloader.exe`.

## Executando pelo Código-Fonte (Windows / Linux / macOS)

### Requisitos
- Python **3.10+** com `tkinter` habilitado

### Instalação e Execução
```bash
git clone https://github.com/felipe-cale/fast-downloader.git
cd fast-downloader
python -m venv .venv
```

Ative o ambiente virtual:
- **Windows (PowerShell):** `.\.venv\Scripts\Activate.ps1`
- **Linux / macOS:** `source .venv/bin/activate`

Instale as dependências e execute:
```bash
pip install -r requirements.txt
python app.py
```

## Compilando Executável (PyInstaller)

### Windows
```powershell
pyinstaller --noconfirm --onefile --windowed --name FastDownloader app.py
```
Saída: `dist/FastDownloader.exe`

### Linux
> Certifique-se de ter o `python3-tk` instalado (ex.: `sudo apt install python3-tk` no Ubuntu/Debian).
```bash
pyinstaller --noconfirm --onefile --windowed --name FastDownloader app.py
```
Saída: `dist/FastDownloader`

### macOS
> Certifique-se de que o Python possui suporte ao Tk (ex.: `brew install python-tk` ao usar Python via Homebrew).
```bash
pyinstaller --noconfirm --onefile --windowed --name FastDownloader app.py
```
Saída: `dist/FastDownloader.app` (e `dist/FastDownloader`)

---
**By Calé** | `v0.1 Beta` | [github.com/felipe-cale/fast-downloader](https://github.com/felipe-cale/fast-downloader)
