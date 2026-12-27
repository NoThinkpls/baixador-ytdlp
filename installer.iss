; Instalador do baixador-ytdlp (Inno Setup 6).
; Instala por usuário (sem UAC) e cria o atalho no Menu Iniciar,
; que é o que faz o app aparecer na busca do Windows.

#define AppName "baixador-ytdlp"
; A versão pode vir da linha de comando: ISCC /DAppVersion=1.2.3 installer.iss
#ifndef AppVersion
#define AppVersion "1.18.3"
#endif
#define AppExe "baixador-ytdlp.exe"

[Setup]
AppId={{9C0B1F6E-9A1E-4C2E-9E7B-2D3A4F5B6C7D}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
SetupIconFile=assets\icon.ico
OutputDir=dist\installer
OutputBaseFilename=BaixadorYtdlp-{#AppVersion}-setup
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; O AppId é mantido desde a primeira versão: o Inno Setup encontra a instalação
; existente e atualiza a mesma pasta, sem criar um segundo programa no Windows.
UsePreviousAppDir=yes
CloseApplications=yes
CloseApplicationsFilter={#AppExe}
RestartApplications=no

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

; Releases anteriores do PyInstaller guardavam bibliotecas em _internal.
; Remover a cópia anterior evita módulos órfãos ao migrar para o Nuitka.
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; Até a 1.18.2 as DLLs CUDA vinham no instalador. Quem tem placa NVIDIA continua usando essa
; cópia (o app não baixa de novo); nas demais máquinas ela só ocupa 1,5 GB.
Type: filesandordirs; Name: "{app}\nvidia"; Check: not HasNvidiaDriver
Type: files; Name: "{app}\nvidia\cudnn\bin\cudnn_adv64_9.dll"

; DLLs CUDA baixadas pelo app: 1,5 GB que não servem para mais nada após a desinstalação.
[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\BaixadorYtdlp\cuda"

; Protocolo baixador:// — usado pelo bookmarklet "Enviar para o baixador".
; Por usuário (HKCU): não exige administrador. O app só ANALISA o link recebido.
[Registry]
Root: HKCU; Subkey: "Software\Classes\baixador"; ValueType: string; ValueName: ""; ValueData: "URL:baixador-ytdlp"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\baixador"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\baixador\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"",0"
Root: HKCU; Subkey: "Software\Classes\baixador\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; IconIndex: 0
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; IconIndex: 0; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; GroupDescription: "Atalhos:"

[Run]
Filename: "{app}\{#AppExe}"; Description: "Abrir o {#AppName}"; Flags: nowait postinstall skipifsilent
; Atualização disparada pelo app (/SILENT): reabre sozinho ao terminar.
Filename: "{app}\{#AppExe}"; Flags: nowait runasoriginaluser; Check: WizardSilent

[Code]
function HasNvidiaDriver: Boolean;
begin
  Result := FileExists(ExpandConstant('{sys}\nvcuda.dll'));
end;
