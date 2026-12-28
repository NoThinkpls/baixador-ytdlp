<div align="center">

<img src="assets/icon.png" alt="Baixador YT-DLP" width="112" height="112">

# Baixador YT-DLP

**Baixe, transcreva, edite e publique: do link ao vídeo pronto, tudo local e com aceleração por GPU.**

Interface moderna para o [yt-dlp](https://github.com/yt-dlp/yt-dlp), com transcrição por Whisper
um editor com player e ferramentas de vídeo. Grátis, de código aberto e sem enviar nada para a nuvem.

[![Versão](https://img.shields.io/github/v/release/NoThinkpls/baixador-ytdlp?display_name=tag&label=vers%C3%A3o&color=5865F2)](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest)
[![Último commit](https://img.shields.io/github/last-commit/NoThinkpls/baixador-ytdlp?label=%C3%BAltimo%20commit&color=3BA55D)](https://github.com/NoThinkpls/baixador-ytdlp/commits/main)
[![Build](https://img.shields.io/github/actions/workflow/status/NoThinkpls/baixador-ytdlp/build.yml?branch=main&label=build)](https://github.com/NoThinkpls/baixador-ytdlp/actions)
[![Plataformas](https://img.shields.io/badge/plataformas-Windows%20%7C%20macOS%20%7C%20Linux-0078D4)](#-download)
[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-lightgrey)](LICENSE)

[**Download**](#-download) ·
[Recursos](#-recursos) ·
[Sites suportados](#-sites-suportados) ·
[Guia de uso](docs/GUIA-DE-USO.md) ·
[Changelog](CHANGELOG.md) ·
[English](README.en.md)

<br>

<img src="docs/images/baixar-dark.png" alt="Página Baixar do Baixador YT-DLP" width="860">

</div>

## ✨ Por que usar

- **Rápido de verdade.** Downloads com fragmentos em paralelo; trechos de vídeos longos do YouTube usam o formato HLS e são baixados em partes paralelas, emendadas sem recodificar: ~25× o tempo real na média medida (30 min de uma live em 1080p em ~75 s).
- **Tudo no seu computador.** Transcrição, conversão e cortes rodam localmente. Nenhum áudio ou vídeo sai da sua máquina.
- **Do link ao vídeo pronto.** Baixe uma live, clique em **Editar** no Histórico, tire o que sobra, acerte o som e salve, vendo e ouvindo o resultado antes de exportar.
- **Usa a sua GPU.** NVIDIA (NVENC e CUDA), AMD (AMF e VAAPI), Intel (Quick Sync) e Apple Silicon (VideoToolbox e MLX), com retorno automático para a CPU se a GPU recusar a mídia.
- **Seguro por padrão.** yt-dlp, FFmpeg e Deno vêm das fontes oficiais com SHA-256 conferido; a validação de certificado TLS nunca é desligada.
- **Bonito e leve de usar.** Tema claro e escuro, português e inglês, fila persistente e avisos que não atrapalham.

## 📥 Download

| Seu sistema | Como usar | Download |
| --- | --- | --- |
| Windows 10/11 | Instalação normal, com atalho e atualização pelo app | [Baixar instalador](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-setup.exe) |
| Windows 10/11 | Sem instalar: dados e binários ficam na pasta extraída | [Baixar versão portable](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-portable-windows.zip) |
| Mac com M1, M2, M3 ou M4 | Abra o DMG e arraste para Aplicativos | [Baixar instalador para macOS](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-macos-arm64.dmg) |
| Mac com M1, M2, M3 ou M4 | Sem instalar: descompacte e abra o app | [Baixar versão portable para macOS](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-macos-arm64.zip) |
| Ubuntu 22.04+ / Debian 12+ (x86_64) | Instalação integrada ao sistema | [Baixar pacote `.deb`](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-linux-amd64.deb) |
| Linux x86_64 | Sem instalar: dados e binários ficam na pasta extraída | [Baixar versão portable](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-portable-linux-x86_64.tar.gz) |

> Os links usam os aliases estáveis da Release mais recente; a automação só cria ou atualiza a Release depois de validar todos os pacotes. Se a versão acabou de sair, aguarde a etapa **Publicar release** no [GitHub Actions](../../actions).

> **Nota:** os artefatos distribuídos atualmente não possuem certificado de assinatura de código. Por isso, Windows, macOS ou ferramentas de segurança podem exibir um aviso de aplicativo/desenvolvedor não reconhecido. Os arquivos oficiais do projeto são os publicados diretamente na seção [Releases](../../releases).

**Primeira abertura:** o app baixa yt-dlp, FFmpeg e Deno das fontes oficiais. Depois disso, cada componente só é baixado de novo quando existe versão nova (o FFmpeg, por exemplo, só quando sai um ramo estável mais recente).

## 🌐 Sites suportados

O Baixador usa o yt-dlp, que tem extrator para **mais de mil sites**. Os principais:

| Site | O que dá para baixar | Precisa de login? |
| --- | --- | --- |
| YouTube | Vídeos, Shorts, lives, playlists, canais, trechos e legendas | Só para conteúdo restrito (idade, membros, privado) |
| Instagram | Reels, posts e vídeos | Stories e perfis privados exigem |
| TikTok | Vídeos (inclusive links curtos `vm.tiktok.com`) | Não |
| X (Twitter) | Vídeos e GIFs de posts | Vídeos sensíveis ou de contas protegidas exigem |
| Facebook | Vídeos e Reels públicos | Grupos e páginas privadas exigem |
| Twitch | VODs e clipes | Conteúdo para assinantes exige |
| Kick | VODs e clipes | Não |
| Vimeo | Vídeos | Vídeos com senha ou restritos exigem |
| Reddit | Vídeos de posts | Às vezes (o Reddit bloqueia muitos IPs sem login) |
| SoundCloud | Faixas e playlists (áudio) | Não |
| Dailymotion | Vídeos | Não |
| Bilibili | Vídeos | Acima de 480p exige |
| Pinterest | Vídeos de pins | Não |
| Threads e Bluesky | Vídeos de posts | Às vezes (Threads) |
| LinkedIn | Vídeos de posts | Sempre |

A lista completa está na [documentação oficial de sites suportados do yt-dlp](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).

> Os sites mudam com frequência: um extrator pode quebrar até o yt-dlp ser atualizado (o app atualiza o yt-dlp sozinho, e o canal *nightly* nas Configurações traz correções antes). Quando um site pede login, o app avisa e aceita um `cookies.txt` ou os cookies do Firefox. Baixe apenas conteúdo que você tem direito de baixar e respeite os termos de cada site.

## 🚀 Recursos

### Download

- Vídeo, áudio, playlists e **trechos** com escolha de qualidade e formato. O trecho não é recodificado; o início pode variar até o quadro-chave mais próximo.
  Quando o vídeo não cabe no contêiner escolhido, ele é salvo em MKV, sem recodificar, em vez de falhar: em MP4, o vídeo que o site só oferece como um arquivo WebM único; em WebM, o vídeo em H.264. Numa playlist com itens privados ou removidos, os demais são baixados e a fila mostra um aviso, não um erro.
- Análise prévia com miniatura, nome final estimado, tamanhos, codecs, idiomas de áudio e legendas manuais/automáticas.
- **Nome personalizado**: defina o nome do arquivo antes de baixar; vazio, vale o modelo das Configurações.
- Vários links de uma vez, envio direto do navegador pelo protocolo `baixador://` e escolha dos itens de uma playlist.
- Fila persistente com **pausar e retomar**, retomada de arquivos parciais e novas tentativas automáticas.
- Capa, metadados e capítulos também em áudio (capa em MP3, M4A, Opus, FLAC, MP4 e MKV; WAV e WebM não guardam capa); organização de músicas por canal/artista.
- Canal *nightly* do yt-dlp opcional, para correções de sites antes da versão estável.
- Além do YouTube: Instagram, X, TikTok, Facebook, Reddit, Vimeo, Twitch, SoundCloud e [outros sites que o yt-dlp cobre](#-sites-suportados), com avisos de erro que citam o site certo. Stories do Instagram e conteúdo restrito pedem login: o aviso aparece na hora e um único `cookies.txt` (ou o Firefox) serve para todos os sites; importar um depois do outro mantém ambos.

### Legendas e transcrição

- Whisper local até o **Large v3 Turbo**, tradução para inglês e vocabulário de contexto.
- Saídas SRT, VTT, ASS, karaoke, TXT e JSON, para um ou vários arquivos e pastas de uma vez.
- Pontuação mais natural: o ponto que o Whisper coloca no meio da fala vira vírgula; o ponto fica onde a fala termina.
- Fluxo **Baixar e legendar**: ao terminar o download, o arquivo entra na fila do Whisper e pode receber a legenda como faixa, sem recodificar.
- CUDA nas placas NVIDIA (no Windows, a primeira legenda baixa cerca de 1 GB de bibliotecas da NVIDIA, uma vez só); **MLX** na GPU do Apple Silicon; CPU otimizada nas demais.
- Barra com o avanço real da transcrição, posição no áudio e tempo restante estimado; pausar e cancelar valem no meio do arquivo.

<div align="center">
<img src="docs/images/legendar-dark.png" alt="Página Legendar" width="720">
</div>

### Ferramentas de vídeo

- 16 ferramentas em cinco grupos: recortar, **ajustar velocidade**, girar/espelhar e criar versão vertical (Shorts/Reels); extrair áudio (MP3, M4A, Opus, FLAC, WAV), **nivelar volume** e remover áudio; **converter formato**, trocar contêiner sem perda, reduzir tamanho e **caber num limite** (Discord, WhatsApp, e-mail); **criar GIF** e **capturar imagem**; adicionar e **extrair legendas** e **limpar metadados** (GPS, título, câmera).
- **Converter formato** aceita vídeo, áudio, imagem, legenda e documento e só oferece o que faz sentido para o arquivo escolhido: vídeo vira MP4, MKV, MOV (H.264), WebM (VP9), AVI (Xvid) ou só o áudio; áudio vira MP3, M4A, Opus, OGG, FLAC, WAV ou AIFF; imagem vira PNG, JPG, WebP, BMP, TIFF ou PDF; legenda vira SRT, ASS ou VTT; documento (Word DOCX, ODT, TXT, Markdown, HTML) vira PDF, DOCX, HTML, TXT ou Markdown, com o Qt que já vem no app (sem Word, LibreOffice ou internet). Limitações: GIF animado e WebP animado não entram como imagem (use o GIF como vídeo), JPG e BMP perdem a transparência, ASS para SRT/VTT perde cores e posições, e documentos mantêm texto, títulos, negrito, itálico, listas e tabelas simples (sem cabeçalho/rodapé, colunas, fontes ou imagens do Word). PDF não é aceito como origem.
- **Reduzir tamanho** deixa escolher o codec de vídeo (H.264 ou H.265 na CPU ou na GPU, AV1 na GPU e VP9 na CPU), o método (um tamanho final em porcentagem do original, de 1 a 100%, ou um nível de qualidade) e o formato final: MP4, MKV, WebM, MOV ou só o áudio (MP3, M4A, Opus). Combinações que o contêiner não aceita ficam desligadas: WebM só leva VP9 ou AV1 (com Opus) e MOV não leva AV1. As opções de GPU só ficam ativas quando o app detecta um encoder compatível (NVENC, AMF, Quick Sync, VAAPI ou VideoToolbox; AV1 exige uma GPU que codifique AV1, como as RTX 40), e se a GPU recusar o vídeo a compressão continua na CPU (AV1 cai no SVT-AV1). A opção **Compatível com aparelhos antigos** usa H.264 perfil Main, até 1080p e som estéreo. O tamanho em porcentagem é uma meta de uma passada só: o resultado costuma ficar perto, não exatamente no valor.
- Segurança: o FFmpeg recebe sempre caminhos absolutos (um nome como `-y.mp4` nunca vira opção) e as entradas só podem abrir arquivos locais (`-protocol_whitelist file`), então uma playlist ou arquivo malicioso não consegue buscar endereços na rede. Documentos: XML com DTD/entidades é recusado, há teto de tamanho contra ZIP bomb e um HTML/Markdown só carrega imagens da própria pasta (não copia arquivos do computador para o PDF).
- Conversão por **NVENC, AMF ou VideoToolbox** quando disponível, com retorno para a CPU se a GPU falhar. O arquivo original nunca é alterado.

<div align="center">
<img src="docs/images/ferramentas-light.png" alt="Página Ferramentas (tema claro)" width="720">
</div>

### Editar vídeo

<div align="center">
<img src="docs/images/editar-dark.png" alt="Página Editar vídeo, com player, medidor de volume e linha do tempo" width="860">
</div>

- Para transformar uma live, aula ou palestra longa no vídeo que vai ser publicado: marque o **começo** e o **fim**, **tire trechos do meio** (até 40) e salve. Tudo sai num arquivo só, na resolução do original, que nunca é alterado.
- **Linha do tempo** com o volume do vídeo (dá para ver onde a música termina e a fala começa) e o quadro no ponto do cursor. As marcas podem ser arrastadas, postas no cursor ou digitadas em `hh:mm:ss`.
- **Som**: nivelar em -14 (YouTube), -16 ou -23 LUFS, medindo só o que fica no vídeo, e compressor leve, médio, forte ou personalizado (limiar, proporção, ataque e liberação) para aproximar a voz baixa da alta. O **volume à mão** (-24 a +24 dB) soma por cima, e um limitador segura os picos. **Fade in** e **fade out** de imagem e som, e emenda em corte seco ou com uma escurecida rápida.
- **Player na página**: toca o vídeo já com os cortes, fades, volume e compressor escolhidos, com **medidores em dB** do original e dos canais esquerdo e direito. O volume e o limiar do compressor se arrastam no próprio medidor. O player muda de tamanho pelo canto e abre em tela cheia. Uma chave compara com o original e **Conferir cortes** toca cada emenda. A linha do tempo mostra miniaturas, a onda original e a ajustada e os fades.
- H.264, H.265 ou AV1 em MP4, MKV ou MOV (MOV sem AV1), por NVENC, AMF, Quick Sync, VAAPI ou VideoToolbox quando houver, com a CPU de reserva. Ou **só o áudio**, em MP3, M4A, Opus, FLAC ou WAV, com os mesmos cortes e ajustes.
- O vídeo baixado abre direto na edição pelo botão **Editar** da Fila e do Histórico (cortes e resultados das Ferramentas também têm o botão no Histórico), e o resultado pode seguir para a legenda com um clique.
- Limitações: aceita arquivos do computador (baixe o link antes); a imagem do player é reduzida (de 640×360 a 1280×720, conforme o tamanho dele) e o volume dele é calculado antes por amostra, então pode variar um pouco do arquivo final; o vídeo é sempre recodificado; só a primeira faixa de áudio é usada.

### Cortes verticais

- Escolha um vídeo local ou cole um link do YouTube e informe um ou vários intervalos (início, fim e título). Cada intervalo vira um MP4 **1080x1920** separado; de um link, só os trechos escolhidos são baixados.
- **Remoção de pausas**: o Whisper marca o tempo de cada palavra e os silêncios acima do limite escolhido (0,4 s a 1,2 s) saem do vídeo. Como o Whisper marca o fim da palavra cedo, a emenda só acontece depois que o volume da voz realmente cai (até 0,7 s além do fim marcado), e cada emenda tem uma rampa curta de volume: a palavra termina inteira e sem estalo.
- **Legenda palavra a palavra**: 1 a 4 palavras por vez e seis animações: destaque (cor e maior), só cor, karaokê (pinta conforme a fala), uma palavra por vez, grupo que entra com pulo ou **legenda simples, sem destaque**. Fonte, tamanho, cores, altura e caixa atrás da legenda são escolhidos na própria página, com uma prévia sobre um quadro do próprio vídeo em que dá para arrastar a legenda; as escolhas ficam salvas. **Título animado** por 2, 3 ou 5 segundos ou o corte inteiro, ou **título fixo no topo**: uma faixa escura com o título num cartão na cor de destaque (e uma linha menor opcional, como o nome do podcast) do começo ao fim, com o vídeo embaixo, no formato dos canais de cortes de podcast. Enquadramento e tipo de título são escolhidos em cartões com miniatura, e a prévia (que acompanha a rolagem) mostra o título do primeiro corte e a legenda como vão sair.
- **Acabamento opcional**: zoom alternado nas emendas das pausas removidas (o salto vira um corte de câmera), efeitos sonoros (whoosh, pop, impacto, ding e subida, gerados pelo próprio app ou da sua pasta de sons; o volume de cada som é medido e fica alguns dB abaixo da voz, e todo som vem junto de algo na imagem: o whoosh numa emenda, os outros com o zoom rápido), zoom rápido na ênfase, barra de progresso na cor de destaque, volume equilibrado em -14 LUFS e a legenda também em `.srt` ao lado do vídeo.
- **Plano da IA**: cole a linha de JSON que uma IA de texto devolve depois de ler a transcrição e o app preenche os cortes, os títulos e onde entra cada som e zoom, encaixando cada ponto na palavra exata dita no vídeo. Formato em [docs/PLANO-DA-IA.md](docs/PLANO-DA-IA.md).
- **Seguir a pessoa (automático)**: num vídeo horizontal, a janela 9:16 aproxima e acompanha quem está em cena, como o reenquadrar do CapCut. O detector de rostos YuNet (OpenCV Zoo, MIT) roda no onnxruntime que o app já leva; sem rosto, o app segue o movimento. Uma "câmera virtual" com zona morta e velocidade máxima evita tremidas, na linha do AutoFlip do Google. Com várias pessoas, a câmera segue **quem está falando**: o modelo LR-ASD (IJCV 2025, MIT, 3,4 MB, na CPU) olha a boca de cada rosto junto com o áudio e diz, quadro a quadro, quem fala; num diálogo a câmera corta seco para quem assume a fala, no momento em que a pessoa começa (no mínimo 2 s em cada pessoa). Em lives com várias câmeras, cada troca de câmera é detectada e decidida sozinha; numa cena em que ninguém fala (plateia, banda), um rosto só é seguido, um grupo que cabe na janela fica junto e pessoas espalhadas aparecem no quadro inteiro com fundo desfocado. Rostos que aparecem por menos de meio segundo (nuca, reflexo) não contam. Também há fundo desfocado (vídeo inteiro) e corte no centro (tela cheia).
- Tudo com o FFmpeg e o Whisper que o app já usa: sem Node.js nem navegador embutido. A transcrição usa CUDA quando há NVIDIA e a CPU nos demais casos; a montagem tenta NVENC/AMF/Quick Sync e volta para a CPU se a GPU recusar.
- Cada corte pronto entra no **Histórico**, com atalho para abrir, legendar ou fazer outros cortes do mesmo vídeo. Os resultados da aba Ferramentas e os vídeos com legenda incorporada também entram.
- Arquivos só de áudio e vídeos sem som são recusados logo no início, com o motivo, em vez de falhar depois da transcrição. Vídeos de celular gravados "deitados" com marca de rotação são tratados como verticais.
- Limitações: até 20 cortes por vez e 10 minutos por corte. A fonte escolhida precisa estar instalada no computador. O "seguir a pessoa" acompanha na horizontal (não faz zoom variável) e, se a análise falhar, o corte sai centralizado. Para saber quem fala, a boca precisa aparecer: com microfone na frente da boca, rosto de perfil ou muito pequeno (menos de ~25 px), a cena é tratada como "ninguém falando"; duas pessoas falando ao mesmo tempo podem confundir o modelo, que olha mais a boca do que o som. Em conversas muito rápidas a câmera fica pelo menos 2 s em cada pessoa. Num link, o trecho é baixado sem recodificar e o app compensa a sobra até o quadro-chave pela duração; em raros casos o início pode variar uma fração de segundo.

<div align="center">
<img src="docs/images/cortes-dark.png" alt="Página Cortes" width="720">
</div>

### Interface

- Tema claro e escuro, **português e inglês**, barra lateral compacta e ícones próprios.
- Progresso na barra de tarefas do Windows, bandeja do sistema e opção de continuar em segundo plano.
- O computador não dorme sozinho enquanto há tarefa rodando (dá para desligar). Fechar a tampa ainda suspende; no Linux, depende do systemd.
- Atualização do app no Windows e no Mac, com SHA-256 (e assinatura Ed25519 nas releases assinadas) conferido antes de instalar; no Linux o app avisa da versão nova e abre a página de download.

<div align="center">
<img src="docs/images/configuracoes-dark.png" alt="Configurações" width="720">
</div>

## ⚙️ Aceleração por plataforma

| | Windows | macOS (Apple Silicon) | Linux |
| --- | --- | --- | --- |
| Conversão e cortes | NVIDIA NVENC · AMD AMF · Intel Quick Sync | VideoToolbox | NVENC · Intel Quick Sync · VAAPI (AMD/Intel) |
| Transcrição | NVIDIA CUDA · CPU | MLX na GPU · CPU | CPU/int8 |

O que vem a seguir (Intel QSV, VAAPI, decodificação por hardware, cortes em paralelo) está em [`docs/PLANO-OTIMIZACAO-PLATAFORMAS.md`](docs/PLANO-OTIMIZACAO-PLATAFORMAS.md).

## 🔒 Privacidade e segurança

- Nada é enviado a serviços externos além das requisições ao site de origem, às releases do GitHub e às fontes oficiais dos componentes.
- Componentes só são instalados quando o fornecedor publica um SHA-256 válido, e o hash é conferido antes de cada execução.
- Cookies, histórico e configurações ficam locais e são removidos do diagnóstico exportado, junto com senhas de proxy e tokens de URL.
- Cancelar ou fechar o app encerra a árvore de processos (yt-dlp, FFmpeg, Deno); nada fica órfão.
- Detalhes em [Plataformas, desempenho e segurança](docs/PLATAFORMAS-E-SEGURANCA.md) e na [política de segurança](SECURITY.md).

## 📚 Documentação

| | |
| --- | --- |
| [Guia de uso](docs/GUIA-DE-USO.md) | Do primeiro download às ferramentas e às legendas |
| [Plataformas e segurança](docs/PLATAFORMAS-E-SEGURANCA.md) | Desempenho, GPU e modelo de segurança |
| [Compilação e Releases](docs/COMPILACAO-E-RELEASE.md) | Build com Nuitka, CI e publicação |
| [Plano de correções](docs/PLANO-DE-CORRECOES.md) · [Pendências](docs/PENDENCIAS.md) | O que foi feito e o que falta |
| [Changelog](CHANGELOG.md) | Histórico de versões |
| [Como contribuir](CONTRIBUTING.md) | Ambiente, testes e convenções |

## 🛠️ Desenvolvimento

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements/requirements-windows.lock   # ou requirements-macos/linux
python main.py                                            # abre o app
python -m unittest discover -s tests                      # testes (QT_QPA_PLATFORM=offscreen)
ruff check .
```

No Windows, `.\build.ps1` gera o executável com Nuitka (`-Installer` cria o instalador). Detalhes em [Compilação e Releases](docs/COMPILACAO-E-RELEASE.md).

## ⚖️ Licença e uso

O projeto usa [yt-dlp](https://github.com/yt-dlp/yt-dlp) e [FFmpeg](https://ffmpeg.org/). Baixe apenas conteúdo que você tenha direito de acessar e utilizar. O código deste repositório está sob a [licença MIT](LICENSE); as bibliotecas distribuídas mantêm suas próprias licenças, listadas em [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
