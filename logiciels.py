"""Logiciels installés : liste et tri par disque (version 0.6).

La première partie fait le travail. La seconde (« L'écran ») affiche
les onglets, le tableau et la file de désinstallation dans la fenêtre
de PC Fit.

La liste vient de deux endroits, comme « Applications installées » des
Paramètres de Windows :
  - le registre, pour les logiciels classiques (WinRAR, Steam...) ;
  - Windows lui-même, pour les applications du Microsoft Store
    (Calculatrice, Photos...), demandées avec PowerShell.

Seuls les disques internes (SATA, NVMe...) ont un onglet : les disques
et clés USB n'en ont pas.

Il désinstalle aussi les logiciels choisis, un par un (10 au maximum).
"""

import base64
import ctypes
import json
import os
import re
import subprocess
import threading
import time
import tkinter as tk
import winreg
from datetime import datetime
from tkinter import messagebox, ttk

from disques import BRANCHEMENTS_USB, nom_volume
from outils import (
    FOND, JAUNE, ORANGE, ROUGE, TEXTE, VERT,
    ecrire_rapport, en_taille, fenetre_message, image_cadenas, lancer_commande,
    message, titre,
)

# Les trois endroits du registre où Windows range les logiciels installés :
# pour tout l'ordinateur (version 64 bits et version 32 bits) et pour
# l'utilisateur seulement.
EMPLACEMENTS = [
    (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
    (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
    (winreg.HKEY_CURRENT_USER, 0),
]
CLE_DESINSTALLATION = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"

# Dossiers qui ne disent PAS où le logiciel est installé : Windows y garde
# des copies des installateurs, souvent sur C: même si le logiciel est
# ailleurs. Un chemin qui passe par là ne compte pas.
DOSSIERS_TROMPEURS = (
    "\\windows\\installer\\",
    "\\windows\\system32\\",
    "\\windows\\syswow64\\",
    "\\package cache\\",
    "\\installshield installation information\\",
    "\\temp\\",
)

INCONNU = "INCONNU"


# ---------- Lecture du registre ----------

def lire_valeur(cle, nom):
    # Renvoie la valeur demandée, ou None si elle n'existe pas
    try:
        valeur, _ = winreg.QueryValueEx(cle, nom)
        return valeur
    except OSError:
        return None


def est_cache(cle, nom):
    # Renvoie True pour ce que Windows ne montre pas dans sa propre liste :
    # composants du système, mises à jour, correctifs...
    if lire_valeur(cle, "SystemComponent") == 1:
        return True
    if lire_valeur(cle, "ParentKeyName"):
        return True  # une mise à jour d'un autre logiciel
    if str(lire_valeur(cle, "ReleaseType") or "").lower() in (
        "update", "hotfix", "security update",
    ):
        return True
    if re.search(r"\(KB\d+\)", nom):
        return True  # mise à jour Windows, ex. « ... (KB5031234) »
    return False


def lire_registre():
    # Renvoie la liste brute des logiciels : un dictionnaire par logiciel
    logiciels = []
    for racine, vue in EMPLACEMENTS:
        try:
            dossier = winreg.OpenKey(
                racine, CLE_DESINSTALLATION, 0, winreg.KEY_READ | vue
            )
        except OSError:
            continue
        with dossier:
            for numero in range(winreg.QueryInfoKey(dossier)[0]):
                try:
                    sous_cle = winreg.EnumKey(dossier, numero)
                    cle = winreg.OpenKey(dossier, sous_cle)
                except OSError:
                    continue
                with cle:
                    nom = str(lire_valeur(cle, "DisplayName") or "").strip()
                    desinstaller = lire_valeur(cle, "UninstallString")
                    # Sans nom ou sans désinstalleur, Windows ne l'affiche pas
                    if not nom or not desinstaller or est_cache(cle, nom):
                        continue
                    logiciels.append({
                        "source": "registre",
                        "nom": nom,
                        "editeur": str(lire_valeur(cle, "Publisher") or "").strip(),
                        "version": str(lire_valeur(cle, "DisplayVersion") or "").strip(),
                        "taille_ko": lire_valeur(cle, "EstimatedSize"),
                        "dossier": str(lire_valeur(cle, "InstallLocation") or ""),
                        "icone": str(lire_valeur(cle, "DisplayIcon") or ""),
                        "desinstaller": str(desinstaller),
                        # Où il est rangé dans le registre : sert à vérifier,
                        # après la désinstallation, qu'il a bien disparu
                        "registre": (racine, vue, sous_cle),
                    })
    return logiciels


# ---------- Où est installé chaque logiciel ? ----------

def extraire_chemin(texte):
    # Sort un chemin d'une valeur du registre, par exemple :
    #   "C:\Program Files\WinRAR\uninstall.exe" /S  ->  C:\Program Files\WinRAR\uninstall.exe
    #   D:\Jeux\Jeu\jeu.exe,0                       ->  D:\Jeux\Jeu\jeu.exe
    # Renvoie "" si on ne trouve pas de chemin avec une lettre de disque.
    texte = os.path.expandvars(texte.strip())
    if texte.startswith('"'):
        texte = texte[1:].split('"')[0]
    else:
        trouve = re.match(
            r"[A-Za-z]:\\.*?\.(?:exe|ico|dll)\b", texte, re.IGNORECASE
        )
        if trouve:
            texte = trouve.group(0)
        else:
            texte = texte.split(",")[0]
    texte = texte.strip()
    if re.match(r"^[A-Za-z]:\\", texte):
        return texte
    return ""


def est_trompeur(chemin):
    chemin = chemin.lower()
    return any(dossier in chemin for dossier in DOSSIERS_TROMPEURS)


def emplacement(logiciel):
    # Renvoie le chemin qui dit où le logiciel est installé, ou "".
    # On essaie dans l'ordre : le dossier d'installation (le plus sûr),
    # puis l'icône, puis le désinstalleur.
    for champ in ("dossier", "icone", "desinstaller"):
        chemin = extraire_chemin(logiciel[champ])
        if chemin and not est_trompeur(chemin):
            return chemin
    return ""


# ---------- Ce dont Windows a besoin (cadenas rouge) ----------

# Règle : le cadenas rouge, UNIQUEMENT pour ce qui est collé à Windows,
# c'est-à-dire ce qu'on ne peut pas enlever sans abîmer Windows.
# Tout le reste reste désinstallable, volontairement :
#   - les pilotes (NVIDIA, AMD, Intel, Realtek...), pour pouvoir revenir
#     à une ancienne version si une mise à jour pose problème ;
#   - Visual C++, DirectX, .NET : des briques pour les jeux et logiciels ;
#   - les jeux et leurs lanceurs (Steam, Epic, Battle.net, EA...).

# Logiciels classiques protégés : (motif cherché dans le nom, raison).
# Le motif est une « expression régulière » : ^ = début, $ = fin du nom.
PROTEGES_REGISTRE = [
    (r"WebView2",
     "Windows s'en sert pour afficher certains de ses propres écrans."),
    (r"^Microsoft Edge$",
     "Navigateur intégré à Windows : Windows s'en sert lui-même."),
]

# Applications du Store protégées : (début du nom technique, raison)
PROTEGES_STORE = [
    ("Microsoft.WindowsStore", "Le Microsoft Store : sans lui, plus d'installation d'applications."),
    ("Microsoft.StorePurchaseApp", "Sert aux achats et installations du Microsoft Store."),
    ("Microsoft.DesktopAppInstaller", "winget : PC Fit en a besoin pour les mises à jour des logiciels."),
    ("Microsoft.SecHealthUI", "Sécurité Windows : l'antivirus et la protection du PC."),
]
RAISON_WINDOWS = "Fait partie de Windows : Windows interdit de le désinstaller."


def protection(logiciel):
    # Renvoie la raison pour laquelle le logiciel est protégé, ou "" s'il
    # peut être désinstallé.
    nom = logiciel["nom"]
    if logiciel["source"] == "store":
        if logiciel.get("bloque"):
            return RAISON_WINDOWS
        for debut, raison in PROTEGES_STORE:
            if logiciel.get("nom_paquet", "").startswith(debut):
                return raison
        return ""
    for motif, raison in PROTEGES_REGISTRE:
        if re.search(motif, nom, re.IGNORECASE):
            return raison
    return ""


# ---------- Applications du Microsoft Store et disques internes ----------

# Petit script PowerShell qui renvoie, en une seule fois :
#   - Disques : pour chaque lettre, le branchement (SATA, NVMe, USB...)
#   - Store   : les applications du Store, avec leur vrai nom en français
# On laisse de côté ce que Windows cache aussi dans sa liste : les
# bibliothèques (« frameworks »), les packs de langue et les pièces du système.
SCRIPT_STORE = r"""
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$disques = foreach ($partition in Get-Partition) {
    if ("$($partition.DriveLetter)" -notmatch '^[A-Z]$') { continue }
    [pscustomobject]@{
        Lettre      = "$($partition.DriveLetter)"
        Branchement = "$(($partition | Get-Disk).BusType)"
    }
}

# Paquets que Windows lui-même interdit de désinstaller
$bloques = @()
try { $bloques = @(Get-AppxPackage | Where-Object { $_.NonRemovable } | ForEach-Object { $_.PackageFullName }) } catch { }

$store = @()
try {
    $null = [Windows.Management.Deployment.PackageManager,Windows.Management.Deployment,ContentType=WindowsRuntime]
    $gestionnaire = New-Object Windows.Management.Deployment.PackageManager
    $store = foreach ($paquet in $gestionnaire.FindPackagesForUser('')) {
        try {
            if ($paquet.IsFramework -or $paquet.IsResourcePackage) { continue }
            if ("$($paquet.SignatureKind)" -eq 'System') { continue }
            $nom = "$($paquet.DisplayName)"
            if (-not $nom -or $nom -like 'ms-resource:*') { continue }
            $v = $paquet.Id.Version
            $dossier = ''
            try { $dossier = "$($paquet.InstalledLocation.Path)" } catch { }
            [pscustomobject]@{
                Nom     = $nom
                Editeur = "$($paquet.PublisherDisplayName)"
                Version = "$($v.Major).$($v.Minor).$($v.Build).$($v.Revision)"
                Dossier = $dossier
                Paquet  = "$($paquet.Id.FullName)"
                NomPaquet = "$($paquet.Id.Name)"
                Bloque  = ($bloques -contains $paquet.Id.FullName)
            }
        } catch { }
    }
} catch { }

ConvertTo-Json -Compress -Depth 3 -InputObject ([pscustomobject]@{
    Disques = @($disques)
    Store   = @($store)
})
"""


def interroger_windows():
    # Lance le script PowerShell. Renvoie (branchements, applis du Store) :
    #   branchements : {lettre: "SATA" / "NVME" / "USB"...}
    #   applis       : liste de dictionnaires, comme ceux du registre
    # Si PowerShell ne répond pas, renvoie ({}, []).
    script = base64.b64encode(SCRIPT_STORE.encode("utf-16-le")).decode("ascii")
    try:
        code, sortie = lancer_commande(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-EncodedCommand", script]
        )
        # On ne garde que la partie JSON, entre le premier { et le dernier }
        debut, fin = sortie.find("{"), sortie.rfind("}")
        donnees = json.loads(sortie[debut:fin + 1])
    except Exception:
        return {}, []

    branchements = {}
    for disque in donnees.get("Disques") or []:
        lettre = str(disque.get("Lettre", "")).strip().upper()
        branchements[lettre] = str(disque.get("Branchement", "")).strip().upper()

    applis = []
    for appli in donnees.get("Store") or []:
        applis.append({
            "source": "store",
            "nom": str(appli.get("Nom", "")).strip(),
            "editeur": str(appli.get("Editeur", "")).strip(),
            "version": str(appli.get("Version", "")).strip(),
            "taille_ko": None,  # Windows ne la donne pas facilement
            "dossier": str(appli.get("Dossier", "")),
            "icone": "",
            "desinstaller": "",
            "paquet": str(appli.get("Paquet", "")),  # servira à l'étape 2
            "nom_paquet": str(appli.get("NomPaquet", "")),
            "bloque": bool(appli.get("Bloque")),
        })
    return branchements, applis


def lettres_disques(branchements):
    # Lettres des disques internes seulement : disques fixes pour Windows,
    # et pas branchés en USB. Les clés et disques USB n'ont pas d'onglet.
    # Si PowerShell n'a rien dit (branchements vide), on garde les disques
    # fixes : un disque USB pourrait alors apparaître, mais rien ne manque.
    lettres = []
    for numero in range(26):
        lettre = chr(ord("A") + numero)
        # 3 = disque fixe (2 = clé USB, 5 = CD, 4 = réseau...)
        if ctypes.windll.kernel32.GetDriveTypeW(f"{lettre}:\\") != 3:
            continue
        if branchements.get(lettre) in BRANCHEMENTS_USB:
            continue
        lettres.append(lettre)
    return lettres


def titre_onglet(lettre):
    # Titre court pour l'onglet, ex. « C: Windows »
    nom = nom_volume(lettre)
    return f"{lettre}: {nom}" if nom else f"Disque {lettre}:"


# ---------- Le travail complet ----------

def logiciels_par_disque():
    # Cherche les logiciels et les range par disque.
    # Renvoie (onglets, total, chemin du rapport). onglets est une liste de
    # (clé, titre, logiciels) : une entrée par disque, puis « Inconnu ».
    # Chaque logiciel est un dictionnaire avec en plus « emplacement »
    # (chemin trouvé ou ""), « taille » (texte prêt à afficher) et
    # « protege » (raison du cadenas, ou "" si on peut le désinstaller).
    branchements, applis_store = interroger_windows()
    lettres = lettres_disques(branchements)
    rangement = {lettre: [] for lettre in lettres}
    rangement[INCONNU] = []

    registre = lire_registre()
    noms_registre = {l["nom"].casefold() for l in registre}
    # Une appli du Store déjà présente dans le registre n'est pas comptée deux fois
    applis_store = [a for a in applis_store if a["nom"].casefold() not in noms_registre]

    deja_vus = set()
    tous = registre + applis_store
    for logiciel in sorted(tous, key=lambda l: l["nom"].casefold()):
        # Le même logiciel peut apparaître deux fois (32 et 64 bits)
        signature = (logiciel["nom"].casefold(), logiciel["version"])
        if signature in deja_vus:
            continue
        deja_vus.add(signature)

        chemin = emplacement(logiciel)
        logiciel["emplacement"] = chemin
        logiciel["protege"] = protection(logiciel)
        taille = logiciel["taille_ko"]
        logiciel["taille"] = (
            en_taille(taille * 1024) if isinstance(taille, int) and taille > 0 else ""
        )
        lettre = chemin[0].upper() if chemin else INCONNU
        # Un disque USB, débranché ou inconnu : rangé dans « Inconnu »
        rangement.get(lettre, rangement[INCONNU]).append(logiciel)

    onglets = [(lettre, titre_onglet(lettre), rangement[lettre]) for lettre in lettres]
    onglets.append((INCONNU, "Inconnu", rangement[INCONNU]))
    total = sum(len(liste) for _, _, liste in onglets)
    return onglets, total, ecrire_rapport_logiciels(onglets, total)


def ecrire_rapport_logiciels(onglets, total):
    lignes = [
        f"Logiciels installés - {datetime.now():%d/%m/%Y %H:%M}",
        f"{total} logiciel(s) trouvé(s)\n",
    ]
    for _, nom_onglet, liste in onglets:
        lignes.append(f"===== {nom_onglet} : {len(liste)} logiciel(s) =====")
        for logiciel in liste:
            cadenas = "[PROTÉGÉ] " if logiciel["protege"] else ""
            lignes.append(
                f"{cadenas}{logiciel['nom']} | {logiciel['editeur']} | "
                f"{logiciel['version']} | {logiciel['taille']} | "
                f"{logiciel['emplacement'] or 'emplacement inconnu'}"
            )
        lignes.append("")
    return ecrire_rapport("Logiciels", "\n".join(lignes))


# ======================================================================
# Désinstallation
# ======================================================================

MAXIMUM_FILE = 10            # 10 logiciels au plus dans une file d'attente
DUREE_MAX_SECONDES = 30 * 60  # on n'attend jamais plus de 30 minutes un logiciel

# Codes de fin de msiexec (installateur de Windows) qu'on sait expliquer
CODES_MSI = {
    1602: "La désinstallation a été annulée.",
    1603: "Le désinstalleur a rencontré une erreur.",
    1618: "Une autre installation était déjà en cours sur le PC.",
}
CODES_MSI_REDEMARRAGE = (1641, 3010)  # réussi, mais il faut redémarrer
CODE_MSI_DEJA_PARTI = 1605           # le logiciel n'était déjà plus là

RAISON_RESTE = (
    "Le logiciel est toujours là : la fenêtre du désinstalleur a sans "
    "doute été fermée ou annulée, ou le logiciel était encore ouvert."
)


def encore_installe(logiciel):
    # True si le logiciel est toujours dans la liste de Windows
    racine, vue, sous_cle = logiciel["registre"]
    try:
        cle = winreg.OpenKey(
            racine, f"{CLE_DESINSTALLATION}\\{sous_cle}", 0, winreg.KEY_READ | vue
        )
    except OSError:
        return False
    cle.Close()
    return True


def code_msi(logiciel):
    # Si le logiciel s'enlève avec msiexec, renvoie son code {…}, sinon ""
    if "msiexec" not in logiciel["desinstaller"].lower():
        return ""
    for texte in (logiciel["desinstaller"], logiciel["registre"][2]):
        trouve = re.search(r"\{[0-9A-Fa-f\-]{36}\}", texte)
        if trouve:
            return trouve.group(0)
    return ""


# --- Attendre la fin d'un désinstalleur ET de tout ce qu'il a lancé ---
# Beaucoup de désinstalleurs se copient ailleurs, se relancent puis se
# ferment tout de suite. Pour ne pas passer au suivant trop tôt, on les met
# dans une « boîte » de Windows (un job) : tout ce qu'ils lancent y entre
# aussi, et on attend que la boîte soit vide.

class InfosBoite(ctypes.Structure):
    # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, décrite par Microsoft
    _fields_ = [
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", ctypes.c_uint32),
        ("TotalProcesses", ctypes.c_uint32),
        ("ActiveProcesses", ctypes.c_uint32),
        ("TotalTerminatedProcesses", ctypes.c_uint32),
    ]


def lancer_et_attendre(commande):
    # Lance le désinstalleur et attend qu'il ait fini, lui et ce qu'il a
    # lancé. Renvoie le code de fin (ou None si on a attendu trop longtemps).
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.QueryInformationJobObject.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.c_void_p,
    ]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

    boite = kernel32.CreateJobObjectW(None, None)
    processus = subprocess.Popen(commande)
    dans_boite = bool(boite) and kernel32.AssignProcessToJobObject(
        boite, int(processus._handle)
    )
    debut = time.time()
    try:
        if not dans_boite:
            processus.wait(timeout=DUREE_MAX_SECONDES)
            return processus.returncode
        infos = InfosBoite()
        while time.time() - debut < DUREE_MAX_SECONDES:
            ok = kernel32.QueryInformationJobObject(
                boite, 1, ctypes.byref(infos), ctypes.sizeof(infos), None
            )
            if not ok or infos.ActiveProcesses == 0:
                processus.wait()
                return processus.returncode
            time.sleep(1)
        return None
    except subprocess.TimeoutExpired:
        return None
    finally:
        if boite:
            kernel32.CloseHandle(boite)


def desinstaller_classique(logiciel):
    # Logiciel du registre. Renvoie (réussi, détail).
    guid = code_msi(logiciel)
    if guid:
        # Installateur de Windows : petite barre, aucune question
        code = lancer_et_attendre(
            ["msiexec.exe", "/x", guid, "/passive", "/norestart"]
        )
        if code in CODES_MSI_REDEMARRAGE:
            return True, "désinstallé, redémarrage conseillé"
        if code in (0, CODE_MSI_DEJA_PARTI):
            return True, "désinstallé"
        if code is None:
            return False, "Le désinstalleur a mis trop longtemps (plus de 30 minutes)."
        if code in CODES_MSI:
            return False, CODES_MSI[code]
        # Autre code : on regarde simplement s'il est parti
    else:
        # Son propre désinstalleur, avec sa fenêtre
        commande = os.path.expandvars(logiciel["desinstaller"])
        try:
            code = lancer_et_attendre(commande)
        except OSError:
            return False, "Le désinstalleur de ce logiciel est introuvable."
        if code is None:
            return False, "Le désinstalleur a mis trop longtemps (plus de 30 minutes)."

    # Certains effacent leur trace à la toute fin : on leur laisse 15 secondes
    for _ in range(15):
        if not encore_installe(logiciel):
            return True, "désinstallé"
        time.sleep(1)
    return False, RAISON_RESTE


def desinstaller_store(logiciel):
    # Application du Microsoft Store. Renvoie (réussi, détail).
    paquet = logiciel.get("paquet", "")
    if not re.fullmatch(r"[\w.\-~]+", paquet):
        return False, "Nom d'application du Store non reconnu."
    code, sortie = lancer_commande([
        "powershell", "-NoProfile", "-NonInteractive", "-Command",
        f"Remove-AppxPackage -Package '{paquet}' -ErrorAction Stop",
    ])
    if code == 0:
        return True, "désinstallé"
    return False, "Windows a refusé de désinstaller cette application."


def desinstaller_selection(choix, avant=None, apres=None):
    # Désinstalle les logiciels choisis, UN PAR UN, et écrit le rapport.
    # choix : liste de logiciels (dictionnaires de logiciels_par_disque).
    # avant(numero, total, logiciel, avec_fenetre) avant chaque logiciel,
    # apres(numero, total, logiciel, réussi, détail) juste après.
    # Renvoie (réussis, échecs, redémarrage conseillé, chemin du rapport).
    # échecs : liste de (nom, raison).
    choix = choix[:MAXIMUM_FILE]  # garde-fou : jamais plus de 10
    total = len(choix)
    lignes = [f"Désinstallation - {datetime.now():%d/%m/%Y %H:%M}\n"]
    reussis, echecs, redemarrage = 0, [], False

    for numero, logiciel in enumerate(choix, start=1):
        nom = logiciel["nom"]
        # Garde-fou : on revérifie le cadenas juste avant d'agir
        raison_cadenas = protection(logiciel)
        avec_fenetre = logiciel["source"] == "registre" and not code_msi(logiciel)
        if avant:
            avant(numero, total, logiciel, avec_fenetre)

        if raison_cadenas:
            reussi, detail = False, f"Protégé : {raison_cadenas}"
        else:
            try:
                if logiciel["source"] == "store":
                    reussi, detail = desinstaller_store(logiciel)
                else:
                    reussi, detail = desinstaller_classique(logiciel)
            except Exception as erreur:
                reussi, detail = False, f"Erreur inattendue : {erreur}"

        if reussi:
            reussis += 1
            redemarrage = redemarrage or "redémarrage" in detail
        else:
            echecs.append((nom, detail))
        lignes.append(f"{'OK   ' if reussi else 'ÉCHEC'} | {nom} | {detail}")
        if apres:
            apres(numero, total, logiciel, reussi, detail)

    lignes.insert(1, f"{reussis} logiciel(s) désinstallé(s) sur {total}.\n")
    chemin = ecrire_rapport("Desinstallation", "\n".join(lignes) + "\n")
    return reussis, echecs, redemarrage, chemin


# =====================================================================
# L'écran « Logiciels installés »
# =====================================================================

# Colonnes du tableau : (clé, titre, largeur)
COLONNES = [
    ("nom", "Nom", 330),
    ("editeur", "Éditeur", 220),
    ("version", "Version", 120),
    ("taille", "Taille", 90),
    ("emplacement", "Emplacement", 380),
]
# Colonnes sur lesquelles on peut cliquer pour trier
COLONNES_TRIABLES = ("nom", "editeur", "taille")


def ecran(app):
    # Lance la recherche des logiciels, sans rien désinstaller
    app.vider_zone()
    app.demarrer("Recherche des logiciels installés...", True, "logiciels")

    def tache():
        try:
            onglets, total, _ = logiciels_par_disque()
            erreur = None
        except Exception as e:
            onglets, total, erreur = [], 0, str(e)
            ecrire_rapport("Erreur", f"Erreur : {e}\n")
        app.fenetre.after(0, lambda: EcranLogiciels(app, onglets, total, erreur))

    threading.Thread(target=tache, daemon=True).start()


class EcranLogiciels:
    # L'écran de la liste. Il retient les logiciels cochés, tous onglets
    # confondus, dans l'ordre des clics :
    # {numéro du logiciel: (logiciel, tableau, ligne)}

    def __init__(self, app, onglets, total, erreur):
        self.app = app
        self.selection = {}
        app.arreter()
        app.vider_zone()
        app.bouton_retour()

        if erreur:
            message(app.zone, "La recherche des logiciels n'a pas fonctionné.")
            app.etat.config(text="Erreur : voir le rapport")
            return

        proteges = sum(1 for _, _, liste in onglets for l in liste if l["protege"])
        app.etat.config(
            text=f"{total} logiciel(s) trouvé(s), dont {proteges} protégé(s)"
        )
        titre(app.zone, "Logiciels installés, rangés par disque")
        tk.Label(
            app.zone, image=image_cadenas(), compound="left",
            text="  En rouge avec un cadenas : nécessaire à Windows, "
                 "ne peut pas être désinstallé. Cliquez dessus pour savoir pourquoi.",
            font=("Segoe UI", 9), fg=ROUGE, bg=FOND,
        ).pack()
        tk.Label(
            app.zone,
            text="Cliquez sur un logiciel pour le cocher (10 au maximum). "
                 "Pour trier, cliquez sur « Nom », « Éditeur » ou « Taille » "
                 "(un deuxième clic inverse l'ordre).",
            font=("Segoe UI", 9, "italic"), fg=TEXTE, bg=FOND,
        ).pack(pady=(0, 6))

        # En bas : compteur et boutons (placés avant les onglets pour
        # qu'ils gardent toujours leur place)
        bas = tk.Frame(app.zone, bg=FOND)
        bas.pack(side="bottom", pady=(4, 0))
        self.compteur = tk.Label(bas, font=("Segoe UI", 11), fg=TEXTE, bg=FOND)
        self.compteur.pack(side="left", padx=10)
        tk.Button(
            bas, text="Tout décocher", command=self.tout_decocher,
        ).pack(side="left", padx=5)
        tk.Button(
            bas, text="Désinstaller la sélection",
            font=("Segoe UI", 11, "bold"), command=self.lancer_desinstallation,
        ).pack(side="left", padx=15)
        self.maj_compteur()

        carnet = ttk.Notebook(app.zone)
        carnet.pack(fill="both", expand=True, padx=20, pady=(0, 5))
        for cle, nom_onglet, liste in onglets:
            page = tk.Frame(carnet, bg=FOND)
            carnet.add(page, text=f"{nom_onglet} ({len(liste)})")
            self.remplir_onglet(page, cle, liste)

    def remplir_onglet(self, page, cle, liste):
        if cle == INCONNU:
            tk.Label(
                page,
                text="Ces logiciels n'indiquent pas où ils sont installés, "
                     "ou sont sur un disque USB ou débranché.",
                font=("Segoe UI", 9, "italic"), fg=ORANGE, bg=FOND,
            ).pack(anchor="w", pady=(6, 2))
        if not liste:
            tk.Label(
                page, text="Aucun logiciel trouvé sur ce disque.",
                font=("Segoe UI", 11), fg=TEXTE, bg=FOND,
            ).pack(pady=30)
            return

        cadre = tk.Frame(page, bg=FOND)
        cadre.pack(fill="both", expand=True, pady=(6, 0))
        cles = [c for c, _, _ in COLONNES]
        # « tree headings » : une petite colonne à gauche (#0) pour le cadenas
        # Colonne « case » : ☐ / ☑ pour cocher (vide pour les protégés)
        tableau = ttk.Treeview(cadre, columns=["case"] + cles, show="tree headings")
        tableau.heading("case", text="")
        tableau.column("case", width=36, minwidth=36, anchor="center", stretch=False)
        tableau.heading("#0", text="")
        tableau.column("#0", width=34, minwidth=34, stretch=False)
        tableau.tag_configure("protege", foreground=ROUGE)
        # La liste arrive déjà triée par nom, de A à Z
        etat = {"colonne": "nom", "inverse": False}
        donnees = {}
        for c, texte, largeur in COLONNES:
            if c == "nom":
                texte += "  ▲"
            tableau.heading(c, text=texte, anchor="w")
            if c in COLONNES_TRIABLES:
                tableau.heading(
                    c, command=lambda c=c: trier(tableau, donnees, c, etat),
                )
            tableau.column(c, width=largeur, anchor="w", stretch=(c == "emplacement"))
        defilement = ttk.Scrollbar(cadre, command=tableau.yview)
        tableau.configure(yscrollcommand=defilement.set)
        tableau.pack(side="left", fill="both", expand=True)
        defilement.pack(side="right", fill="y")

        raisons = {}
        for logiciel in liste:
            if logiciel["protege"]:
                valeurs = [""] + [logiciel[c] for c in cles]
                ligne = tableau.insert(
                    "", "end", values=valeurs,
                    image=image_cadenas(), tags=("protege",),
                )
                raisons[ligne] = (logiciel["nom"], logiciel["protege"])
            else:
                valeurs = ["☐"] + [logiciel[c] for c in cles]
                ligne = tableau.insert("", "end", values=valeurs)
            donnees[ligne] = logiciel
        tableau.bind(
            "<ButtonRelease-1>",
            lambda e: self.clic(e, tableau, donnees, raisons),
        )

    def clic(self, evenement, tableau, donnees, raisons):
        # Un clic sur une ligne :
        #   - logiciel protégé : on explique pourquoi il est verrouillé ;
        #   - sinon : on coche ou décoche sa case (10 au maximum).
        if tableau.identify_region(evenement.x, evenement.y) not in ("cell", "tree"):
            return  # clic sur un titre de colonne (tri) ou dans le vide
        ligne = tableau.identify_row(evenement.y)
        if not ligne:
            return
        if ligne in raisons:
            nom, raison = raisons[ligne]
            messagebox.showinfo(
                "PC Fit",
                f"{nom}\n\n🔒 Protégé : {raison}\n\n"
                "PC Fit ne le désinstallera pas. Si vous en avez vraiment "
                "besoin, passez par les Paramètres de Windows "
                "(Applications installées).",
            )
            return

        logiciel = donnees[ligne]
        cle = id(logiciel)
        if cle in self.selection:
            del self.selection[cle]
            tableau.set(ligne, "case", "☐")
        else:
            if len(self.selection) >= MAXIMUM_FILE:
                messagebox.showwarning(
                    "PC Fit",
                    f"Vous avez déjà choisi {MAXIMUM_FILE} logiciels : "
                    "c'est le maximum pour une file d'attente.\n\n"
                    "Lancez d'abord cette désinstallation, puis revenez "
                    "choisir les suivants.",
                )
                return
            self.selection[cle] = (logiciel, tableau, ligne)
            tableau.set(ligne, "case", "☑")
        self.maj_compteur()

    def maj_compteur(self):
        nombre = len(self.selection)
        self.compteur.config(
            text=f"{nombre} / {MAXIMUM_FILE} sélectionné(s)",
            fg=ORANGE if nombre == MAXIMUM_FILE else TEXTE,
        )

    def tout_decocher(self):
        for _, tableau, ligne in self.selection.values():
            tableau.set(ligne, "case", "☐")
        self.selection = {}
        self.maj_compteur()

    def lancer_desinstallation(self):
        choix = [logiciel for logiciel, _, _ in self.selection.values()]
        if not choix:
            messagebox.showwarning("PC Fit", "Cochez au moins un logiciel.")
            return
        liste = "\n".join(f"  •  {logiciel['nom']}" for logiciel in choix)
        if not messagebox.askyesno(
            "PC Fit",
            f"Désinstaller ces {len(choix)} logiciel(s) ?\n\n{liste}\n\n"
            "Une désinstallation ne peut pas être annulée.\n"
            "Ils seront enlevés un par un. Si la fenêtre d'un désinstalleur "
            "s'ouvre, répondez-lui : PC Fit attend que vous ayez fini.",
            icon="warning",
        ):
            return
        desinstaller(self.app, choix)


def trier(tableau, donnees, colonne, etat):
    # Trie le tableau quand on clique sur le titre d'une colonne.
    # Premier clic : A → Z (nom, éditeur) ou du plus grand au plus petit
    # (taille). Un deuxième clic sur la même colonne inverse l'ordre.
    # donnees : {ligne du tableau: logiciel}
    # etat : {"colonne": colonne triée, "inverse": ordre inversé ?}
    if etat["colonne"] == colonne:
        inverse = not etat["inverse"]
    else:
        inverse = colonne == "taille"  # la taille commence par les plus gros
    etat["colonne"], etat["inverse"] = colonne, inverse

    def valeur(ligne):
        logiciel = donnees[ligne]
        if colonne == "taille":
            taille = logiciel["taille_ko"]
            return taille if isinstance(taille, int) and taille > 0 else None
        return logiciel[colonne].casefold() or None

    def par_nom(ligne):
        return donnees[ligne]["nom"].casefold()

    # Les lignes sans valeur (taille ou éditeur inconnu) vont toujours à la fin
    remplies = [l for l in donnees if valeur(l) is not None]
    vides = [l for l in donnees if valeur(l) is None]
    remplies.sort(key=par_nom)  # à valeur égale, ordre alphabétique
    remplies.sort(key=valeur, reverse=inverse)
    vides.sort(key=par_nom)

    for position, ligne in enumerate(remplies + vides):
        tableau.move(ligne, "", position)
    tableau.yview_moveto(0)

    # Petite flèche dans le titre de la colonne triée
    for c, texte, _ in COLONNES:
        if c == colonne:
            texte += "  ▼" if inverse else "  ▲"
        tableau.heading(c, text=texte)


def desinstaller(app, choix):
    # Lance la file de désinstallation et affiche sa checklist
    total = len(choix)

    def preparer():
        app.creer_checklist(
            "File d'attente des désinstallations",
            [(numero, f"{logiciel['nom']} : en attente")
             for numero, logiciel in enumerate(choix, start=1)],
        )

    def avant(numero, total, logiciel, avec_fenetre):
        nom = logiciel["nom"]
        app.fenetre.after(
            0, lambda: app.etat.config(text=f"{numero}/{total} : {nom}")
        )
        if avec_fenetre:
            texte = f"▶  {nom} : répondez dans la fenêtre du désinstalleur..."
        else:
            texte = f"▶  {nom} : désinstallation en cours..."
        app.changer_ligne(numero, texte, JAUNE)

    def apres(numero, total, logiciel, reussi, detail):
        nom = logiciel["nom"]
        if reussi:
            app.changer_ligne(numero, f"✔  {nom} : {detail}", VERT)
        else:
            app.changer_ligne(numero, f"✖  {nom} : échec", ROUGE)
        app.progression(numero * 100 / total)

    app.en_arriere_plan(
        "Désinstallation des logiciels en cours...", False, "desinstallation",
        lambda: desinstaller_selection(choix, avant, apres),
        preparer,
        a_la_fin=lambda resultat: fin_desinstallation(app, resultat, total),
    )


def fin_desinstallation(app, resultat, total):
    reussis, echecs, redemarrage, chemin = resultat
    app.arreter()
    app.barre.config(value=100)
    app.etat.config(text=f"{reussis} logiciel(s) désinstallé(s) sur {total}")

    if echecs:
        titre_boite = "⚠  Certains logiciels n'ont pas pu être désinstallés"
        couleur = ORANGE
        texte = f"{reussis} logiciel(s) désinstallé(s) sur {total}.\n\n"
        texte += "Ceux-ci sont à désinstaller à la main :\n"
        for nom, raison in echecs:
            texte += f"\n✖  {nom}\n     {raison}\n"
        texte += (
            "\nPour les enlever : Paramètres de Windows › Applications "
            "› Applications installées, cliquez sur « ... » à côté du "
            "logiciel, puis sur « Désinstaller »."
        )
    else:
        titre_boite, couleur = "✔  Tout a bien été désinstallé", VERT
        texte = (
            f"Les {total} logiciel(s) ont bien été désinstallés.\n\n"
            "Vous pouvez fermer ce message."
        )
    if redemarrage:
        texte += (
            "\n\nCertains logiciels demandent de redémarrer l'ordinateur "
            "pour finir le ménage."
        )
    texte += f"\n\nRapport :\n{chemin}"

    fenetre_message(app.fenetre, titre_boite, couleur, texte)
    ecran(app)  # on revient à la liste, mise à jour
