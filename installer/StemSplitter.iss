; Stem Splitter installer (built automatically by GitHub Actions)
#ifndef MyAppVersion
  #define MyAppVersion "0.0"
#endif
#define MyAppName "Stem Splitter"

[Setup]
AppId={{8F3C2A51-6B7D-4E2A-9C1F-5A7E3D2B9C40}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher=Mark Saligumba
AppPublisherURL=https://github.com/msaligumba-hub/stemsplitter
AppSupportURL=https://github.com/msaligumba-hub/stemsplitter/issues
DefaultDirName={localappdata}\Programs\Stem Splitter
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=StemSplitter-Setup-{#MyAppVersion}
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\icon.ico
UninstallDisplayName={#MyAppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\*.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\*.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\constraints.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\version.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\READ ME FIRST.txt"; DestDir: "{app}"; Flags: ignoreversion isreadme

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "app.py"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "app.py"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"; Tasks: desktopicon

[Run]
Filename: "{cmd}"; Parameters: "/c ""{app}\setup.bat"" /auto"; WorkingDir: "{app}"; StatusMsg: "Installing the AI engine (about 3.5 GB, 10-30 minutes). A progress window will open..."; Flags: waituntilterminated
Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "app.py"; WorkingDir: "{app}"; Description: "Open Stem Splitter now"; Flags: postinstall nowait skipifsilent unchecked

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
var
  DownloadPage: TDownloadWizardPage;

function HasPython(V: String): Boolean;
var
  R: Integer;
begin
  Result := Exec(ExpandConstant('{cmd}'), '/c py -' + V + ' -c "import sys"', '', SW_HIDE, ewWaitUntilTerminated, R) and (R = 0);
end;

function PythonFound: Boolean;
begin
  Result := DirExists(ExpandConstant('{app}\.venv')) or
            HasPython('3.12') or HasPython('3.11') or HasPython('3.10') or
            FileExists(ExpandConstant('{localappdata}\Programs\Python\Python312\python.exe')) or
            FileExists(ExpandConstant('{localappdata}\Programs\Python\Python311\python.exe')) or
            FileExists(ExpandConstant('{localappdata}\Programs\Python\Python310\python.exe'));
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage('Downloading Python', 'Stem Splitter needs Python 3.11. It will be installed for you.', nil);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  R: Integer;
begin
  Result := True;
  if (CurPageID = wpReady) and (not PythonFound) then
  begin
    DownloadPage.Clear;
    DownloadPage.Add('https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe', 'python-3.11.9-amd64.exe', '');
    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
        DownloadPage.SetText('Installing Python 3.11...', 'This takes about a minute.');
        if not Exec(ExpandConstant('{tmp}\python-3.11.9-amd64.exe'),
                    '/quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 InstallLauncherAllUsers=0 Include_tcltk=1 Include_test=0',
                    '', SW_SHOW, ewWaitUntilTerminated, R) or (R <> 0) then
        begin
          MsgBox('Python could not be installed automatically (code ' + IntToStr(R) + ').' + #13#10 +
                 'Please install Python 3.11 from python.org, then run this installer again.', mbError, MB_OK);
          Result := False;
        end;
      except
        if DownloadPage.AbortedByUser then
          Log('Python download aborted by user.')
        else
          SuppressibleMsgBox(AddPeriod(GetExceptionMessage), mbCriticalError, MB_OK, IDOK);
        Result := False;
      end;
    finally
      DownloadPage.Hide;
    end;
  end;
end;
