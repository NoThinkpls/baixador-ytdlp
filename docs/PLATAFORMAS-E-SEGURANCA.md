# Plataformas, desempenho e segurança

[Read this guide in English](PLATFORMS-AND-SECURITY.en.md)

## Windows

O instalador é por usuário e não exige UAC. A edição portable não instala atalhos nem altera a lista de aplicativos: basta descompactar o ZIP e executar `baixador-ytdlp.exe`. Configurações, logs e binários ficam na pasta `data` ao lado do executável.

O Windows pode exibir SmartScreen enquanto o instalador não tiver assinatura digital e reputação suficientes. Cada Release inclui `SHA256SUMS.txt`; confira-o com:

```powershell
Get-FileHash .\\baixador-ytdlp-setup.exe -Algorithm SHA256
```

## macOS Apple Silicon

A compilação para macOS é arm64 e destina-se a Macs M1, M2, M3 e M4 com macOS 14 ou mais recente.

- **DMG (instalação normal):** abra o arquivo, arraste `baixador-ytdlp.app` para o atalho **Applications** e ejete o disco.
- **ZIP portable:** descompacte e abra `baixador-ytdlp.app` de qualquer pasta, sem instalar; os dados ficam dentro do próprio pacote.

Enquanto a assinatura Developer ID e a notarização não estiverem configuradas, o macOS pode pedir uma confirmação adicional em **Privacidade e Segurança**. Desde a 1.13.8 o app do Mac se atualiza sozinho: baixa o `.zip` da Release, confere o SHA-256 e a assinatura do `.app` e troca o aplicativo quando ele fecha. A interface usa a SF Pro já presente no macOS, sem incluir ou redistribuir fontes da Apple.

## Linux (Ubuntu/Debian)

A distribuição oficial inicial é x86_64 e atende Ubuntu 22.04 ou superior e Debian 12 ou superior.

- **`.deb`:** baixe o pacote e instale com `sudo apt install ./baixador-ytdlp-linux-amd64.deb`.
- **Portable:** descompacte o `.tar.gz`, entre na pasta criada e execute `./baixador-ytdlp`; os dados ficam na subpasta `data`.

Na primeira abertura, yt-dlp, FFmpeg e Deno são obtidos das fontes oficiais para `~/.local/share/BaixadorYtdlp/bin`. Ferramentas presentes no `PATH` só são usadas quando a opção avançada correspondente é ligada. A instalação de versões novas do aplicativo no Linux é manual: o app avisa quando sai uma versão e o botão **Abrir download** leva à página da Release.

O pacote é compilado no Ubuntu 22.04 e o CI recusa qualquer biblioteca que exija glibc mais nova que a do Debian 12 (2.36).

## Desempenho

Downloads dependem sobretudo da rede. Para transcrição, o aplicativo usa CUDA quando uma NVIDIA compatível está disponível e CPU/int8 como fallback. No Apple Silicon, usa **MLX Whisper** na GPU integrada; se esse backend não puder iniciar, cai automaticamente para CPU/NEON, usando somente os núcleos de desempenho que o macOS informa. O CTranslate2 não possui backend Metal/MPS para Whisper, por isso o MLX é o caminho acelerado no Mac. A conversão de vídeo pode usar NVENC ou AMD AMF no Windows e VideoToolbox no macOS quando o FFmpeg disponível oferecer suporte. No Linux, a primeira distribuição prioriza CPU/int8 e o mesmo fallback seguro.

No Windows, as bibliotecas CUDA não vêm no instalador. Se houver placa NVIDIA com driver para CUDA 12, a primeira legenda baixa cerca de 1 GB (1,5 GB em disco) dos pacotes oficiais da NVIDIA no PyPI; é uma vez só, e as atualizações do app não repetem. Se o download falhar ou for desligado em **Legendar → Baixar a aceleração para placa NVIDIA**, a legenda sai pela CPU. Quem atualiza de uma versão até a 1.18.2 continua usando as que já estavam instaladas.

O primeiro uso de cada modelo baixa os pesos para os dados locais do aplicativo; o gerenciador permite antecipar o download, acompanhar o progresso e liberar o espaço depois. Não há envio de áudio ou vídeo a um serviço remoto.

## Medidas de segurança

- Downloads HTTPS sempre validam o certificado; não existe fallback TLS inseguro.
- yt-dlp, FFmpeg e Deno só são instalados quando há um SHA-256 válido publicado pelo fornecedor. O hash verificado é guardado e conferido antes das execuções futuras.
- As DLLs CUDA são conferidas com SHA-256 fixado no código do app; a que não confere é descartada.
- Nas três plataformas o yt-dlp é a distribuição oficial em pasta (`yt-dlp_win.zip`, `yt-dlp_macos.zip`, `yt-dlp_linux.zip`): abre sem se descompactar a cada chamada e traz curl_cffi, mutagen e secretstorage. Cada arquivo da pasta tem o SHA-256 guardado; tamanho e data são conferidos a cada abertura e o hash completo a cada 24 h.
- Pesos Whisper e MLX são baixados de revisões imutáveis, nunca diretamente de uma branch mutável.
- O instalador do aplicativo é validado com SHA-256, e o `SHA256SUMS.txt` é assinado com Ed25519: o atualizador só aceita o hash se a assinatura conferir com a chave pública embutida no app. Os artefatos também recebem atestados de proveniência do GitHub Actions. A assinatura Authenticode/Developer ID ainda depende da obtenção dos certificados próprios do projeto.
- Dependências Python instaladas por locks com hashes (inclusive transitivas); SBOM CycloneDX gerado do ambiente real de cada build.
- No Windows, cada subprocesso roda num Job Object: cancelar ou fechar o app encerra a árvore inteira (yt-dlp, FFmpeg, Deno), mesmo se o app cair.
- O protocolo `baixador://` só analisa o link recebido; nenhum download começa sem confirmação.
- Subprocessos são iniciados sem shell e com configurações externas do yt-dlp ignoradas.
- Links, proxy e caminhos de cookies são redigidos antes de entrar nos logs. Cookies, histórico e configurações permanecem locais. Nunca publique `cookies.txt` ou `settings.json`. No macOS e no Linux a pasta de cookies é `0700` e o arquivo nasce `0600`.
- Em máquinas corporativas, a execução de um aplicativo que baixa binários no perfil do usuário pode ser bloqueada por políticas de segurança.

