; Windows installer. Per user: no administrator rights needed.
; Built by build.ps1:  makensis /DVERSION=x.y.z /DSOURCE=<dist folder> /DOUTFILE=<setup.exe> installer.nsi
Unicode true
!include "MUI2.nsh"

!define NAME "RFI Heat Map"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\rfi-heatmap"

Name "${NAME} ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\rfi-heatmap"
InstallDirRegKey HKCU "${KEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ICON "rfi-heatmap.ico"
!define MUI_UNICON "rfi-heatmap.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\rfi-heatmap.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS "--desktop --sim"
!define MUI_FINISHPAGE_RUN_TEXT "Try the simulator (no receiver needed)"
!define MUI_FINISHPAGE_RUN_NOTCHECKED
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

!macro StopIfRunning
  ClearErrors
  Delete "$INSTDIR\rfi-heatmap.exe"
  ${If} ${Errors}
    MessageBox MB_ICONEXCLAMATION|MB_OK "RFI Heat Map is running. Close its window, then try again." /SD IDOK
    SetErrorLevel 2
    Abort "RFI Heat Map is running."
  ${EndIf}
!macroend

Section "Install"
  !insertmacro StopIfRunning
  RMDir /r "$INSTDIR\_internal"
  SetOutPath "$INSTDIR"
  File /r "${SOURCE}\*.*"
  WriteUninstaller "$INSTDIR\uninstall.exe"

  CreateDirectory "$SMPROGRAMS\${NAME}"
  CreateShortcut "$SMPROGRAMS\${NAME}\${NAME}.lnk" "$INSTDIR\rfi-heatmap.exe" "--desktop"
  CreateShortcut "$SMPROGRAMS\${NAME}\${NAME} (simulator).lnk" "$INSTDIR\rfi-heatmap.exe" "--desktop --sim"

  WriteRegStr HKCU "${KEY}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "Publisher" "KC9OXP"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\rfi-heatmap.exe"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "URLInfoAbout" "https://github.com/KC9oXP/rfi-heatmap"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
SectionEnd

; Leaves the user's config (~\rfi-heatmap) and survey data (~\rfi-data) alone.
Section "Uninstall"
  !insertmacro StopIfRunning
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  RMDir /r "$SMPROGRAMS\${NAME}"
  DeleteRegKey HKCU "${KEY}"
SectionEnd
