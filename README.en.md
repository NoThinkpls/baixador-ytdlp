<div align="center">

<img src="assets/icon.png" alt="Baixador YT-DLP" width="112" height="112">

# Baixador YT-DLP

**Download, transcribe, edit and publish: from link to finished video, fully local and GPU accelerated.**

A modern interface for [yt-dlp](https://github.com/yt-dlp/yt-dlp) with local Whisper transcription,
an editor with a built-in player and video tools. Free, open source, and nothing leaves your computer.

[![Version](https://img.shields.io/github/v/release/NoThinkpls/baixador-ytdlp?display_name=tag&label=version&color=5865F2)](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest)
[![Last commit](https://img.shields.io/github/last-commit/NoThinkpls/baixador-ytdlp?label=last%20commit&color=3BA55D)](https://github.com/NoThinkpls/baixador-ytdlp/commits/main)
[![Build](https://img.shields.io/github/actions/workflow/status/NoThinkpls/baixador-ytdlp/build.yml?branch=main&label=build)](https://github.com/NoThinkpls/baixador-ytdlp/actions)
[![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-0078D4)](#-download)
[![MIT License](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

[**Download**](#-download) ·
[Features](#-features) ·
[Supported sites](#-supported-sites) ·
[Usage guide](docs/USAGE-GUIDE.en.md) ·
[Changelog](CHANGELOG.md) ·
[Português](README.md)

<br>

<img src="docs/images/baixar-dark.png" alt="Baixador YT-DLP download page" width="860">

</div>

## ✨ Why use it

- **Genuinely fast.** Parallel fragment downloads; clips from long YouTube videos use the HLS format and are downloaded in parallel parts joined losslessly: ~25× real time on average as measured (30 minutes of a 1080p live stream in ~75 seconds).
- **Everything stays local.** Transcription, conversion and cutting run on your machine. No audio or video is uploaded anywhere.
- **From link to finished video.** Download a live stream, click **Edit** in History, remove what you don't need, fix the sound and save, seeing and hearing the result before you export.
- **Uses your GPU.** NVIDIA (NVENC and CUDA), AMD (AMF and VAAPI), Intel (Quick Sync) and Apple Silicon (VideoToolbox and MLX), with an automatic CPU fallback if the GPU rejects a file.
- **Secure by default.** yt-dlp, FFmpeg and Deno come from official sources with verified SHA-256; TLS certificate validation is never disabled.
- **Pleasant to use.** Light and dark themes, Portuguese and English, a persistent queue, and unobtrusive notices.

## 📥 Download

| Platform | Recommended package | Download |
| --- | --- | --- |
| Windows 10/11 | Installer, with shortcut and in-app updates | [Download installer](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-setup.exe) |
| Windows 10/11 | Portable ZIP, no installation required | [Download portable edition](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-portable-windows.zip) |
| macOS 14+ on M1/M2/M3/M4 | DMG installer | [Download macOS installer](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-macos-arm64.dmg) |
| macOS 14+ on M1/M2/M3/M4 | Portable ZIP | [Download macOS portable edition](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-macos-arm64.zip) |
| Ubuntu 22.04+/Debian 12+ x86_64 | `.deb` package | [Download `.deb`](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-linux-amd64.deb) |
| Linux x86_64 | Portable archive | [Download portable edition](https://github.com/NoThinkpls/baixador-ytdlp/releases/latest/download/baixador-ytdlp-portable-linux-x86_64.tar.gz) |

> The links use stable aliases for the latest approved release. If a version was just published, wait for the **Publish release** GitHub Actions job to finish.

**First launch:** the app downloads yt-dlp, FFmpeg and Deno from their official sources. After that each component is downloaded again only when a newer version exists (FFmpeg, for example, only when a newer stable branch is released).

## 🌐 Supported sites

Baixador uses yt-dlp, which has extractors for **over a thousand sites**. The main ones:

| Site | What you can download | Login needed? |
| --- | --- | --- |
| YouTube | Videos, Shorts, livestreams, playlists, channels, sections and captions | Only for restricted content (age, members, private) |
| Instagram | Reels, posts and videos | Stories and private profiles require it |
| TikTok | Videos (short `vm.tiktok.com` links included) | No |
| X (Twitter) | Videos and GIFs from posts | Sensitive videos or protected accounts require it |
| Facebook | Public videos and Reels | Groups and private pages require it |
| Twitch | VODs and clips | Subscriber-only content requires it |
| Kick | VODs and clips | No |
| Vimeo | Videos | Password-protected or restricted videos require it |
| Reddit | Videos from posts | Sometimes (Reddit blocks many IPs without login) |
| SoundCloud | Tracks and playlists (audio) | No |
| Dailymotion | Videos | No |
| Bilibili | Videos | Above 480p requires it |
| Pinterest | Videos from pins | No |
| Threads and Bluesky | Videos from posts | Sometimes (Threads) |
| LinkedIn | Videos from posts | Always |

The full list is in the [official yt-dlp supported sites documentation](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).

> Sites change often: an extractor may break until yt-dlp is updated (the app updates yt-dlp on its own, and the *nightly* channel in Settings ships fixes earlier). When a site asks for a login, the app tells you and accepts a `cookies.txt` file or Firefox cookies. Only download content you have the right to download and respect each site's terms.

## 🚀 Features

### Downloading

- Video, audio, playlists and **clips** with format and quality choices. Clips are not re-encoded (long ones are split into parallel parts); the start may shift to the nearest keyframe.
  When the video does not fit the chosen container it is saved as MKV, without re-encoding, instead of failing: in MP4, a video the site only offers as a single WebM file; in WebM, an H.264 video. In a playlist with private or removed items, the rest is downloaded and the queue shows a warning, not an error.
- Metadata preview with thumbnail, estimated file name, sizes, codecs, audio languages and available subtitles.
- **Custom name**: set the file name before downloading; left empty, the template from Settings applies.
- Batch URLs, one-click sending from the browser through the `baixador://` protocol, and playlist item picking.
- Persistent queue with **pause and resume**, partial-file resume and automatic retries.
- Cover, metadata and chapters also for audio (cover in MP3, M4A, Opus, FLAC, MP4 and MKV; WAV and WebM cannot hold one); optional music organisation by channel/artist.
- Optional nightly yt-dlp channel for site fixes ahead of the stable release.
- Beyond YouTube: Instagram, X, TikTok, Facebook, Reddit, Vimeo, Twitch, SoundCloud and [other sites yt-dlp supports](#-supported-sites), with error notices that name the right site. Instagram stories and restricted content need a login: the warning appears immediately, and a single `cookies.txt` (or Firefox) covers every site; importing one after another keeps both.

### Captions and transcription

- Local Whisper up to **Large v3 Turbo**, translation to English and context vocabulary.
- More natural punctuation: periods Whisper puts mid-speech become commas; periods stay where the speech actually ends.
- SRT, VTT, ASS, karaoke ASS, TXT and JSON output, for several files and folders at once.
- **Download and caption** flow: when a download finishes, the file joins the Whisper queue and can get the subtitles as a track, without re-encoding.
- CUDA on NVIDIA GPUs (on Windows, the first captioning job downloads about 1 GB of NVIDIA libraries, only once), **MLX** on Apple Silicon, optimised CPU elsewhere.

<div align="center">
<img src="docs/images/legendar-dark.png" alt="Captions page" width="720">
</div>

### Video tools

- 16 tools in five groups: trim, **change speed**, rotate/flip and vertical video (Shorts/Reels); extract audio (MP3, M4A, Opus, FLAC, WAV), **normalize volume** and remove audio; **convert format**, remux without loss, shrink and **fit under a size limit** (Discord, WhatsApp, email); **make GIFs** and **capture a frame**; add and **extract subtitles** and **strip metadata** (GPS, title, camera).
- **Convert format** takes video, audio, images, subtitles and documents and only offers what makes sense for the chosen file: video becomes MP4, MKV, MOV (H.264), WebM (VP9), AVI (Xvid) or just the audio; audio becomes MP3, M4A, Opus, OGG, FLAC, WAV or AIFF; images become PNG, JPG, WebP, BMP, TIFF or PDF; subtitles become SRT, ASS or VTT; documents (Word DOCX, ODT, TXT, Markdown, HTML) become PDF, DOCX, HTML, TXT or Markdown using the Qt bundled with the app (no Word, LibreOffice or internet). Limits: animated GIF/WebP are not read as images (convert the GIF as a video), JPG and BMP drop transparency, ASS to SRT/VTT loses colors and positions, and documents keep text, headings, bold, italics, lists and simple tables (no Word headers/footers, columns, fonts or images). PDF is not accepted as a source.
- **Reduce size** lets you pick the video codec (H.264 or H.265 on CPU or GPU, AV1 on GPU and VP9 on CPU), the method (a final size as a percentage of the original, 1 to 100%, or a quality level) and the output format: MP4, MKV, WebM, MOV or audio only (MP3, M4A, Opus). Combinations a container does not accept are disabled: WebM only takes VP9 or AV1 (with Opus) and MOV does not take AV1. GPU options are enabled only when the app detects a compatible encoder (NVENC, AMF, Quick Sync, VAAPI or VideoToolbox; AV1 needs a GPU that encodes AV1, such as RTX 40), and if the GPU refuses the video it falls back to the CPU (AV1 falls back to SVT-AV1). **Compatible with older devices** uses H.264 Main profile, up to 1080p and stereo sound. The percentage is a single-pass target: the result usually lands close to it, not exactly on it.
- Security: FFmpeg always gets absolute paths (a name like `-y.mp4` never becomes an option) and inputs may only open local files (`-protocol_whitelist file`), so a malicious playlist or file cannot reach out to the network. Documents: XML with DTD/entities is rejected, a size cap blocks ZIP bombs, and HTML/Markdown only loads images from its own folder (it cannot copy files from your computer into the PDF).
- Conversion through **NVENC, AMF or VideoToolbox** when available, falling back to the CPU if the GPU fails. The original file is never modified.

<div align="center">
<img src="docs/images/ferramentas-light.png" alt="Tools page (light theme)" width="720">
</div>

### Edit video

<div align="center">
<img src="docs/images/editar-dark.png" alt="Edit video page, with player, volume meter and timeline" width="860">
</div>

- Turns a long live stream, class or talk into the video you will publish: mark the **start** and **end**, **remove sections from the middle** (up to 40) and save. The result is one file at the original resolution; the original is never changed.
- **Timeline** with the video volume (you can see where music ends and speech begins) and the frame at the cursor. Marks can be dragged, set at the cursor or typed as `hh:mm:ss`.
- **Sound**: level to -14 (YouTube), -16 or -23 LUFS, measuring only what stays in the video, plus a light, medium, strong or custom compressor (threshold, ratio, attack and release). The **manual volume** (-24 to +24 dB) is added on top, and a limiter holds the peaks. Picture and sound **fade in** and **fade out**, and joins as a straight cut or a quick dip to black.
- **Built-in player**: plays the video with the chosen cuts, fades, volume and compressor already applied, with **dB meters** for the original and for the left and right channels. The volume and the compressor threshold can be dragged on the meter itself. Drag the corner to resize the player, or open it full screen. A switch compares it with the original and **Check cuts** plays each join. The timeline shows thumbnails, the original and adjusted waveforms and the fades.
- H.264, H.265 or AV1 in MP4, MKV or MOV (no AV1 in MOV), through NVENC, AMF, Quick Sync, VAAPI or VideoToolbox when available, falling back to the CPU. Or **audio only**, in MP3, M4A, Opus, FLAC or WAV, with the same cuts and adjustments.
- A downloaded video opens here from the **Edit** button in Queue and History (clips and tool results have it in History too), and the result can go to captions in one click.
- Limits: local files only (download the link first); the player picture is reduced (640×360 to 1280×720, depending on its size) and its volume is worked out from a sample, so it can differ slightly from the final file; the video is always re-encoded; only the first audio track is used.

### Vertical clips

- Pick a local video or paste a YouTube link and enter one or more ranges (start, end and title). Each range becomes a separate **1080x1920** MP4; from a link, only the chosen parts are downloaded.
- **Pause removal**: Whisper times every word, and silences longer than the chosen threshold (0.4 s to 1.2 s) are cut, with a small margin so syllables are not clipped.
- **Word-by-word captions**: 1 to 4 words at a time and six animations: highlight (color and larger), color only, karaoke (fills as spoken), one word at a time, group pops in, or a **plain caption with no highlight**. Font, size, colors, height and a box behind the caption are set on the page itself, with a preview over a frame of the video where you can drag the caption; the choices are saved. **Animated title** for 2, 3 or 5 seconds or the whole clip, or a **fixed title on top**: a dark band with the title on a card in the highlight color (plus an optional smaller line, such as the podcast name) from start to end, with the video below, like podcast clip channels. Framing and title type are picked from thumbnail cards, and the preview (which follows the scroll) shows the first clip's title and the caption as they will come out.
- **Optional finishing**: alternating zoom on the cuts left by removed pauses (the jump becomes a camera cut), sound effects (whoosh, pop, impact, ding and riser, generated by the app or from your own sounds folder; each sound's volume is measured and set a few dB below the voice, and every sound comes with something on screen: the whoosh on a cut, the others with the quick zoom), a quick zoom on emphasis, a progress bar in the highlight color, balanced volume at -14 LUFS and the caption also saved as `.srt` next to the video.
- **AI plan**: paste the JSON line a text AI returns after reading the transcript and the app fills in the clips, the titles and where each sound and zoom goes, snapping each point to the exact word spoken in the video. Format in [docs/AI-PLAN.en.md](docs/AI-PLAN.en.md).
- **Follow the person (automatic)**: on a landscape video, the 9:16 window zooms in and follows whoever is on screen, like CapCut's auto reframe. The YuNet face detector (OpenCV Zoo, MIT) runs on the onnxruntime the app already ships; without a face, the app follows the motion. A "virtual camera" with a dead zone and a speed limit avoids jitter, along the lines of Google's AutoFlip. With several people, the camera follows **whoever is speaking**: the LR-ASD model (IJCV 2025, MIT, 3.4 MB, on the CPU) looks at each face's mouth together with the audio, frame by frame, and in a dialogue the camera cuts to whoever takes over, at the moment they start (at least 2 s on each person). In multi-camera live streams each camera change is detected and decided on its own; in a scene where nobody speaks (audience, band), a single face is followed, a group that fits stays together and people spread out are shown in the whole frame over a blurred background. Faces seen for less than half a second do not count. Blurred background (whole video) and center crop (full screen) are still available.
- Uses only the FFmpeg and Whisper the app already ships: no Node.js or embedded browser. Transcription uses CUDA on NVIDIA and the CPU otherwise; rendering tries NVENC/AMF/Quick Sync and falls back to the CPU.
- Every finished clip goes to **History**, with shortcuts to open it, caption it or make more clips from the same video. Results from the Tools tab and videos with embedded captions go there too.
- Audio-only files and videos without sound are refused right away, with the reason, instead of failing after transcription. Phone videos recorded "sideways" with a rotation flag are treated as vertical.
- Limits: up to 20 clips at a time and 10 minutes per clip. The chosen font must be installed on the computer. "Follow the person" pans horizontally (no variable zoom) and, if the analysis fails, the clip is centered. From a link, the range is downloaded without re-encoding and the app compensates the extra lead-in up to the keyframe; rarely the start may shift by a fraction of a second.

<div align="center">
<img src="docs/images/cortes-dark.png" alt="Clips page" width="720">
</div>

### Interface

- Light and dark themes, **Portuguese and English** (Settings → Appearance), compact sidebar and custom icons.
- Windows taskbar progress, tray notifications and optional background operation.
- The computer won't fall asleep on its own while a task is running (can be turned off). Closing the lid still suspends it; on Linux this relies on systemd.
- In-app updates on Windows and Mac, verified by SHA-256 (and Ed25519 signature on signed releases) before installing; on Linux the app announces new versions and opens the download page.

<div align="center">
<img src="docs/images/configuracoes-dark.png" alt="Settings" width="720">
</div>

## ⚙️ Acceleration by platform

| | Windows | macOS (Apple Silicon) | Linux |
| --- | --- | --- | --- |
| Conversion and cuts | NVIDIA NVENC · AMD AMF · Intel Quick Sync | VideoToolbox | NVENC · Intel Quick Sync · VAAPI (AMD/Intel) |
| Transcription | NVIDIA CUDA · CPU | MLX on GPU · CPU | CPU/int8 |

Planned next (Intel QSV, VAAPI, hardware decoding, parallel cuts): [`docs/PLANO-OTIMIZACAO-PLATAFORMAS.md`](docs/PLANO-OTIMIZACAO-PLATAFORMAS.md) (Portuguese).

## 🔒 Privacy and security

- Nothing is sent to third-party services beyond requests to the source site, GitHub releases and the official component sources.
- Components are installed only when the vendor publishes a valid SHA-256, which is checked again before each run.
- Cookies, history and settings stay local and are stripped from exported diagnostics, along with proxy passwords and URL tokens.
- Cancelling or closing the app ends the whole process tree (yt-dlp, FFmpeg, Deno).
- See [Platforms, performance and security](docs/PLATFORMS-AND-SECURITY.en.md) and the [security policy](SECURITY.md).

## 📚 Documentation

| | |
| --- | --- |
| [Usage guide](docs/USAGE-GUIDE.en.md) | From the first download to tools and captions |
| [Platforms and security](docs/PLATFORMS-AND-SECURITY.en.md) | Performance, GPU and security model |
| [Build and release](docs/BUILD-AND-RELEASE.en.md) | Nuitka build, CI and publishing |
| [Changelog](CHANGELOG.md) | Version history |
| [Contributing](CONTRIBUTING.md) | Environment, tests and conventions |
| [Portuguese documentation](README.md#-documentação) | Full documentation set |

## 🛠️ Development

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements/requirements-windows.lock   # or requirements-macos/linux
python main.py                                            # run the app
python -m unittest discover -s tests                      # tests (QT_QPA_PLATFORM=offscreen)
ruff check .
```

On Windows, `.\build.ps1` builds the executable with Nuitka (`-Installer` creates the installer). See [Build and release](docs/BUILD-AND-RELEASE.en.md).

## ⚖️ License and responsible use

Baixador YT-DLP uses [yt-dlp](https://github.com/yt-dlp/) and [FFmpeg](https://ffmpeg.org/) under their respective licenses. Download only content you have the right to access and use. This repository is licensed under the [MIT License](LICENSE).
