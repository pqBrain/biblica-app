; BiblicaSetup.exe (P8.5i): a thin Windows installer around tools/release/install.ps1.
; Built in biblica-app's CI with Inno Setup 6 (ISCC /DAppVersion=X.Y.Z biblica.iss). Per user, no
; administrator. It holds no install logic: it copies install.ps1 and uninstall.ps1 from the same
; release, runs install.ps1 hidden and shows its progress. Re-running the exe repairs or upgrades.
;   /INSTALLARGS="..."  extra install.ps1 arguments (advanced and tests)
;   /REMOVEDATA         with the uninstaller: also remove the data
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6C1B2A4E-3F7D-4B8E-9C21-B1B11CA00001}
AppName=Biblica
AppVersion={#AppVersion}
AppVerName=Biblica {#AppVersion}
AppPublisher=Biblica
DefaultDirName={localappdata}\Biblica\setup
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=no
PrivilegesRequired=lowest
OutputBaseFilename=BiblicaSetup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=Biblica
SetupLogging=yes
CloseApplications=no
ShowLanguageDialog=no

[Languages]
Name: "vi"; MessagesFile: "compiler:Default.isl"

[Messages]
vi.WelcomeLabel1=Cài đặt Biblica
vi.WelcomeLabel2=Trình cài đặt sẽ tải ứng dụng Biblica (có chữ ký), dữ liệu thư viện từ OneDrive (khoảng 5 GB) và cấu hình của người quản trị, rồi cho Biblica tự chạy mỗi khi đăng nhập.%n%nKhông cần quyền quản trị. Có thể mất 30 đến 60 phút.
vi.ButtonNext=&Tiếp >
vi.ButtonBack=< &Quay lại
vi.ButtonCancel=Huỷ
vi.ButtonInstall=&Cài đặt
vi.ButtonFinish=&Xong
vi.FinishedHeadingLabel=Đã cài xong Biblica
vi.FinishedLabelNoIcons=Biblica đang chạy. Biểu tượng chữ B ở cạnh đồng hồ; bấm đúp để mở.
vi.FinishedLabel=Biblica đang chạy. Biểu tượng chữ B ở cạnh đồng hồ; bấm đúp để mở.
vi.ReadyLabel1=Sẵn sàng cài đặt Biblica.
vi.ReadyLabel2a=Bấm "Cài đặt" để bắt đầu.
vi.ReadyLabel2b=Bấm "Cài đặt" để bắt đầu.
vi.ConfirmUninstall=Gỡ Biblica khỏi máy này?

[CustomMessages]
vi.PassCaption=Gói cấu hình
vi.PassDescription=Mật khẩu do người quản trị gửi qua tin nhắn
vi.PassInfo=Nhập mật khẩu của gói cấu hình (6 nhóm 4 ký tự, ví dụ ABCD-EFGH-…). Nếu đây là lần cài lại và cấu hình đã có, có thể để trống.
vi.PassLabel=Mật khẩu:
vi.ProgCaption=Đang cài đặt Biblica
vi.ProgDescription=Vui lòng chờ; có thể mất 30 đến 60 phút khi tải dữ liệu lần đầu.
vi.Step_tools=Đang cài công cụ (uv, ripgrep, cloudflared)…
vi.Step_app=Đang tải ứng dụng và kiểm tra chữ ký…
vi.Step_data=Đang tải dữ liệu thư viện từ OneDrive…
vi.Step_config=Đang mở gói cấu hình…
vi.Step_tasks=Đang đăng ký các tác vụ tự chạy…
vi.Step_checks=Đang tự kiểm tra và khởi động máy chủ…
vi.Failed=Cài đặt chưa xong (mã %1). Xem chi tiết bên dưới và trong %2.
vi.RemoveData=Xóa dữ liệu thư viện (khoảng 10 GB)? Chọn "No" để giữ lại cho lần cài sau.
vi.ClaudeLogin=Đăng nhập Claude cho trợ lý "Hỏi Biblica" ngay bây giờ?%n%nTrình duyệt sẽ mở trang đăng nhập của Claude; bạn tự đăng nhập bằng tài khoản Claude của mình. Có thể làm sau, từ biểu tượng cạnh đồng hồ (chuột phải > Đăng nhập lại Claude).

[Files]
Source: "..\install.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\uninstall.ps1"; DestDir: "{app}"; Flags: ignoreversion

[INI]
Filename: "{userdesktop}\Biblica.url"; Section: "InternetShortcut"; Key: "URL"; String: "http://127.0.0.1:8770/"; Flags: uninsdeletesection
Filename: "{userprograms}\Biblica.url"; Section: "InternetShortcut"; Key: "URL"; String: "http://127.0.0.1:8770/"; Flags: uninsdeletesection

[UninstallDelete]
Type: files; Name: "{userdesktop}\Biblica.url"
Type: files; Name: "{userprograms}\Biblica.url"

[Code]
var
  PassPage: TInputQueryWizardPage;
  RemoveData: Boolean;

function PowerShellExe: String;
begin
  Result := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
end;

procedure InitializeWizard;
begin
  PassPage := CreateInputQueryPage(wpWelcome, CustomMessage('PassCaption'), CustomMessage('PassDescription'), CustomMessage('PassInfo'));
  PassPage.Add(CustomMessage('PassLabel'), True);
end;

function StepLabel(const Step: String): String;
begin
  if (Step = 'tools') or (Step = 'app') or (Step = 'data') or (Step = 'config') or (Step = 'tasks') or (Step = 'checks') then
    Result := CustomMessage('Step_' + Step)
  else
    Result := Step;
end;

function Field(const S: String; N: Integer): String;
var
  I, K: Integer;
  T: String;
begin
  T := S; K := 0; Result := '';
  while K < N do
  begin
    I := Pos('|', T);
    if I = 0 then begin T := ''; Break; end;
    T := Copy(T, I + 1, Length(T));
    K := K + 1;
  end;
  I := Pos('|', T);
  if I = 0 then Result := T else Result := Copy(T, 1, I - 1);
end;

procedure RunInstall;
var
  Prog: TOutputProgressWizardPage;
  ProgFile, PassFile, Params, CmdParams, Line, Detail, LogPath: String;
  Lines, Summary: TArrayOfString;
  Code, Waited, Stalled, LastCount, Pct, Mb: Integer;
  Done: Boolean;
begin
  ProgFile := ExpandConstant('{tmp}\progress.txt');
  PassFile := ExpandConstant('{tmp}\handover-pass.txt');
  LogPath := ExpandConstant('{localappdata}\Biblica\logs');
  Params := '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + ExpandConstant('{app}\install.ps1') + '" -NoPrompt -ProgressFile "' + ProgFile + '"';
  if Trim(PassPage.Values[0]) <> '' then
  begin
    SaveStringToFile(PassFile, Trim(PassPage.Values[0]), False);
    Params := Params + ' -HandoverPassphraseFile "' + PassFile + '"';
  end;
  Params := Params + ' ' + ExpandConstant('{param:INSTALLARGS|}');
  Prog := CreateOutputProgressPage(CustomMessage('ProgCaption'), CustomMessage('ProgDescription'));
  Prog.Show;
  Done := False; Code := -1; Waited := 0; Stalled := 0; LastCount := 0;
  try
    Prog.SetText(StepLabel('tools'), '');
    { cmd appends "D|<exit code>" after powershell ends, whatever happened inside it, so the
      page never waits on a run that died before install.ps1 could write its own D line }
    CmdParams := '/v:on /s /c ""' + PowerShellExe + '" ' + Params + ' & echo D^|!ERRORLEVEL!>>"' + ProgFile + '""';
    Log('running: cmd.exe ' + CmdParams);
    if not Exec(ExpandConstant('{cmd}'), CmdParams, ExpandConstant('{app}'), SW_HIDE, ewNoWait, Code) then
      RaiseException('cmd could not be started');
    Code := -1;
    while (not Done) and (Stalled < 30 * 60 * 1000) do
    begin
      Sleep(500); Waited := Waited + 500; Stalled := Stalled + 500;
      if LoadStringsFromFile(ProgFile, Lines) and (GetArrayLength(Lines) > 0) then
      begin
        if GetArrayLength(Lines) <> LastCount then begin Stalled := 0; LastCount := GetArrayLength(Lines); end;
        Line := Lines[GetArrayLength(Lines) - 1];
        for Pct := 0 to GetArrayLength(Lines) - 1 do
          if (not Done) and (Copy(Lines[Pct], 1, 2) = 'D|') then begin Line := Lines[Pct]; end;
        if Copy(Line, 1, 2) = 'D|' then
        begin
          Done := True;
          Code := StrToIntDef(Field(Line, 1), 1);
        end
        else if Copy(Line, 1, 2) = 'P|' then
        begin
          Pct := StrToIntDef(Field(Line, 2), 0);
          Mb := StrToIntDef(Field(Line, 3), -1);
          if Mb >= 0 then Detail := IntToStr(Mb) + ' MB' else Detail := '';
          Prog.SetText(StepLabel(Field(Line, 1)), Detail);
          Prog.SetProgress(Pct, 100);
        end;
      end
      else
        Prog.SetProgress(0, 100);
    end;
  finally
    DeleteFile(PassFile);
    Prog.Hide;
  end;
  if not Done then Log('install.ps1: no progress for 30 min, giving up');
  Detail := '';
  if LoadStringsFromFile(ProgFile + '.summary.txt', Summary) then
    for Pct := 0 to GetArrayLength(Summary) - 1 do Detail := Detail + Summary[Pct] + #13#10;
  Log('install.ps1 exit code ' + IntToStr(Code) + #13#10 + Detail);
  if Code <> 0 then
    MsgBox(FmtMessage(CustomMessage('Failed'), [IntToStr(Code), LogPath]) + #13#10#13#10 + Detail, mbError, MB_OK)
  else if not WizardSilent then
  begin
    MsgBox(Detail, mbInformation, MB_OK);
    { "Đăng nhập Claude": the user logs in in the browser; the setup never sees credentials }
    if FileExists(ExpandConstant('{localappdata}\Biblica\app\current\tools\release\claude-login.ps1')) and
       (MsgBox(CustomMessage('ClaudeLogin'), mbConfirmation, MB_YESNO) = IDYES) then
      Exec(PowerShellExe, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{localappdata}\Biblica\app\current\tools\release\claude-login.ps1') + '"',
        '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then RunInstall;
end;

function InitializeUninstall: Boolean;
begin
  RemoveData := ExpandConstant('{param:REMOVEDATA|0}') <> '0';
  if (not UninstallSilent) and (not RemoveData) then
    RemoveData := MsgBox(CustomMessage('RemoveData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Params: String;
  Code: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    Params := '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + ExpandConstant('{app}\uninstall.ps1') + '" -RemoveConfig';
    if RemoveData then Params := Params + ' -RemoveData';
    Exec(PowerShellExe, Params, ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Code);
    Log('uninstall.ps1 exit code ' + IntToStr(Code));
  end;
end;
