Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = dir & "\.venv\Scripts\pythonw.exe"
script = dir & "\assistente.py"

If Not fso.FileExists(pythonw) Then
    MsgBox "Ambiente Python nao encontrado. Execute instalar.bat primeiro.", vbExclamation, "Assistente de NFS-e"
    WScript.Quit 1
End If

sh.CurrentDirectory = dir
sh.Run """" & pythonw & """ """ & script & """", 0, False
