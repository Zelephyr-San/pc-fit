; PC Fit by Zéléphyr - installateur (version 0.2)
; Se compile avec Inno Setup 6 : c'est construire.bat qui s'en occupe.
; Résultat : Installateur\PC_Fit_Beta_0.9_Setup.exe

#define Nom "PC Fit"
#define Version "0.9"
#define Editeur "Zéléphyr"

[Setup]
; Cet identifiant ne doit JAMAIS changer : c'est lui qui permet aux
; prochaines versions de remplacer celle-ci au lieu de s'installer à côté.
AppId={{6D6AF2EC-53F5-404A-9344-72BB9276A79D}
AppName={#Nom}
AppVersion={#Version} bêta
AppVerName={#Nom} {#Version} bêta
AppPublisher={#Editeur}
; Dossier proposé, que l'utilisateur peut changer (n'importe quel disque)
DefaultDirName={autopf}\{#Nom}
DisableDirPage=no
DefaultGroupName={#Nom}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=Installateur
OutputBaseFilename=PC_Fit_Beta_{#Version}_Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#Nom} {#Version} bêta
UninstallDisplayIcon={app}\{#Nom}.exe
; Si PC Fit est ouvert pendant une mise à jour, l'installateur propose de le fermer
CloseApplications=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "bureau"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"

[Files]
Source: "dist\PC Fit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#Nom}"; Filename: "{app}\{#Nom}.exe"
Name: "{group}\Désinstaller {#Nom}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#Nom}"; Filename: "{app}\{#Nom}.exe"; Tasks: bureau

[Run]
; shellexec : PC Fit demande les droits administrateur, il faut donc le lancer
; comme un double-clic (sinon erreur 740 « nécessite une élévation »).
Filename: "{app}\{#Nom}.exe"; Description: "Lancer {#Nom}"; Flags: nowait postinstall skipifsilent shellexec

[Code]
// À la désinstallation : on demande avant d'effacer ce que PC Fit a créé
// (rapports, check-ups, réglages). « Non » est le choix par défaut.
// On n'efface que ces éléments-là, jamais le dossier entier, au cas où
// PC Fit aurait été installé dans un dossier qui contient autre chose.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Dossier: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Dossier := ExpandConstant('{app}');
    if (not UninstallSilent) and
       (MsgBox('Supprimer aussi vos rapports et check-ups ?' + #13#10 + #13#10 +
               'Ils sont dans : ' + Dossier,
               mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES) then
    begin
      DelTree(Dossier + '\Rapports', True, True, True);
      DelTree(Dossier + '\Historique', True, True, True);
      DeleteFile(Dossier + '\parametres.json');
      DeleteFile(Dossier + '\actions.json');
      DeleteFile(Dossier + '\maintenance_rapide.json');
      RemoveDir(Dossier);
    end;
  end;
end;
