!include nsDialogs.nsh

!ifndef BUILD_UNINSTALLER
Var DesktopShortcutControl
Var DesktopShortcutChoice

; Keep electron-builder's shortcut creation, icon, AUMID and uninstall handling.
!macroundef _isNoDesktopShortcut
!macro _isNoDesktopShortcut _a _b _t _f
  StrCmp $DesktopShortcutChoice ${BST_CHECKED} 0 `${_t}`
  ${StdUtils.TestParameter} $R9 "no-desktop-shortcut"
  StrCmp $R9 "true" `${_t}` `${_f}`
!macroend

!macro customPageAfterChangeDir
  Page custom DesktopOptions SaveDesktopOptions

Function DesktopOptions
  !insertmacro MUI_HEADER_TEXT "Shortcuts" "Choose how to open RetailOS Preview."
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateCheckbox} 0 12u 100% 14u "Create a desktop shortcut"
  Pop $DesktopShortcutControl
  ${If} $DesktopShortcutChoice == ${BST_CHECKED}
    ${NSD_Check} $DesktopShortcutControl
  ${EndIf}
  nsDialogs::Show
FunctionEnd

Function SaveDesktopOptions
  ${NSD_GetState} $DesktopShortcutControl $DesktopShortcutChoice
FunctionEnd
!macroend

!macro customFinishPage
  !define MUI_FINISHPAGE_RUN
  !define MUI_FINISHPAGE_RUN_TEXT "Launch RetailOS Preview"
  !define MUI_FINISHPAGE_RUN_NOTCHECKED
  !define MUI_FINISHPAGE_RUN_FUNCTION "LaunchRetailOSPreview"
  !insertmacro MUI_PAGE_FINISH

Function LaunchRetailOSPreview
  ReadEnvStr $1 "RETAILOS_DATA_DIR"
  StrCpy $2 ""
  ${If} $1 != ""
    StrCpy $2 '$\"--workspace=$1$\"'
  ${EndIf}
  ${StdUtils.ExecShellAsUser} $0 "$launchLink" "open" "$2"
FunctionEnd
!macroend
!endif
