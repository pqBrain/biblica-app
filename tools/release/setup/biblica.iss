; BiblicaSetup.exe (P8.5i): a thin Windows installer around tools/release/install.ps1.
; Built in biblica-app's CI with Inno Setup 6 (ISCC /DAppVersion=X.Y.Z biblica.iss). Per user, no
; administrator. It holds no install logic: it copies install.ps1 and uninstall.ps1 from the same
; release, runs install.ps1 hidden and shows its progress. Re-running the exe repairs or upgrades.
; It never asks for the owner's configuration passphrase (P8.5l, decision 0073): the install is
; local-only, and the bundle is imported at the cutover from the tray ("Nhập cấu hình từ máy Mac…").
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
; P8.5l, decision 0074: Inno Setup 6.7 enables Windows RedirectionGuard for Setup, and the
; install.ps1 it starts inherits it; uv then cannot follow the minor-version junction of its
; managed Python ("untrusted mount point", os error 448; astral-sh/uv#19616). Biblica writes only
; to the user's own folders, so Setup runs without it.
RedirectionGuard=no

[Languages]
Name: "vi"; MessagesFile: "compiler:Default.isl"

[Messages]
vi.WelcomeLabel1=Cài đặt Biblica
vi.WelcomeLabel2=Trình cài đặt sẽ tải ứng dụng Biblica (có chữ ký) và dữ liệu thư viện từ OneDrive (khoảng 5 GB), rồi cho Biblica tự chạy mỗi khi đăng nhập. Biblica dùng trên chính máy này; trang web công khai chỉ bật khi chuyển máy chủ, cùng người quản trị.%n%nKhông cần quyền quản trị. Có thể mất 30 đến 60 phút.
vi.ButtonNext=&Tiếp >
vi.ButtonBack=< &Quay lại
vi.ButtonCancel=Huỷ
vi.ButtonInstall=&Cài đặt
vi.ButtonFinish=&Xong
vi.FinishedHeadingLabel=Đã cài xong Biblica
vi.FinishedLabelNoIcons=Biblica đang chạy. Mở Biblica từ biểu tượng Biblica trên Desktop, từ Start > Biblica, hoặc bấm đúp biểu tượng chữ B cạnh đồng hồ (nếu không thấy, bấm mũi tên ^ cạnh đồng hồ).
vi.FinishedLabel=Biblica đang chạy. Mở Biblica từ biểu tượng Biblica trên Desktop, từ Start > Biblica, hoặc bấm đúp biểu tượng chữ B cạnh đồng hồ (nếu không thấy, bấm mũi tên ^ cạnh đồng hồ).
vi.ReadyLabel1=Sẵn sàng cài đặt Biblica.
vi.ReadyLabel2a=Bấm "Cài đặt" để bắt đầu.
vi.ReadyLabel2b=Bấm "Cài đặt" để bắt đầu.
vi.ConfirmUninstall=Gỡ Biblica khỏi máy này?

[CustomMessages]
vi.ProgCaption=Đang cài đặt Biblica
vi.ProgDescription=Vui lòng chờ; có thể mất 30 đến 60 phút khi tải dữ liệu lần đầu.
vi.Step_tools=Đang cài công cụ (uv, ripgrep, cloudflared)…
vi.Step_app=Đang tải ứng dụng và kiểm tra chữ ký…
vi.Step_data=Đang tải dữ liệu thư viện từ OneDrive…
vi.Step_config=Đang mở gói cấu hình…
vi.Step_tasks=Đang đăng ký các tác vụ tự chạy…
vi.Step_checks=Đang tự kiểm tra và khởi động máy chủ…
vi.Failed=Cài đặt chưa xong (mã %1).
vi.FailedTitle=Cài đặt Biblica chưa xong
vi.LogsAt=Nhật ký cài đặt ở thư mục: %1
vi.NoReason=Trình cài đặt (install.ps1) dừng mà không ghi lý do. Thường là PowerShell bị chặn trên máy này, hoặc tệp cài đặt bị hỏng: tải lại BiblicaSetup rồi chạy lại. Nếu vẫn lỗi, chụp màn hình thông báo này gửi người quản trị.
vi.TechOutput=Thông báo kỹ thuật của PowerShell:
vi.BtnOpenLogs=Mở thư mục nhật ký
vi.BtnCopy=Sao chép nội dung lỗi
vi.BtnClose=Đóng
vi.Copied=Đã sao chép nội dung lỗi. Dán (Ctrl+V) vào email hoặc tin nhắn gửi người quản trị.
vi.FailedHeading=Biblica chưa cài xong
vi.FailedFinish=Cài đặt dừng lại trước khi xong. Làm theo hướng dẫn trong thông báo lỗi vừa hiện, rồi chạy lại BiblicaSetup.%n%nLý do:%n%1
vi.RemoveData=Xóa dữ liệu thư viện (khoảng 10 GB)? Chọn "No" để giữ lại cho lần cài sau.
vi.ClaudeLogin=Đăng nhập Claude cho trợ lý "Hỏi Biblica" ngay bây giờ?%n%nTrình duyệt sẽ mở trang đăng nhập của Claude; bạn tự đăng nhập bằng tài khoản Claude của mình. Có thể làm sau, từ biểu tượng cạnh đồng hồ (chuột phải > Đăng nhập lại Claude).

[Files]
Source: "..\install.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\uninstall.ps1"; DestDir: "{app}"; Flags: ignoreversion

; P8.5l: install.ps1 writes the shortcuts with the app icon (Desktop "Biblica", Start menu >
; Biblica: Biblica, Đăng nhập Claude, Nhập cấu hình từ máy Mac, Kiểm tra cập nhật, Mở thư mục
; nhật ký); only "Gỡ cài đặt" is the Setup's own, so it runs this uninstaller.
[Icons]
Name: "{userprograms}\Biblica\Gỡ cài đặt"; Filename: "{uninstallexe}"; Comment: "Gỡ Biblica"

[UninstallDelete]
Type: files; Name: "{userdesktop}\Biblica.url"
Type: files; Name: "{userdesktop}\Biblica.lnk"
Type: files; Name: "{userprograms}\Biblica.url"
Type: filesandordirs; Name: "{userprograms}\Biblica"

[Code]
var
  RemoveData: Boolean;
  InstallFailed: Boolean;
  FailReason: String;

function PowerShellExe: String;
begin
  Result := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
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

function TailLines(const FileName: String; N: Integer): String;
var
  L: TArrayOfString;
  I, First: Integer;
begin
  Result := '';
  if not LoadStringsFromFile(FileName, L) then Exit;
  First := GetArrayLength(L) - N;
  if First < 0 then First := 0;
  for I := First to GetArrayLength(L) - 1 do
    if Trim(L[I]) <> '' then Result := Result + Trim(L[I]) + #13#10;
end;

procedure CopyToClipboard(const Text: String);
var
  F: String;
  A: TArrayOfString;
  Code: Integer;
begin
  { Inno has no clipboard call: PowerShell's Set-Clipboard reads a UTF-8 file (Vietnamese kept) }
  F := ExpandConstant('{tmp}\biblica-error.txt');
  SetArrayLength(A, 1);
  A[0] := Text;
  if SaveStringsToUTF8File(F, A, False) then
    Exec(PowerShellExe, '-NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -Command "Get-Content -Raw -Encoding UTF8 -LiteralPath ''' + F + ''' | Set-Clipboard"',
      '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function FirstReason(const Detail: String): String;
var
  T: String;
  I: Integer;
begin
  { the first line of the reason, for the last page (the whole text is in the dialog) }
  T := Detail;
  if Pos('LỖI:', T) = 1 then
  begin
    I := Pos(#10, T);
    if I > 0 then T := Copy(T, I + 1, Length(T)) else T := '';
  end;
  I := Pos(#10, T);
  if I > 0 then T := Copy(T, 1, I - 1);
  Result := Trim(T);
end;

procedure ShowFailure(Code: Integer; const Reason, LogPath: String);
var
  Text: String;
  R, Err: Integer;
  HaveLogs: Boolean;
  Three, Two: TArrayOfString;
begin
  { the reason install.ps1 wrote, the log folder only if it exists, and two helpers: open the
    log folder, copy the error for the owner; the dialog comes back after each until "Đóng" }
  HaveLogs := DirExists(LogPath);
  Text := FmtMessage(CustomMessage('Failed'), [IntToStr(Code)]) + #13#10#13#10 + Reason;
  if HaveLogs then Text := Text + #13#10 + FmtMessage(CustomMessage('LogsAt'), [LogPath]);
  { the labels go in variables: a [Code] line that starts with "[" is read as a section tag }
  SetArrayLength(Three, 3);
  Three[0] := CustomMessage('BtnOpenLogs'); Three[1] := CustomMessage('BtnCopy'); Three[2] := CustomMessage('BtnClose');
  SetArrayLength(Two, 2);
  Two[0] := CustomMessage('BtnCopy'); Two[1] := CustomMessage('BtnClose');
  repeat
    if HaveLogs then
      R := SuppressibleTaskDialogMsgBox(CustomMessage('FailedTitle'), Text, mbError, MB_YESNOCANCEL, Three, 0, IDCANCEL)
    else
      R := SuppressibleTaskDialogMsgBox(CustomMessage('FailedTitle'), Text, mbError, MB_OKCANCEL, Two, 0, IDCANCEL);
    if HaveLogs and (R = IDYES) then
      ShellExec('open', LogPath, '', '', SW_SHOWNORMAL, ewNoWait, Err)
    else if (HaveLogs and (R = IDNO)) or ((not HaveLogs) and (R = IDOK)) then
    begin
      CopyToClipboard(Text);
      SuppressibleMsgBox(CustomMessage('Copied'), mbInformation, MB_OK, IDOK);
    end;
  until (R = IDCANCEL) or (R = 0);
end;

procedure RunInstall;
var
  Prog: TOutputProgressWizardPage;
  ProgFile, ErrFile, Params, CmdParams, Line, Detail, LogPath, Tech: String;
  Lines, Summary: TArrayOfString;
  Code, Waited, Stalled, LastCount, Pct, Mb: Integer;
  Done: Boolean;
begin
  ProgFile := ExpandConstant('{tmp}\progress.txt');
  ErrFile := ExpandConstant('{tmp}\install-stderr.txt');
  LogPath := ExpandConstant('{localappdata}\Biblica\logs');
  Params := '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + ExpandConstant('{app}\install.ps1') + '" -NoPrompt -ProgressFile "' + ProgFile + '"';
  Params := Params + ' ' + ExpandConstant('{param:INSTALLARGS|}');
  Prog := CreateOutputProgressPage(CustomMessage('ProgCaption'), CustomMessage('ProgDescription'));
  Prog.Show;
  Done := False; Code := -1; Waited := 0; Stalled := 0; LastCount := 0;
  try
    Prog.SetText(StepLabel('tools'), '');
    { cmd appends "D|<exit code>" after powershell ends, whatever happened inside it, so the
      page never waits on a run that died before install.ps1 could write its own D line; its
      stderr goes to a file, shown when install.ps1 could not write a reason itself }
    CmdParams := '/v:on /s /c ""' + PowerShellExe + '" ' + Params + ' 2>"' + ErrFile + '" & echo D^|!ERRORLEVEL!>>"' + ProgFile + '""';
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
    Prog.Hide;
  end;
  if not Done then Log('install.ps1: no progress for 30 min, giving up');
  Detail := '';
  if LoadStringsFromFile(ProgFile + '.summary.txt', Summary) then
    for Pct := 0 to GetArrayLength(Summary) - 1 do Detail := Detail + Summary[Pct] + #13#10;
  Log('install.ps1 exit code ' + IntToStr(Code) + #13#10 + Detail);
  if Code <> 0 then
  begin
    InstallFailed := True;
    if Trim(Detail) = '' then
    begin
      Detail := CustomMessage('NoReason');
      Tech := TailLines(ErrFile, 12);
      if Tech <> '' then Detail := Detail + #13#10#13#10 + CustomMessage('TechOutput') + #13#10 + Tech;
      Log('install.ps1 stderr:' + #13#10 + Tech);
    end;
    FailReason := FirstReason(Detail);
    ShowFailure(Code, Detail, LogPath);
  end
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

procedure CurPageChanged(CurPageID: Integer);
begin
  { never "Đã cài xong" after a failed install.ps1 }
  if (CurPageID = wpFinished) and InstallFailed then
  begin
    WizardForm.FinishedHeadingLabel.Caption := CustomMessage('FailedHeading');
    WizardForm.FinishedLabel.Caption := FmtMessage(CustomMessage('FailedFinish'), [FailReason]);
  end;
end;

function GetCustomSetupExitCode: Integer;
begin
  { a failed install.ps1 makes the exe exit with 1 (silent runs, CI) }
  if InstallFailed then Result := 1 else Result := 0;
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
