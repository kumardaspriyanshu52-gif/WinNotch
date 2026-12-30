' WinNotch hidden launcher - double-click to start WinNotch without a console window.
Option Explicit
Dim fso, shell, here, pythonw, mainpy, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Python\pythoncore-3.14-64\pythonw.exe"
mainpy = here & "\main.py"

If Not fso.FileExists(pythonw) Then
    ' Fall back to pythonw.exe on PATH if the runtime lives somewhere else.
    pythonw = "pythonw.exe"
End If

cmd = """" & pythonw & """ """ & mainpy & """"
' Launch hidden (window style 0) and don't wait for it to exit.
shell.Run cmd, 0, False
