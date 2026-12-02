"""Santé du PC : examine les pièces de l'ordinateur, sans rien modifier
(version 0.8).

Pièces examinées : processeur, mémoire (RAM), carte graphique, carte mère et
disques internes, avec leur température quand Windows la donne. En plus :
les écrans bleus et les arrêts brutaux des 30 derniers jours (avec la raison
du dernier, lue dans le rapport de plantage de Windows), et le test de
la mémoire de Windows (programmé pour le prochain redémarrage). L'alimentation n'est pas examinée : Windows ne peut pas la
mesurer.

Chaque pièce reçoit un niveau :
    vert    tout va bien
    orange  à surveiller
    rouge   problème détecté
    gris    Windows n'a pas pu donner l'information

Les informations viennent de Windows lui-même (PowerShell), et de nvidia-smi
pour la température d'une carte NVIDIA.

La fin du fichier (classe EcranSante) affiche l'écran « Santé du PC »,
« Mon matériel » et « Mes check-ups » dans la fenêtre de PC Fit.
"""

import base64
import json
from datetime import datetime, timedelta
from pathlib import Path
import os
import re
import shutil
import subprocess
import random
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import outils
from disques import disque_windows, types_disques
from outils import (
    CASE, FOND, GRIS, JAUNE, ORANGE, ROUGE, TEXTE, VERT,
    SANS_CONSOLE, decoder, ecrire_rapport, lancer_commande,
)
from phrases import PHRASES

RESUMES = {
    "vert": "Tout va bien",
    "orange": "À surveiller",
    "rouge": "Problème détecté",
    "gris": "Information non disponible",
}

# Pour trouver le « pire » niveau d'une liste (gris ne compte que s'il est seul)
GRAVITE = {"vert": 1, "orange": 2, "rouge": 3}

# Écrans virtuels (logiciels de bureau à distance, etc.) : ce ne sont pas
# de vraies cartes graphiques, on les ignore
ECRANS_VIRTUELS = ("virtual", "remote", "parsec", "mirror", "spacedesk",
                   "dameware", "idd")


# ---------- Outils ----------

def powershell(script):
    # Lance un script PowerShell et renvoie le dictionnaire JSON qu'il affiche
    script = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8\n"
              "$ProgressPreference = 'SilentlyContinue'\n" + script)
    code64 = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    code, sortie = lancer_commande(
        ["powershell", "-NoProfile", "-NonInteractive",
         "-EncodedCommand", code64]
    )
    # On ne garde que la partie JSON, entre le premier { et le dernier }
    debut, fin = sortie.find("{"), sortie.rfind("}")
    return json.loads(sortie[debut:fin + 1])


def en_liste(valeur):
    # PowerShell donne parfois un seul élément au lieu d'une liste
    if valeur is None:
        return []
    if isinstance(valeur, list):
        return valeur
    return [valeur]


def nombre(valeur):
    # Transforme une valeur de PowerShell en nombre, ou None si impossible
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def texte(valeur):
    return str(valeur).strip() if valeur not in (None, "") else ""


def pire_niveau(niveaux):
    connus = [n for n in niveaux if n in GRAVITE]
    if not connus:
        return "gris"
    return max(connus, key=lambda n: GRAVITE[n])


def piece(titre, modele, niveau, details, conseil):
    return {
        "titre": titre,
        "modele": modele,
        "niveau": niveau,
        "resume": RESUMES[niveau],
        "details": details,
        "conseil": conseil,
    }


# ---------- Processeur ----------

SCRIPT_PROCESSEUR = r"""
$p = Get-CimInstance Win32_Processor | Select-Object -First 1
# Capteurs de température de la carte mère (zones ACPI), en dixièmes de kelvin.
# Beaucoup d'ordinateurs ne les donnent pas : la liste est alors vide.
$temperatures = @()
try {
    $temperatures = @(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature `
                      -ErrorAction Stop | ForEach-Object { [double]$_.CurrentTemperature })
} catch {}
if ($temperatures.Count -eq 0) {
    try {
        $temperatures = @(Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation `
                          -ErrorAction Stop | ForEach-Object { [double]$_.HighPrecisionTemperature })
    } catch {}
}
@{ Nom = $p.Name; Coeurs = $p.NumberOfCores; Threads = $p.NumberOfLogicalProcessors;
   Mhz = $p.MaxClockSpeed; Charge = $p.LoadPercentage; Etat = "$($p.Status)";
   Temperatures = $temperatures } |
ConvertTo-Json -Depth 3
"""


def examiner_processeur():
    d = powershell(SCRIPT_PROCESSEUR)
    details = []
    coeurs, threads = nombre(d.get("Coeurs")), nombre(d.get("Threads"))
    if coeurs:
        ligne = f"Cœurs : {coeurs:.0f}"
        if threads:
            ligne += f" ({threads:.0f} tâches en même temps)"
        details.append(ligne)
    mhz = nombre(d.get("Mhz"))
    if mhz:
        details.append(f"Fréquence : {mhz / 1000:.1f} GHz")
    charge = nombre(d.get("Charge"))
    if charge is not None:
        details.append(f"Utilisé en ce moment : {charge:.0f} %")

    # Dixièmes de kelvin -> °C. On ignore les valeurs absurdes (capteur vide)
    temperatures = [nombre(t) for t in en_liste(d.get("Temperatures"))]
    temperatures = [t / 10 - 273.15 for t in temperatures if t]
    temperatures = [t for t in temperatures if 5 < t < 120]
    temperature = max(temperatures) if temperatures else None
    if temperature is None:
        details.append("Température : Windows ne la donne pas sur cet ordinateur")
    else:
        details.append(f"Température : {temperature:.0f} °C (capteur de la carte mère)")

    etat = texte(d.get("Etat")).upper()
    if etat and etat != "OK":
        return piece(
            "Processeur", texte(d.get("Nom")), "orange", details,
            "Windows signale un souci avec le processeur. "
            "Si l'ordinateur plante souvent, faites-le vérifier.",
        )
    if temperature is not None and temperature > 90:
        return piece(
            "Processeur", texte(d.get("Nom")), "rouge", details,
            "Le processeur est très chaud. Vérifiez que les ventilateurs "
            "tournent et qu'ils ne sont pas pleins de poussière.",
        )
    if temperature is not None and temperature > 80:
        return piece(
            "Processeur", texte(d.get("Nom")), "orange", details,
            "Le processeur est assez chaud. Un petit dépoussiérage peut aider.",
        )
    return piece(
        "Processeur", texte(d.get("Nom")), "vert", details,
        "Windows ne signale aucun problème avec votre processeur.",
    )


# ---------- Mémoire (RAM) ----------

SCRIPT_RAM = r"""
$b = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object {
    @{ Taille = [double]$_.Capacity; Vitesse = $_.ConfiguredClockSpeed;
       VitesseMax = $_.Speed; Fabricant = "$($_.Manufacturer)".Trim() } })
$slots = (Get-CimInstance Win32_PhysicalMemoryArray |
          Measure-Object -Property MemoryDevices -Sum).Sum
$os = Get-CimInstance Win32_OperatingSystem
$test = Get-WinEvent -FilterHashtable @{ LogName = 'System';
        ProviderName = 'Microsoft-Windows-MemoryDiagnostics-Results' } `
        -MaxEvents 1 -ErrorAction SilentlyContinue
$t = $null
if ($test) { $t = @{ Id = $test.Id; Date = $test.TimeCreated.ToString('dd/MM/yyyy') } }
@{ Barrettes = $b; Emplacements = $slots; TotalKo = [double]$os.TotalVisibleMemorySize;
   LibreKo = [double]$os.FreePhysicalMemory; Test = $t } | ConvertTo-Json -Depth 4
"""

# Numéros du test mémoire de Windows qui signalent des erreurs
TEST_MEMOIRE_ERREURS = (1102, 1202)


def examiner_ram():
    d = powershell(SCRIPT_RAM)
    barrettes = en_liste(d.get("Barrettes"))
    total = sum(nombre(b.get("Taille")) or 0 for b in barrettes)
    details = []
    if total:
        ligne = f"Quantité : {total / 1024**3:.0f} Go"
        emplacements = nombre(d.get("Emplacements"))
        if emplacements:
            ligne += (f" ({len(barrettes)} barrette(s) "
                      f"sur {emplacements:.0f} emplacements)")
        details.append(ligne)
    vitesses = [nombre(b.get("Vitesse")) or nombre(b.get("VitesseMax"))
                for b in barrettes]
    vitesses = [v for v in vitesses if v]
    if vitesses:
        details.append(f"Vitesse : {min(vitesses):.0f} MHz")
    fabricants = sorted({texte(b.get("Fabricant")) for b in barrettes} - {""})
    if fabricants:
        details.append("Fabricant : " + ", ".join(fabricants))

    total_ko, libre_ko = nombre(d.get("TotalKo")), nombre(d.get("LibreKo"))
    utilise = None
    if total_ko and libre_ko is not None:
        utilise = 100 * (total_ko - libre_ko) / total_ko
        details.append(f"Utilisée en ce moment : {utilise:.0f} %")

    test = d.get("Test")
    erreurs_test = False
    if test:
        erreurs_test = nombre(test.get("Id")) in TEST_MEMOIRE_ERREURS
        resultat = "des erreurs trouvées" if erreurs_test else "aucune erreur"
        details.append(
            f"Dernier test mémoire de Windows : {resultat} (le {test.get('Date')})"
        )
    else:
        details.append("Test mémoire de Windows : jamais fait")

    modele = f"{total / 1024**3:.0f} Go de mémoire" if total else ""
    resultat = examiner_ram_niveau(modele, details, erreurs_test, utilise,
                                   barrettes, test)
    # Pour estimer la durée du test de la mémoire
    resultat["go"] = total / 1024**3
    resultat["ssd"] = windows_sur_ssd()
    return resultat


def examiner_ram_niveau(modele, details, erreurs_test, utilise, barrettes, test):
    if erreurs_test:
        return piece(
            "Mémoire (RAM)", modele, "rouge", details,
            "Le test mémoire de Windows a trouvé des erreurs. Une barrette est "
            "peut-être abîmée : faites vérifier l'ordinateur.",
        )
    if utilise is not None and utilise >= 90:
        return piece(
            "Mémoire (RAM)", modele, "orange", details,
            "Votre mémoire est presque pleine en ce moment. Fermer quelques "
            "programmes ou onglets du navigateur peut aider.",
        )
    if not barrettes:
        return piece("Mémoire (RAM)", modele, "gris", details,
                     "Windows n'a pas donné le détail de la mémoire.")
    conseil = "Votre mémoire fonctionne bien."
    if not test:
        conseil += (" Pour en être sûr, vous pouvez la faire tester par "
                    "Windows avec le bouton ci-dessous.")
    return piece("Mémoire (RAM)", modele, "vert", details, conseil)


# ---------- Carte graphique ----------

SCRIPT_CARTE_GRAPHIQUE = r"""
$c = @(Get-CimInstance Win32_VideoController | ForEach-Object {
    $date = $null; $jours = $null
    if ($_.DriverDate) {
        $date = $_.DriverDate.ToString('dd/MM/yyyy')
        $jours = [int]((Get-Date) - $_.DriverDate).TotalDays
    }
    @{ Nom = $_.Name; Pilote = $_.DriverVersion; Date = $date; Jours = $jours;
       Etat = "$($_.Status)" } })
$depuis = (Get-Date).AddDays(-30)
$pl = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; Id = 4101;
        StartTime = $depuis } -ErrorAction SilentlyContinue).Count
@{ Cartes = $c; Plantages = $pl } | ConvertTo-Json -Depth 4
"""


def temperature_nvidia():
    # Température de la carte NVIDIA en °C, ou None si impossible
    programme = shutil.which("nvidia-smi")
    if not programme:
        chemin = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                              "System32", "nvidia-smi.exe")
        programme = chemin if os.path.exists(chemin) else None
    if not programme:
        return None
    try:
        code, sortie = lancer_commande(
            [programme, "--query-gpu=temperature.gpu",
             "--format=csv,noheader,nounits"]
        )
        return float(sortie.strip().splitlines()[0])
    except Exception:
        return None


def examiner_carte_graphique():
    d = powershell(SCRIPT_CARTE_GRAPHIQUE)
    cartes = [
        c for c in en_liste(d.get("Cartes"))
        if not any(mot in texte(c.get("Nom")).lower() for mot in ECRANS_VIRTUELS)
    ]
    if not cartes:
        return piece("Carte graphique", "", "gris", [],
                     "Windows n'a trouvé aucune carte graphique.")

    niveaux, details, conseils = [], [], []
    for carte in cartes:
        nom = texte(carte.get("Nom"))
        if len(cartes) > 1:
            details.append(nom)
        pilote = texte(carte.get("Pilote"))
        if pilote:
            ligne = f"Pilote : {pilote}"
            if carte.get("Date"):
                ligne += f", du {carte.get('Date')}"
            details.append(ligne)

        if "basic" in nom.lower() or "de base" in nom.lower():
            niveaux.append("orange")
            conseils.append("Windows utilise un pilote de base : la carte "
                            "graphique n'a pas son vrai pilote.")
        elif texte(carte.get("Etat")).upper() not in ("", "OK"):
            niveaux.append("rouge")
            conseils.append("Windows signale que la carte graphique ne "
                            "fonctionne pas correctement.")
        elif (nombre(carte.get("Jours")) or 0) > 365:
            niveaux.append("orange")
            conseils.append("Le pilote a plus d'un an. Pensez à le mettre à "
                            "jour depuis le site du fabricant "
                            "(NVIDIA, AMD ou Intel).")
        else:
            niveaux.append("vert")

    if any("nvidia" in texte(c.get("Nom")).lower() for c in cartes):
        temperature = temperature_nvidia()
        if temperature is not None:
            details.append(f"Température : {temperature:.0f} °C")
            if temperature > 85:
                niveaux.append("rouge")
                conseils.append("La carte graphique est très chaude. Vérifiez "
                                "que les ventilateurs tournent et qu'ils ne "
                                "sont pas pleins de poussière.")
            elif temperature > 75:
                niveaux.append("orange")
                conseils.append("La carte graphique est assez chaude. Un petit "
                                "dépoussiérage peut aider.")

    plantages = int(nombre(d.get("Plantages")) or 0)
    if plantages == 0:
        details.append("Plantages du pilote (30 jours) : aucun")
    else:
        details.append(f"Plantages du pilote (30 jours) : {plantages}")
        if plantages >= 3:
            niveaux.append("rouge")
        else:
            niveaux.append("orange")
        conseils.append("Le pilote de la carte graphique a planté récemment. "
                        "Le mettre à jour règle souvent le problème.")

    niveau = pire_niveau(niveaux)
    if not conseils:
        conseils.append("Votre carte graphique est en pleine forme. "
                        "Rien à faire de votre côté.")
    modele = texte(cartes[0].get("Nom"))
    if len(cartes) > 1:
        modele = f"{len(cartes)} cartes graphiques"
    return piece("Carte graphique", modele, niveau, details, " ".join(conseils))


# ---------- Carte mère ----------

SCRIPT_CARTE_MERE = r"""
$bb = Get-CimInstance Win32_BaseBoard | Select-Object -First 1
$bi = Get-CimInstance Win32_BIOS | Select-Object -First 1
$depuis = (Get-Date).AddDays(-30)
$whea = @(Get-WinEvent -FilterHashtable @{ LogName = 'System';
          ProviderName = 'Microsoft-Windows-WHEA-Logger'; StartTime = $depuis } `
          -ErrorAction SilentlyContinue)
$graves = @($whea | Where-Object { $_.Level -le 2 }).Count
$corrigees = @($whea | Where-Object { $_.Level -eq 3 }).Count
$date = $null
if ($bi.ReleaseDate) { $date = $bi.ReleaseDate.ToString('dd/MM/yyyy') }
@{ Fabricant = "$($bb.Manufacturer)"; Modele = "$($bb.Product)";
   Bios = "$($bi.SMBIOSBIOSVersion)"; DateBios = $date;
   Graves = $graves; Corrigees = $corrigees } | ConvertTo-Json
"""


def examiner_carte_mere():
    d = powershell(SCRIPT_CARTE_MERE)
    modele = " ".join(x for x in (texte(d.get("Fabricant")),
                                  texte(d.get("Modele"))) if x)
    details = []
    bios = texte(d.get("Bios"))
    if bios:
        ligne = f"BIOS : version {bios}"
        if d.get("DateBios"):
            ligne += f", du {d.get('DateBios')}"
        details.append(ligne)

    graves = int(nombre(d.get("Graves")) or 0)
    corrigees = int(nombre(d.get("Corrigees")) or 0)
    details.append(f"Erreurs matérielles graves (30 jours) : {graves or 'aucune'}")
    details.append(f"Petites erreurs corrigées (30 jours) : {corrigees or 'aucune'}")

    if graves >= 5:
        return piece(
            "Carte mère", modele, "rouge", details,
            "Windows a noté plusieurs erreurs matérielles graves ce mois-ci. "
            "Faites vérifier l'ordinateur par quelqu'un de confiance.",
        )
    if graves or corrigees >= 20:
        return piece(
            "Carte mère", modele, "orange", details,
            "Windows a noté quelques erreurs ce mois-ci. Rien d'inquiétant "
            "si ça reste rare, mais gardez un œil dessus.",
        )
    return piece(
        "Carte mère", modele, "vert", details,
        "Aucune erreur matérielle ce mois-ci. Tout est calme.",
    )


# ---------- Disques internes ----------

SCRIPT_DISQUES = r"""
$r = @(Get-PhysicalDisk | Where-Object { "$($_.BusType)" -notin @('USB', '7') } |
    ForEach-Object {
        $f = $null
        try { $f = $_ | Get-StorageReliabilityCounter -ErrorAction Stop } catch {}
        @{ Nom = "$($_.FriendlyName)"; Type = "$($_.MediaType)"; Taille = [double]$_.Size;
           Sante = "$($_.HealthStatus)"; Usure = $f.Wear; Temp = $f.Temperature;
           Erreurs = $f.ReadErrorsUncorrected } })
@{ Disques = $r } | ConvertTo-Json -Depth 4
"""

# Selon la version de Windows, PowerShell donne soit le mot, soit un numéro
SANTES = {"HEALTHY": "vert", "0": "vert", "WARNING": "orange", "1": "orange",
          "UNHEALTHY": "rouge", "2": "rouge"}
TYPES = {"SSD": "SSD", "4": "SSD", "SCM": "SSD", "HDD": "HDD", "3": "HDD"}


def examiner_disques():
    d = powershell(SCRIPT_DISQUES)
    disques = en_liste(d.get("Disques"))
    if not disques:
        return piece("Disques", "", "gris", [],
                     "Windows n'a pas donné l'état des disques.")

    niveaux, details = [], []
    temperatures = {}  # {nom du disque: °C}, gardé pour les check-ups
    for disque in disques:
        niveau = SANTES.get(texte(disque.get("Sante")).upper(), "gris")
        sante = {"vert": "en bonne santé", "orange": "à surveiller",
                 "rouge": "en mauvaise santé", "gris": "état inconnu"}[niveau]
        infos = [sante]

        usure = nombre(disque.get("Usure"))
        if usure:  # 0 veut souvent dire « non mesuré »
            infos.append(f"usé à {usure:.0f} %")
            if usure >= 90:
                niveau = pire_niveau([niveau, "rouge"])
            elif usure >= 70:
                niveau = pire_niveau([niveau, "orange"])
        temperature = nombre(disque.get("Temp"))
        if temperature:
            infos.append(f"{temperature:.0f} °C")
            if temperature > 70:
                niveau = pire_niveau([niveau, "rouge"])
            elif temperature > 60:
                niveau = pire_niveau([niveau, "orange"])
        erreurs = nombre(disque.get("Erreurs"))
        if erreurs:
            infos.append(f"{erreurs:.0f} erreur(s) de lecture")
            niveau = pire_niveau([niveau, "orange"])

        sorte = TYPES.get(texte(disque.get("Type")).upper(), "disque")
        taille = nombre(disque.get("Taille")) or 0
        nom = texte(disque.get("Nom")) or "Disque"
        details.append(f"{nom} ({sorte}, {taille / 1000**3:.0f} Go) : "
                       + ", ".join(infos))
        if temperature:
            temperatures[nom] = temperature
        niveaux.append(niveau)

    niveau = pire_niveau(niveaux)
    conseils = {
        "vert": "Vos disques sont en bonne santé.",
        "orange": "Un disque est à surveiller. Une sauvegarde de vos documents "
                  "importants est une bonne idée.",
        "rouge": "Un disque montre des signes de faiblesse. Sauvegardez vos "
                 "documents importants dès que possible (clé USB, disque "
                 "externe ou cloud).",
        "gris": "Windows n'a pas pu donner l'état de vos disques.",
    }
    resultat = piece("Disques", f"{len(disques)} disque(s) interne(s)", niveau,
                     details, conseils[niveau])
    resultat["temperatures"] = temperatures
    return resultat


# ---------- Écrans bleus et arrêts brutaux ----------

SCRIPT_PLANTAGES = r"""
$depuis = (Get-Date).AddDays(-30)
$ecrans = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; Id = 1001;
            StartTime = $depuis } -ErrorAction SilentlyContinue |
            Where-Object { $_.ProviderName -match 'BugCheck|SystemErrorReporting' })
$arrets = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; Id = 41;
            ProviderName = 'Microsoft-Windows-Kernel-Power'; StartTime = $depuis } `
            -ErrorAction SilentlyContinue)
$ecran = $null; $arret = $null
if ($ecrans.Count) {
    # Le premier renseignement du rapport contient le code d'arrêt
    $e = $ecrans[0]
    $texte = ""
    if ($e.Properties.Count) { $texte = "$($e.Properties[0].Value)" }
    $ecran = @{ Date = $e.TimeCreated.ToString('dd/MM/yyyy à HH:mm');
                Code = $texte; Message = "$($e.Message)" }
}
if ($arrets.Count) {
    # Les renseignements de l'arrêt brutal ont un nom : on les lit dans le XML
    $e = $arrets[0]
    $infos = @{}
    foreach ($n in ([xml]$e.ToXml()).Event.EventData.Data) { $infos[$n.Name] = "$($n.'#text')" }
    $arret = @{ Date = $e.TimeCreated.ToString('dd/MM/yyyy à HH:mm');
                Code = $infos['BugcheckCode']; Bouton = $infos['PowerButtonTimestamp'];
                Veille = $infos['SleepInProgress'] }
}
@{ Ecrans = $ecrans.Count; DernierEcran = $ecran;
   Arrets = $arrets.Count; DernierArret = $arret } | ConvertTo-Json -Depth 3
"""

# Codes d'arrêt les plus courants : code -> (explication, pièce en cause).
# Pièce en cause : une clé de PIECES (cpu, ram, gpu, mb, disk), ou
# "pilote" (un pilote, pas une pièce) ou "systeme" (fichiers de Windows).
CODES_ARRET = {
    0x0A: ("un pilote a fait une erreur (souvent Wi-Fi, réseau ou son)", "pilote"),
    0x19: ("la mémoire de Windows a été abîmée, souvent par un pilote ou la RAM", "ram"),
    0x1A: ("problème de gestion de la mémoire : souvent la RAM", "ram"),
    0x1E: ("un pilote a planté", "pilote"),
    0x24: ("problème de lecture des fichiers sur un disque", "disk"),
    0x3B: ("un pilote ou un logiciel système a planté", "pilote"),
    0x4E: ("la liste de la mémoire est abîmée : souvent la RAM", "ram"),
    0x50: ("lecture de mémoire impossible : la RAM ou un pilote", "ram"),
    0x7A: ("Windows n'a pas pu lire des données sur le disque", "disk"),
    0x7B: ("Windows n'a pas trouvé son disque au démarrage", "disk"),
    0x7E: ("un pilote a planté", "pilote"),
    0x7F: ("erreur du matériel, souvent la RAM ou une surchauffe", "ram"),
    0x9C: ("erreur du processeur, souvent une surchauffe", "cpu"),
    0x9F: ("un pilote n'a pas su gérer la mise en veille", "pilote"),
    0xC2: ("un pilote a mal utilisé la mémoire", "pilote"),
    0xD1: ("un pilote a fait une erreur (souvent Wi-Fi, réseau ou carte graphique)", "pilote"),
    0xEF: ("un programme vital de Windows s'est arrêté", "systeme"),
    0xF4: ("un programme vital de Windows s'est arrêté, souvent à cause du disque", "disk"),
    0xFC: ("un pilote a fait une erreur", "pilote"),
    0x101: ("le processeur ne répondait plus", "cpu"),
    0x10E: ("le pilote de la carte graphique a planté", "gpu"),
    0x113: ("le pilote de la carte graphique a planté", "gpu"),
    0x116: ("le pilote de la carte graphique a planté", "gpu"),
    0x117: ("la carte graphique ne répondait plus", "gpu"),
    0x119: ("le pilote de la carte graphique a planté", "gpu"),
    0x124: ("erreur grave du matériel : processeur, surchauffe ou réglages "
            "trop poussés (overclocking)", "cpu"),
    0x12B: ("une partie de la mémoire (RAM) est abîmée", "ram"),
    0x133: ("un pilote ou un SSD ne répondait plus", "pilote"),
    0x139: ("un pilote a fait une erreur, parfois la RAM", "pilote"),
    0x13A: ("un pilote a abîmé la mémoire de Windows", "pilote"),
    0x154: ("problème de lecture sur un disque", "disk"),
    0xC000021A: ("un programme vital de Windows s'est arrêté", "systeme"),
}

# Ce qu'on conseille selon la pièce en cause
CONSEILS_CAUSE = {
    "pilote": "Mettre à jour les logiciels et les pilotes règle souvent ce problème.",
    "systeme": "Lancez « Analyser et réparer le système » depuis le menu de PC Fit.",
    "gpu": "Mettez à jour le pilote de la carte graphique.",
    "ram": "Vous pouvez faire tester la mémoire (bloc de la RAM).",
    "disk": "Sauvegardez vos documents importants par précaution.",
    "cpu": "Vérifiez que l'ordinateur n'est pas plein de poussière.",
    "mb": "",
}


def lire_code(texte):
    # Trouve le code d'arrêt dans un texte (« 0x00000116 (...) » ou « 278 »)
    trouve = re.search(r"0x([0-9a-fA-F]{1,8})\b", texte or "")
    if trouve:
        return int(trouve.group(1), 16)
    if texte and texte.strip().isdigit():
        return int(texte.strip())
    return None


def expliquer_code(code):
    # Renvoie (texte, pièce en cause) pour un code d'arrêt
    if code is None:
        return "code d'arrêt introuvable", None
    # 0x1000007E et 0x7E veulent dire la même chose
    simple = code & ~0x10000000 if code != 0xC000021A else code
    nom = f"0x{code:X}"
    if simple in CODES_ARRET:
        explication, cause = CODES_ARRET[simple]
        return f"code {nom} : {explication}", cause
    return f"code {nom} (code peu courant, sans explication dans PC Fit)", None


def examiner_plantages():
    # Écrans bleus et arrêts brutaux (coupure de courant, bouton maintenu,
    # PC qui s'éteint tout seul) des 30 derniers jours, avec la raison
    # du dernier de chaque
    d = powershell(SCRIPT_PLANTAGES)
    ecrans = int(nombre(d.get("Ecrans")) or 0)
    arrets = int(nombre(d.get("Arrets")) or 0)
    details, conseils = [], []
    cause, date_cause = None, None

    details.append(f"Écrans bleus : {ecrans or 'aucun'}")
    dernier = d.get("DernierEcran")
    if dernier:
        code = lire_code(dernier.get("Code")) or lire_code(dernier.get("Message"))
        explication, cause = expliquer_code(code)
        date_cause = dernier.get("Date")
        details.append(f"Le dernier, le {date_cause} : {explication}.")
        if cause in CONSEILS_CAUSE and CONSEILS_CAUSE[cause]:
            conseils.append(CONSEILS_CAUSE[cause])

    details.append(f"Arrêts brutaux : {arrets or 'aucun'}")
    dernier = d.get("DernierArret")
    if dernier:
        code = lire_code(dernier.get("Code"))
        if code:
            explication, cause_arret = expliquer_code(code)
            raison = f"suite à un écran bleu ({explication})"
            if cause is None:
                cause, date_cause = cause_arret, dernier.get("Date")
        elif (nombre(dernier.get("Bouton")) or 0) > 0:
            raison = "le bouton d'allumage a été maintenu pour éteindre le PC"
        elif (nombre(dernier.get("Veille")) or 0) > 0:
            raison = "le PC s'est coupé pendant sa mise en veille"
        else:
            raison = ("coupure franche : courant coupé, prise débranchée, "
                      "ou PC éteint d'un coup tout seul")
        details.append(f"Le dernier, le {dernier.get('Date')} : {raison}.")
        if "tout seul" in raison:
            conseils.append("Si le PC s'éteint tout seul sans coupure de "
                            "courant, ça peut venir d'une surchauffe.")

    if ecrans >= 3 or arrets >= 5:
        niveau = "rouge"
        conseils.insert(0, "Votre PC plante souvent. Faites-le vérifier par "
                           "quelqu'un de confiance.")
    elif ecrans or arrets:
        niveau = "orange"
    else:
        niveau = "vert"
        conseils.append("Aucun plantage ce mois-ci, bravo !")

    resultat = piece("Écrans bleus et arrêts brutaux", "30 derniers jours",
                     niveau, details, " ".join(conseils))
    # Pièce probablement en cause, pour le signaler dans son bloc
    resultat["cause"] = cause
    resultat["date_cause"] = date_cause
    return resultat


# ---------- Test de la mémoire de Windows ----------

def windows_sur_ssd():
    # True si Windows est sur un SSD, False sur un disque dur, None si inconnu
    try:
        sorte = types_disques().get(disque_windows())
    except Exception:
        return None
    if sorte == "SSD":
        return True
    if sorte == "HDD":
        return False
    return None


def estimation_test_memoire(go, ssd):
    # Durée approximative du test standard de Windows, en minutes, plus le
    # temps de redémarrage. C'est surtout la quantité de mémoire qui compte :
    # comptez 2 à 3 minutes par Go. Le type de disque de Windows change
    # seulement le temps du redémarrage.
    go = max(go or 8, 1)
    # ssd : True (Windows sur SSD), False (disque dur) ou None (inconnu)
    minimum, maximum = round(go * 2), round(go * 3)
    if ssd is True:
        minimum, maximum = minimum + 1, maximum + 2
    elif ssd is False:
        minimum, maximum = minimum + 3, maximum + 5
    else:  # inconnu : on compte large
        minimum, maximum = minimum + 1, maximum + 5
    return minimum, maximum


def en_heures(minutes):
    if minutes < 60:
        return f"{minutes} min"
    heures, reste = divmod(minutes, 60)
    return f"{heures} h {reste:02d}" if reste else f"{heures} h"


def programmer_test_memoire():
    # Demande à Windows de lancer son test de mémoire au PROCHAIN démarrage
    # (comme « Vérifier au prochain démarrage » dans l'outil de Windows).
    # Rien ne redémarre maintenant. Renvoie (réussi, message).
    code, sortie = lancer_commande(["bcdedit", "/bootsequence", "{memdiag}"])
    if code == 0:
        return True, "Le test de la mémoire aura lieu au prochain redémarrage."
    return False, ("Windows n'a pas accepté de programmer le test.\n"
                   f"Détail technique : {sortie.strip()}")


# ---------- Examen complet ----------

# (clé, nom affiché pendant l'examen, fonction)
# Les plantages d'abord : on peut ensuite signaler la pièce en cause
PIECES = [
    ("plantages", "Écrans bleus et arrêts brutaux", examiner_plantages),
    ("cpu", "Processeur", examiner_processeur),
    ("ram", "Mémoire (RAM)", examiner_ram),
    ("gpu", "Carte graphique", examiner_carte_graphique),
    ("mb", "Carte mère", examiner_carte_mere),
    ("disk", "Disques", examiner_disques),
]


def signaler_cause(resultat, plantages):
    # Ajoute au bloc d'une pièce le plantage qui vient probablement d'elle
    resultat["details"].insert(0, f"⚠ Plantage du {plantages['date_cause']} "
                                  "probablement lié à cette pièce "
                                  "(voir l'encadré à gauche)")
    if resultat["niveau"] in ("vert", "gris"):
        resultat["niveau"] = "orange"
        resultat["resume"] = RESUMES["orange"]
        resultat["conseil"] = ("Un plantage récent vient probablement de "
                               "cette pièce. "
                               + CONSEILS_CAUSE.get(plantages["cause"], ""))


def examiner_tout(avant=None, apres=None):
    # Examine les pièces une par une et écrit le rapport.
    # avant(clé, nom, numéro, total) avant chaque pièce,
    # apres(clé, résultat, numéro, total) juste après.
    # Renvoie (résultats, chemin du rapport). résultats : {clé: résultat}
    resultats = {}
    total = len(PIECES)
    for numero, (cle, nom, fonction) in enumerate(PIECES, start=1):
        if avant:
            avant(cle, nom, numero, total)
        try:
            resultat = fonction()
        except Exception as erreur:
            resultat = piece(nom, "", "gris", [f"Détail technique : {erreur}"],
                             "Windows n'a pas pu donner cette information.")
        cause = resultats.get("plantages", {}).get("cause")
        if cle == cause:
            signaler_cause(resultat, resultats["plantages"])
        resultats[cle] = resultat
        if apres:
            apres(cle, resultat, numero, total)

    lignes = ["PC Fit - Santé du PC", ""]
    for cle, _, _ in PIECES:
        r = resultats[cle]
        lignes.append(f"== {r['titre']} ==")
        if r["modele"]:
            lignes.append(r["modele"])
        lignes.append(f"État : {r['resume']}")
        lignes += [f"  - {ligne}" for ligne in r["details"]]
        lignes.append(f"Conseil : {r['conseil']}")
        lignes.append("")
    chemin = ecrire_rapport("Sante", "\n".join(lignes))
    return resultats, chemin


# ---------- Mon matériel (description, sans rien mesurer en continu) ----------

SCRIPT_MATERIEL = r"""
$cs = Get-CimInstance Win32_ComputerSystem
$os = Get-CimInstance Win32_OperatingSystem
$cv = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -ErrorAction SilentlyContinue
$p = Get-CimInstance Win32_Processor | Select-Object -First 1
$bb = Get-CimInstance Win32_BaseBoard | Select-Object -First 1
$bi = Get-CimInstance Win32_BIOS | Select-Object -First 1
$installe = $null
if ($os.InstallDate) { $installe = $os.InstallDate.ToString('dd/MM/yyyy') }
$demarre = $null
if ($os.LastBootUpTime) { $demarre = $os.LastBootUpTime.ToString('dd/MM/yyyy à HH:mm') }
$dateBios = $null
if ($bi.ReleaseDate) { $dateBios = $bi.ReleaseDate.ToString('dd/MM/yyyy') }
$ram = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object {
    @{ Emplacement = "$($_.DeviceLocator)"; Fabricant = "$($_.Manufacturer)".Trim();
       Reference = "$($_.PartNumber)".Trim(); Taille = [double]$_.Capacity;
       Vitesse = $_.ConfiguredClockSpeed; VitesseMax = $_.Speed;
       Type = $_.SMBIOSMemoryType; Tension = $_.ConfiguredVoltage } })
$slots = (Get-CimInstance Win32_PhysicalMemoryArray |
          Measure-Object -Property MemoryDevices -Sum).Sum
$cartes = @(Get-CimInstance Win32_VideoController | ForEach-Object {
    $date = $null
    if ($_.DriverDate) { $date = $_.DriverDate.ToString('dd/MM/yyyy') }
    @{ Nom = "$($_.Name)"; Pilote = "$($_.DriverVersion)"; Date = $date;
       Memoire = [double]$_.AdapterRAM; Largeur = $_.CurrentHorizontalResolution;
       Hauteur = $_.CurrentVerticalResolution; Hz = $_.CurrentRefreshRate } })
$disques = @(Get-PhysicalDisk | ForEach-Object {
    @{ Nom = "$($_.FriendlyName)"; Type = "$($_.MediaType)"; Bus = "$($_.BusType)";
       Taille = [double]$_.Size } })
@{ NomPC = "$env:COMPUTERNAME"; Fabricant = "$($cs.Manufacturer)"; Modele = "$($cs.Model)";
   Windows = "$($os.Caption)"; Version = "$($cv.DisplayVersion)";
   Build = "$($os.BuildNumber).$($cv.UBR)"; Architecture = "$($os.OSArchitecture)";
   Installe = $installe; Demarre = $demarre;
   Processeur = @{ Nom = "$($p.Name)".Trim(); Fabricant = "$($p.Manufacturer)";
                   Coeurs = $p.NumberOfCores; Threads = $p.NumberOfLogicalProcessors;
                   Mhz = $p.MaxClockSpeed; Socket = "$($p.SocketDesignation)";
                   L2 = $p.L2CacheSize; L3 = $p.L3CacheSize;
                   Virtualisation = $p.VirtualizationFirmwareEnabled };
   CarteMere = "$($bb.Manufacturer) $($bb.Product)".Trim();
   Bios = "$($bi.SMBIOSBIOSVersion)"; DateBios = $dateBios;
   Ram = $ram; Emplacements = $slots; Cartes = $cartes; Disques = $disques } |
ConvertTo-Json -Depth 4
"""

# Type de mémoire selon le numéro donné par Windows (SMBIOS)
TYPES_RAM = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4", 34: "DDR5",
             27: "LPDDR", 28: "LPDDR2", 29: "LPDDR3", 30: "LPDDR4", 35: "LPDDR5"}


def nvidia_smi():
    # Chemin de nvidia-smi (installé avec le pilote NVIDIA), ou None
    programme = shutil.which("nvidia-smi")
    if programme:
        return programme
    chemin = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          "System32", "nvidia-smi.exe")
    return chemin if os.path.exists(chemin) else None


def lire_materiel():
    # Renvoie un dictionnaire avec les onglets de « Mon matériel » :
    # {"general": [(nom, valeur)], "processeur": [...], "ram": [...],
    #  "barrettes": [[(nom, valeur)], ...], "gpu": [...]}
    d = powershell(SCRIPT_MATERIEL)
    p = d.get("Processeur") or {}
    barrettes = en_liste(d.get("Ram"))
    cartes = [c for c in en_liste(d.get("Cartes"))
              if not any(m in texte(c.get("Nom")).lower() for m in ECRANS_VIRTUELS)]
    disques = en_liste(d.get("Disques"))
    total_ram = sum(nombre(b.get("Taille")) or 0 for b in barrettes)

    windows = texte(d.get("Windows")).replace("Microsoft ", "")
    if texte(d.get("Version")):
        windows += f" ({d.get('Version')})"

    def ligne_ram():
        texte_ram = f"{total_ram / 1024**3:.0f} Go"
        emplacements = nombre(d.get("Emplacements"))
        texte_ram += f", {len(barrettes)} barrette(s)"
        if emplacements:
            texte_ram += f" sur {emplacements:.0f} emplacements"
        types = {TYPES_RAM.get(int(nombre(b.get("Type")) or 0)) for b in barrettes} - {None}
        if types:
            texte_ram += f" ({', '.join(sorted(types))})"
        return texte_ram

    general = [
        ("Nom du PC", texte(d.get("NomPC"))),
        ("Fabricant et modèle", " ".join(
            x for x in (texte(d.get("Fabricant")), texte(d.get("Modele")))
            if x and "to be filled" not in x.lower())),
        ("Système", windows),
        ("Version de Windows", f"{texte(d.get('Build'))}, "
                               f"{texte(d.get('Architecture'))}"),
        ("Windows installé le", texte(d.get("Installe"))),
        ("Allumé depuis le", texte(d.get("Demarre"))),
        ("Processeur", texte(p.get("Nom"))),
        ("Carte graphique", ", ".join(texte(c.get("Nom")) for c in cartes)),
        ("Carte mère", texte(d.get("CarteMere"))),
        ("Mémoire (RAM)", ligne_ram() if barrettes else ""),
        ("Disques", ", ".join(
            f"{texte(x.get('Nom'))} ({(nombre(x.get('Taille')) or 0) / 1000**3:.0f} Go)"
            for x in disques)),
    ]

    cache = []
    for nom in ("L2", "L3"):
        ko = nombre(p.get(nom))
        if ko:
            cache.append(f"{nom} {ko / 1024:.0f} Mo" if ko >= 1024 else f"{nom} {ko:.0f} Ko")
    processeur = [
        ("Modèle", texte(p.get("Nom"))),
        ("Fabricant", texte(p.get("Fabricant"))),
        ("Cœurs", f"{nombre(p.get('Coeurs')) or 0:.0f} cœurs, "
                  f"{nombre(p.get('Threads')) or 0:.0f} tâches en même temps"),
        ("Fréquence de base", f"{(nombre(p.get('Mhz')) or 0) / 1000:.2f} GHz"),
        ("Support (socket)", texte(p.get("Socket"))),
        ("Mémoire cache", ", ".join(cache)),
        ("Virtualisation", {True: "activée", False: "désactivée"}.get(
            p.get("Virtualisation"), "")),
    ]

    liste_barrettes = []
    for numero, b in enumerate(barrettes, start=1):
        vitesse = nombre(b.get("Vitesse")) or nombre(b.get("VitesseMax"))
        maxi = nombre(b.get("VitesseMax"))
        texte_vitesse = f"{vitesse:.0f} MHz" if vitesse else ""
        if maxi and vitesse and maxi > vitesse:
            texte_vitesse += f" (jusqu'à {maxi:.0f} MHz)"
        tension = nombre(b.get("Tension"))
        liste_barrettes.append([
            ("Barrette", f"{numero} ({texte(b.get('Emplacement'))})"),
            ("Taille", f"{(nombre(b.get('Taille')) or 0) / 1024**3:.0f} Go"),
            ("Type", TYPES_RAM.get(int(nombre(b.get("Type")) or 0), "")),
            ("Fabricant", texte(b.get("Fabricant"))),
            ("Référence", texte(b.get("Reference"))),
            ("Vitesse", texte_vitesse),
            ("Tension", f"{tension / 1000:.2f} V" if tension else ""),
        ])

    gpu = []
    for c in cartes:
        ecran = ""
        if nombre(c.get("Largeur")):
            ecran = (f"{nombre(c.get('Largeur')):.0f} x {nombre(c.get('Hauteur')):.0f}"
                     f", {nombre(c.get('Hz')) or 0:.0f} Hz")
        pilote = texte(c.get("Pilote"))
        if c.get("Date"):
            pilote += f", du {c.get('Date')}"
        gpu += [("Modèle", texte(c.get("Nom"))), ("Pilote", pilote),
                ("Affichage", ecran)]

    vide = lambda liste: [(nom, valeur) for nom, valeur in liste if valeur]
    return {
        "general": vide(general),
        "processeur": vide(processeur),
        "barrettes": [vide(b) for b in liste_barrettes],
        "gpu": vide(gpu),
        "nvidia": any("nvidia" in texte(c.get("Nom")).lower() for c in cartes),
    }


# ---------- Mesures en temps réel ----------

# Petit script PowerShell qui tourne en boucle et donne une mesure par seconde
# (une ligne JSON par mesure). Les noms des classes ne dépendent pas de la
# langue de Windows, contrairement aux « compteurs de performance ».
SCRIPT_DIRECT = r"""
$ProgressPreference = 'SilentlyContinue'
$parent = __PARENT__
$base = (Get-CimInstance Win32_Processor | Select-Object -First 1).MaxClockSpeed
while ($true) {
    # Si PC Fit est fermé, on s'arrête aussi
    if (-not (Get-Process -Id $parent -ErrorAction SilentlyContinue)) { break }
    $pi = Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -Filter "Name='_Total'"
    $os = Get-CimInstance Win32_OperatingSystem
    $gpu = $null
    try {
        $gpu = (Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -ErrorAction Stop |
                Where-Object { $_.Name -like '*engtype_3D' } |
                Measure-Object -Property UtilizationPercentage -Sum).Sum
    } catch {}
    $t = @()
    try {
        $t = @(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop |
               ForEach-Object { [double]$_.CurrentTemperature })
    } catch {}
    $ligne = @{ Charge = $pi.PercentProcessorUtility; Temps = $pi.PercentProcessorTime;
                Perf = $pi.PercentProcessorPerformance; Base = $base;
                RamTotalKo = [double]$os.TotalVisibleMemorySize;
                RamLibreKo = [double]$os.FreePhysicalMemory; Gpu = $gpu; Temperatures = $t } |
             ConvertTo-Json -Compress
    [Console]::Out.WriteLine($ligne)
    [Console]::Out.Flush()
    Start-Sleep -Seconds 1
}
"""

CHAMPS_NVIDIA = ("temperature.gpu,fan.speed,power.draw,power.limit,clocks.gr,"
                 "clocks.mem,clocks.max.gr,utilization.gpu,memory.used,memory.total")


class Capteurs:
    # Mesures en temps réel, prises en arrière-plan tant que l'écran est ouvert.
    # self.mesures contient toujours la dernière mesure connue (dictionnaire).
    def __init__(self):
        self.mesures = {}
        self.actif = False
        self.processus = None

    def demarrer(self, avec_nvidia):
        self.actif = True
        script = SCRIPT_DIRECT.replace("__PARENT__", str(os.getpid()))
        code64 = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        try:
            self.processus = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive",
                 "-EncodedCommand", code64],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=SANS_CONSOLE,
            )
            threading.Thread(target=self._lire_windows, daemon=True).start()
        except OSError:
            self.processus = None
        if avec_nvidia and nvidia_smi():
            threading.Thread(target=self._lire_nvidia, daemon=True).start()

    def arreter(self):
        self.actif = False
        if self.processus:
            try:
                self.processus.kill()
            except OSError:
                pass
            self.processus = None

    def _lire_windows(self):
        processus = self.processus
        for brut in processus.stdout:
            if not self.actif:
                break
            ligne = decoder(brut).strip()
            if not ligne.startswith("{"):
                continue
            try:
                d = json.loads(ligne)
            except ValueError:
                continue
            charge = nombre(d.get("Charge"))
            if charge is None:
                charge = nombre(d.get("Temps"))
            perf, base = nombre(d.get("Perf")), nombre(d.get("Base"))
            total, libre = nombre(d.get("RamTotalKo")), nombre(d.get("RamLibreKo"))
            temperatures = [nombre(t) for t in en_liste(d.get("Temperatures"))]
            temperatures = [t / 10 - 273.15 for t in temperatures if t]
            temperatures = [t for t in temperatures if 5 < t < 120]
            self.mesures.update({
                "cpu_charge": min(charge, 100) if charge is not None else None,
                "cpu_mhz": base * perf / 100 if perf and base else None,
                "cpu_temp": max(temperatures) if temperatures else None,
                "ram_total": total * 1024 if total else None,
                "ram_utilisee": (total - libre) * 1024 if total and libre is not None else None,
                "ram_pourcent": 100 * (total - libre) / total if total and libre is not None else None,
                "gpu_charge_windows": min(nombre(d.get("Gpu")) or 0, 100)
                                      if d.get("Gpu") is not None else None,
            })

    def _lire_nvidia(self):
        programme = nvidia_smi()
        noms = ["gpu_temp", "gpu_ventilateur", "gpu_watts", "gpu_watts_max",
                "gpu_mhz", "gpu_mem_mhz", "gpu_mhz_max", "gpu_charge",
                "gpu_mem_utilisee", "gpu_mem_totale"]
        while self.actif:
            try:
                code, sortie = lancer_commande(
                    [programme, f"--query-gpu={CHAMPS_NVIDIA}",
                     "--format=csv,noheader,nounits"]
                )
                valeurs = sortie.strip().splitlines()[0].split(",")
                self.mesures.update({nom: nombre(v.strip())
                                     for nom, v in zip(noms, valeurs)})
            except Exception:
                pass
            time.sleep(1.5)


# ---------- Check-ups (historique pour comparer dans le temps) ----------

# Il faut au moins 7 jours entre deux check-ups pour que la comparaison
# veuille dire quelque chose (l'idéal : 1 à 2 semaines)
DELAI_CHECKUP_JOURS = 7
DUREE_CHECKUP_SECONDES = 60
# Hausse de température (°C) à partir de laquelle on parle de nettoyage,
# et écart d'utilisation (points de %) au-delà duquel on compare mal
HAUSSE_INQUIETANTE = 5
ECART_CHARGE_MAX = 15

# Mesures comparées : (clé, nom affiché, unité, une hausse est-elle mauvaise ?)
MESURES_CHECKUP = [
    ("cpu_temp", "Température du processeur", "°C", True),
    ("gpu_temp", "Température de la carte graphique", "°C", True),
    ("gpu_ventilateur", "Ventilateur de la carte graphique", "%", True),
    ("disques_temp", "Température des disques (la plus haute)", "°C", True),
    ("cpu_charge", "Utilisation du processeur", "%", None),
    ("gpu_charge", "Utilisation de la carte graphique", "%", None),
    ("ram_pourcent", "Mémoire utilisée", "%", None),
    ("cpu_mhz", "Fréquence du processeur", "MHz", None),
    ("gpu_watts", "Consommation de la carte graphique", "W", None),
]


def dossier_historique():
    # Historique, dans le dossier de PC Fit : jamais nettoyé, contrairement aux rapports
    dossier = outils.dossier_pc_fit() / "Historique"
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier


def moyenne(valeurs):
    valeurs = [v for v in valeurs if v is not None]
    return sum(valeurs) / len(valeurs) if valeurs else None


def enregistrer_checkup(echantillons, resultats_sante):
    # echantillons : liste de mesures (dictionnaires de Capteurs.mesures)
    # prises pendant le check-up. Renvoie le check-up enregistré.
    maintenant = datetime.now()
    mesures = {}
    for cle, _, _, _ in MESURES_CHECKUP:
        valeurs = [e.get(cle) for e in echantillons]
        mesures[cle] = moyenne(valeurs)
        connues = [v for v in valeurs if v is not None]
        if connues:
            mesures[cle + "_max"] = max(connues)
    if echantillons and echantillons[-1].get("gpu_charge") is None:
        mesures["gpu_charge"] = moyenne([e.get("gpu_charge_windows") for e in echantillons])
    disques = (resultats_sante.get("disk") or {}).get("temperatures") or {}
    mesures["disques_temp"] = max(disques.values()) if disques else None
    mesures["disques"] = disques
    plantages = resultats_sante.get("plantages") or {}
    checkup = {
        "date": maintenant.isoformat(timespec="minutes"),
        "duree_secondes": DUREE_CHECKUP_SECONDES,
        "mesures": mesures,
        "plantages": plantages.get("details", []),
    }
    nom = f"Check-up_{maintenant:%Y-%m-%d_%Hh%M}.json"
    chemin = dossier_historique() / nom
    chemin.write_text(json.dumps(checkup, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    checkup["fichier"] = str(chemin)
    return checkup


def lire_checkups():
    # Tous les check-ups enregistrés, du plus ancien au plus récent
    checkups = []
    for fichier in dossier_historique().glob("Check-up_*.json"):
        try:
            checkup = json.loads(fichier.read_text(encoding="utf-8"))
            checkup["date_objet"] = datetime.fromisoformat(checkup["date"])
            checkup["fichier"] = str(fichier)
            checkups.append(checkup)
        except (OSError, ValueError, KeyError):
            continue  # fichier abîmé : on l'ignore
    return sorted(checkups, key=lambda c: c["date_objet"])


def date_lisible(checkup):
    return checkup["date_objet"].strftime("%d/%m/%Y à %Hh%M")


def prochain_checkup(checkups):
    # Date à partir de laquelle un nouveau check-up est possible,
    # ou None si c'est possible tout de suite
    if not checkups:
        return None
    prochain = checkups[-1]["date_objet"] + timedelta(days=DELAI_CHECKUP_JOURS)
    return prochain if prochain > datetime.now() else None


def valeur_lisible(valeur, unite):
    if valeur is None:
        return "non mesuré"
    if unite == "MHz" and valeur >= 1000:
        return f"{valeur / 1000:.2f} GHz"
    return f"{valeur:.0f} {unite}"


def comparer(ancien, nouveau):
    # Renvoie une ligne par mesure :
    # (nom, ancienne valeur, nouvelle valeur, différence, couleur)
    # couleur : "vert" (mieux), "orange" (moins bien), "rouge" (nettement
    # moins bien) ou "gris" (neutre ou impossible à comparer)
    lignes = []
    for cle, nom, unite, hausse_mauvaise in MESURES_CHECKUP:
        a = ancien["mesures"].get(cle) if ancien else None
        b = nouveau["mesures"].get(cle)
        difference, couleur = "", "gris"
        if a is not None and b is not None:
            ecart = b - a
            seuil = 1 if unite in ("°C", "%", "W") else 50
            if abs(ecart) < seuil:
                difference = "= stable"
            else:
                fleche = "▲" if ecart > 0 else "▼"
                difference = f"{fleche} {'+' if ecart > 0 else '-'}{valeur_lisible(abs(ecart), unite)}"
                if hausse_mauvaise is True:
                    if ecart >= HAUSSE_INQUIETANTE:
                        couleur = "rouge"
                    elif ecart > 0:
                        couleur = "orange"
                    else:
                        couleur = "vert"
        lignes.append((nom, valeur_lisible(a, unite), valeur_lisible(b, unite),
                       difference, couleur))
    return lignes


def charges_comparables(ancien, nouveau):
    # True si le PC était à peu près aussi occupé pendant les deux check-ups
    a = ancien["mesures"].get("cpu_charge")
    b = nouveau["mesures"].get("cpu_charge")
    if a is None or b is None:
        return True
    return abs(a - b) <= ECART_CHARGE_MAX


def verdict(checkups):
    # Conseil général sur l'historique : (niveau, texte).
    # Le nettoyage n'est conseillé que si une hausse se CONFIRME : au moins
    # 3 check-ups, et les deux derniers plus chauds que le premier
    # (la référence), avec un PC à peu près aussi occupé.
    if not checkups:
        return "gris", "Aucun check-up pour l'instant."
    if len(checkups) == 1:
        return "gris", ("Ce premier check-up sert de référence : il ne permet "
                        "pas encore de conclure. Refaites-en un dans 1 à 2 "
                        "semaines, puis encore un plus tard, pour voir si les "
                        "températures montent avec le temps.")
    reference = checkups[0]
    derniers = checkups[-2:]

    def plus_chaud(checkup):
        if not charges_comparables(reference, checkup):
            return False
        for cle in ("cpu_temp", "gpu_temp"):
            a = reference["mesures"].get(cle)
            b = checkup["mesures"].get(cle)
            if a is not None and b is not None and b - a >= HAUSSE_INQUIETANTE:
                return True
        return False

    if len(checkups) == 2:
        if plus_chaud(checkups[1]):
            return "orange", ("Les températures ont monté depuis le premier "
                              "check-up. Ce n'est pas encore confirmé : "
                              "refaites un check-up dans 1 à 2 semaines.")
        return "vert", ("Pas de hausse inquiétante depuis le premier check-up. "
                        "Continuez à en faire un de temps en temps.")
    if all(plus_chaud(c) for c in derniers):
        return "rouge", ("Les températures montent depuis plusieurs check-ups. "
                         "Il est temps de dépoussiérer l'ordinateur (ventilateurs, "
                         "ventirad du processeur et carte graphique).")
    if plus_chaud(derniers[-1]):
        return "orange", ("Le dernier check-up est plus chaud que la référence, "
                          "mais ce n'est pas encore confirmé. Refaites un "
                          "check-up dans 1 à 2 semaines.")
    return "vert", ("Les températures restent stables d'un check-up à l'autre : "
                    "pas besoin de nettoyage pour l'instant.")


# =====================================================================
# L'écran « Santé du PC » (et « Mon matériel », « Mes check-ups »)
# =====================================================================

VERT_FONCE = "#475950"  # vert pâle, pour remplir une pièce survolée


class EcranSante:
    # Tout l'écran Santé. self.app est la fenêtre de PC Fit : on y trouve
    # la zone d'affichage, la barre, les phrases et le bouton Retour.

    def __init__(self, app):
        self.app = app


    # Le PC est dessiné d'après la maquette (coordonnées de la maquette),
    # puis réduit pour tenir dans l'écran : voir point()
    ECHELLE_PC = 0.8
    LARGEUR_TOILE = 1240
    HAUTEUR_TOILE = 430
    PANNEAU_X = 850  # bord gauche du bloc d'état, à droite du PC

    # Pièces cliquables : formes dessinées (en coordonnées de la maquette).
    # ("rect", x1, y1, x2, y2), ("rond", x, y, rayon), ("trait", x1, y1, x2, y2)
    PIECES_PC = {
        "mb": [("rect", 470, 140, 770, 460)]
              + [("trait", 480, y, 505, y) for y in range(150, 300, 12)],
        "cpu": [("rect", 545, 185, 615, 255), ("rect", 560, 200, 600, 240)]
               + [("trait", x, 190, x, 250) for x in range(551, 612, 8)],
        "ram": [("rect", x, 170, x + 10, 285) for x in (650, 666, 682, 698)],
        "gpu": [("rect", 470, 330, 740, 385),
                ("rond", 545, 357, 20), ("rond", 545, 357, 5),
                ("rond", 640, 357, 20), ("rond", 640, 357, 5),
                ("rect", 490, 385, 620, 392)],
        "disk": [("rect", 480, 495, 610, 580),
                 ("rond", 545, 537, 28), ("rond", 545, 537, 4),
                 ("rect", 640, 520, 750, 580), ("trait", 655, 550, 735, 550)],
    }
    # Ordre de dessin : la carte mère d'abord, les autres pièces par-dessus
    ORDRE_PIECES = ["mb", "cpu", "ram", "gpu", "disk"]
    # Pastille d'état de chaque pièce, et point de départ du trait vers le bloc
    PASTILLES = {"mb": (760, 150), "cpu": (622, 182), "ram": (718, 168),
                 "gpu": (748, 333), "disk": (618, 495)}
    ANCRES = {"mb": (770, 420), "cpu": (615, 220), "ram": (708, 228),
              "gpu": (740, 357), "disk": (750, 550)}
    NOMS_PIECES = {"mb": "Carte mère", "cpu": "Processeur", "ram": "Mémoire (RAM)",
                   "gpu": "Carte graphique", "disk": "Disques"}
    COULEURS_SANTE = {"vert": VERT, "orange": ORANGE, "rouge": ROUGE, "gris": GRIS}

    def point(self, x, y):
        # Passe des coordonnées de la maquette à celles de l'écran
        x = self.LARGEUR_TOILE / 2 + (x - 640) * self.ECHELLE_PC
        y = 15 + (y - 110) * self.ECHELLE_PC
        return x, y

    def ecran_sante(self):
        if self.app.occupe:
            return
        self.app.vider_zone()
        self.sante_resultats = {}
        self.sante_choisi = None
        self.bouton_memoire = None

        haut = tk.Frame(self.app.zone, bg=FOND)
        haut.pack(fill="x")
        self.retour_sante = tk.Button(
            haut, text="← Retour", font=("Segoe UI", 11),
            command=self.app.afficher_menu, state="disabled",
        )
        self.retour_sante.pack(side="left", padx=15)
        tk.Label(
            haut, text="Faites défiler vers le bas pour voir « Mon matériel » ↓",
            font=("Segoe UI", 10, "italic"), fg=GRIS, bg=FOND,
        ).pack(side="right", padx=30)

        interieur = self.construire_defilement()
        self.toile = tk.Canvas(
            interieur, width=self.LARGEUR_TOILE, height=self.HAUTEUR_TOILE,
            bg=FOND, highlightthickness=0,
        )
        self.toile.pack()
        self.dessiner_pc()
        self.dessiner_legende()
        self.construire_materiel(interieur)

        self.app.demarrer("Examen de votre PC...", False, "sante")

        def avant(cle, nom, numero, total):
            self.app.fenetre.after(0, lambda: self.sante_avant(cle, nom))

        def apres(cle, resultat, numero, total):
            self.app.fenetre.after(
                0, lambda: self.sante_apres(cle, resultat, numero, total)
            )

        def tache():
            try:
                resultats, chemin = examiner_tout(avant, apres)
                erreur = None
            except Exception as e:
                resultats, erreur = {}, e
                outils.ecrire_rapport("Erreur", f"Erreur : {e}\n")
            self.app.fenetre.after(0, lambda: self.fin_sante(resultats, erreur))
            # Ensuite, la description du matériel pour « Mon matériel »
            try:
                materiel, erreur_materiel = lire_materiel(), None
            except Exception as e:
                materiel, erreur_materiel = None, e
            self.app.fenetre.after(
                0, lambda: self.afficher_materiel(materiel, erreur_materiel)
            )

        threading.Thread(target=tache, daemon=True).start()

    def dessiner_pc(self):
        toile = self.toile
        p = self.point

        # Le boîtier (pas cliquable) : traits fins
        toile.create_rectangle(*p(440, 110), *p(840, 610), outline=TEXTE)
        toile.create_rectangle(*p(455, 610), *p(485, 618), outline=TEXTE)
        toile.create_rectangle(*p(795, 610), *p(825, 618), outline=TEXTE)
        toile.create_rectangle(*p(785, 130), *p(825, 170), outline=GRIS)
        for y in (220, 290):  # les ventilateurs du boîtier
            for rayon in (24, 6):
                toile.create_oval(*p(805 - rayon, y - rayon),
                                  *p(805 + rayon, y + rayon), outline=GRIS)

        # Les pièces cliquables
        for cle in self.ORDRE_PIECES:
            etiquette = f"piece_{cle}"
            for forme in self.PIECES_PC[cle]:
                if forme[0] == "rect":
                    toile.create_rectangle(
                        *p(*forme[1:3]), *p(*forme[3:5]),
                        outline=TEXTE, fill=FOND, tags=etiquette,
                    )
                elif forme[0] == "rond":
                    x, y, r = forme[1:]
                    toile.create_oval(
                        *p(x - r, y - r), *p(x + r, y + r),
                        outline=TEXTE, fill=FOND, tags=etiquette,
                    )
                else:
                    toile.create_line(
                        *p(*forme[1:3]), *p(*forme[3:5]),
                        fill=TEXTE, tags=etiquette,
                    )
            self.rendre_cliquable(etiquette, cle)

        # Les pastilles d'état : vides au départ (○), comme les autres listes
        for cle, (x, y) in self.PASTILLES.items():
            x, y = p(x, y)
            toile.create_oval(
                x - 6, y - 6, x + 6, y + 6, outline=TEXTE, fill=FOND,
                width=1, tags=(f"pastille_{cle}",),
            )
            self.rendre_cliquable(f"pastille_{cle}", cle)

    def rendre_cliquable(self, etiquette, cle):
        self.toile.tag_bind(etiquette, "<Enter>", lambda e: self.survol_piece(cle, True))
        self.toile.tag_bind(etiquette, "<Leave>", lambda e: self.survol_piece(cle, False))
        self.toile.tag_bind(etiquette, "<Button-1>", lambda e: self.choisir_piece(cle))

    def dessiner_legende(self):
        toile = self.toile
        toile.create_text(
            30, 25, anchor="nw", width=380, fill=TEXTE, font=("Segoe UI", 11),
            text="Passez la souris sur une pièce de l'ordinateur, puis "
                 "cliquez dessus pour voir son état de santé. PC Fit regarde "
                 "seulement : rien n'est modifié.",
        )
        lignes = [(VERT, "va bien"), (ORANGE, "à surveiller"),
                  (ROUGE, "problème détecté"), (GRIS, "information non disponible")]
        # Sur deux colonnes, pour laisser de la place à l'encadré
        for numero, (couleur, texte) in enumerate(lignes):
            x = 34 + (numero % 2) * 150
            y = 102 + (numero // 2) * 22
            toile.create_oval(x, y - 5, x + 10, y + 5, fill=couleur, outline=couleur)
            toile.create_text(x + 18, y, anchor="w", text=texte, fill=TEXTE,
                              font=("Segoe UI", 10))
        self.dessiner_encadre_plantages()

    def dessiner_encadre_plantages(self):
        # Encadré à gauche : écrans bleus et arrêts brutaux des 30 derniers jours
        toile = self.toile
        toile.delete("encadre")
        x0, y0, x1 = 30, 142, 410
        fond = toile.create_rectangle(x0, y0, x1, y0 + 10, fill=CASE,
                                      outline=GRIS, tags="encadre")
        resultat = self.sante_resultats.get("plantages")
        y = toile.create_text(
            x0 + 16, y0 + 12, anchor="nw", fill=VERT, font=("Segoe UI", 12, "bold"),
            text="Écrans bleus et arrêts brutaux", tags="encadre",
        )
        y = toile.bbox(y)[3] + 2
        lignes = [("Sur les 30 derniers jours", GRIS, ("Segoe UI", 9))]
        if resultat is None:
            lignes.append(("Examen en cours...", TEXTE, ("Segoe UI", 10, "italic")))
        else:
            couleur = self.COULEURS_SANTE[resultat["niveau"]]
            toile.itemconfig(fond, outline=couleur)
            lignes.append((f"●  {resultat['resume']}", couleur, ("Segoe UI", 11, "bold")))
            lignes += [(d, TEXTE, ("Segoe UI", 10)) for d in resultat["details"]]
            lignes.append((resultat["conseil"], TEXTE, ("Segoe UI", 9, "italic")))
        for texte, couleur, police in lignes:
            element = toile.create_text(
                x0 + 16, y, anchor="nw", width=x1 - x0 - 32, text=texte,
                fill=couleur, font=police, tags="encadre",
            )
            y = toile.bbox(element)[3] + 4
        toile.coords(fond, x0, y0, x1, min(y + 8, self.HAUTEUR_TOILE - 2))

    def colorer_piece(self, cle, active):
        # Remplit toute la pièce en vert (active) ou la remet en traits fins
        for element in self.toile.find_withtag(f"piece_{cle}"):
            if self.toile.type(element) == "line":
                self.toile.itemconfig(
                    element, fill=VERT if active else TEXTE,
                    width=2 if active else 1,
                )
            else:
                self.toile.itemconfig(
                    element, fill=VERT_FONCE if active else FOND,
                    outline=VERT if active else TEXTE,
                    width=2 if active else 1,
                )

    def survol_piece(self, cle, dedans):
        self.toile.delete("bulle")
        if dedans:
            self.colorer_piece(cle, True)
            self.toile.config(cursor="hand2")
            if cle != self.sante_choisi:
                self.afficher_bulle(cle)
        else:
            if cle != self.sante_choisi:
                self.colorer_piece(cle, False)
            self.toile.config(cursor="")

    def afficher_bulle(self, cle):
        # Petite étiquette avec le nom de la pièce, à côté de la pièce
        x, y = self.point(*self.ANCRES[cle])
        texte = self.toile.create_text(
            x + 22, y + 14, anchor="w", text=self.NOMS_PIECES[cle],
            fill=VERT, font=("Segoe UI", 11), tags="bulle",
        )
        x1, y1, x2, y2 = self.toile.bbox(texte)
        fond = self.toile.create_rectangle(
            x1 - 10, y1 - 5, x2 + 10, y2 + 5,
            fill=CASE, outline=VERT, tags="bulle",
        )
        self.toile.tag_lower(fond, texte)

    def choisir_piece(self, cle):
        outils.noter_action(f"Pièce « {self.NOMS_PIECES[cle]} »")
        if self.sante_choisi and self.sante_choisi != cle:
            self.colorer_piece(self.sante_choisi, False)
        self.sante_choisi = cle
        self.colorer_piece(cle, True)
        self.toile.delete("bulle")
        self.dessiner_panneau(cle, anime=True)

    def effacer_panneau(self):
        self.toile.delete("panneau")
        self.toile.delete("trait")
        # Le bouton « Tester la mémoire » est un vrai bouton : on le détruit
        if getattr(self, "bouton_memoire", None):
            self.bouton_memoire.destroy()
            self.bouton_memoire = None

    def fermer_panneau(self):
        self.effacer_panneau()
        if self.sante_choisi:
            self.colorer_piece(self.sante_choisi, False)
        self.sante_choisi = None

    def dessiner_panneau(self, cle, anime=False):
        # Le bloc d'état à droite, relié à la pièce par un trait vert.
        # anime=True : le bloc se déroule de haut en bas.
        toile = self.toile
        self.effacer_panneau()
        x0, y0 = self.PANNEAU_X, 15
        x1 = self.LARGEUR_TOILE - 10
        largeur_texte = x1 - x0 - 40

        # Le trait : de la pièce vers le haut du bloc
        ax, ay = self.point(*self.ANCRES[cle])
        toile.create_line(
            ax, ay, x0 - 25, ay, x0, y0 + 40, fill=VERT, width=2, tags="trait",
        )
        toile.create_oval(ax - 4, ay - 4, ax + 4, ay + 4,
                          fill=VERT, outline=VERT, tags="trait")

        fond = toile.create_rectangle(
            x0, y0, x1, y0 + 10, fill=CASE, outline=VERT, width=2, tags="panneau",
        )
        resultat = self.sante_resultats.get(cle)
        lignes = [(self.NOMS_PIECES[cle], VERT, ("Segoe UI", 14, "bold"))]
        if resultat is None:
            lignes.append(("Examen en cours, patientez un instant...",
                           TEXTE, ("Segoe UI", 11, "italic")))
        else:
            if resultat["modele"]:
                lignes.append((resultat["modele"], TEXTE, ("Segoe UI", 11)))
            couleur = self.COULEURS_SANTE[resultat["niveau"]]
            lignes.append((f"●  {resultat['resume']}", couleur,
                           ("Segoe UI", 12, "bold")))
            for detail in resultat["details"]:
                lignes.append((detail, TEXTE, ("Segoe UI", 10)))
            lignes.append((resultat["conseil"], TEXTE, ("Segoe UI", 10, "italic")))

        textes = []
        y = y0 + 18
        for numero, (texte, couleur, police) in enumerate(lignes):
            if numero == 2 or (resultat and texte == resultat["conseil"]):
                y += 8  # un peu d'air avant l'état et avant le conseil
            element = toile.create_text(
                x0 + 20, y, anchor="nw", text=texte, fill=couleur, font=police,
                width=largeur_texte, tags="panneau",
            )
            y = toile.bbox(element)[3] + 6
            if anime:
                # caché jusqu'à ce que le bloc déroulé l'atteigne (la taille
                # se mesure avant de cacher : un texte caché n'a pas de taille)
                toile.itemconfig(element, state="hidden")
            textes.append((element, y))

        # Bloc de la mémoire : bouton pour faire tester la RAM par Windows
        if cle == "ram" and resultat is not None:
            prevu = getattr(self, "test_memoire_prevu", False)
            self.bouton_memoire = tk.Button(
                toile, font=("Segoe UI", 10, "bold"),
                text="Test prévu au prochain redémarrage" if prevu
                     else "Tester la mémoire",
                state="disabled" if prevu else "normal",
                command=lambda: self.tester_memoire(resultat),
            )
            bouton = toile.create_window(
                x0 + 20, y + 4, anchor="nw", window=self.bouton_memoire,
                tags="panneau",
            )
            if anime:
                toile.itemconfig(bouton, state="hidden")
            y += 40
            textes.append((bouton, y))

        croix = toile.create_text(
            x1 - 16, y0 + 14, text="✕", fill=TEXTE, font=("Segoe UI", 13),
            tags="panneau",
        )
        toile.tag_bind(croix, "<Enter>", lambda e: toile.itemconfig(croix, fill=ROUGE))
        toile.tag_bind(croix, "<Leave>", lambda e: toile.itemconfig(croix, fill=TEXTE))
        toile.tag_bind(croix, "<Button-1>", lambda e: self.fermer_panneau())

        bas = min(y + 12, self.HAUTEUR_TOILE - 5)
        if not anime:
            toile.coords(fond, x0, y0, x1, bas)
            return

        # Déroulement : le bloc grandit en 12 étapes, les lignes apparaissent
        # au fur et à mesure que le bloc les atteint
        def etape(numero):
            if not toile.winfo_exists() or not toile.find_withtag(fond):
                return
            hauteur = y0 + (bas - y0) * numero / 12
            toile.coords(fond, x0, y0, x1, hauteur)
            for element, fin in textes:
                if fin <= hauteur + 6:
                    toile.itemconfig(element, state="normal")
            if numero < 12:
                toile.after(18, lambda: etape(numero + 1))

        etape(1)

    def tester_memoire(self, resultat):
        # Programme le test de la mémoire de Windows pour le prochain
        # redémarrage, après avoir prévenu et demandé confirmation
        go = resultat.get("go") or 0
        ssd = resultat.get("ssd")
        minimum, maximum = estimation_test_memoire(go, ssd)
        disque = {
            True: "Windows est installé sur un SSD : le redémarrage sera rapide.",
            False: "Windows est installé sur un disque dur classique : comptez "
                   "quelques minutes de plus pour le redémarrage.",
            None: "PC Fit n'a pas pu savoir si Windows est sur un SSD ou sur un "
                  "disque dur : l'estimation compte large.",
        }[ssd]
        quantite = f" pour {go:.0f} Go de mémoire" if go else ""
        texte = (
            "Le test ne commence pas maintenant : il aura lieu au PROCHAIN "
            "REDÉMARRAGE de l'ordinateur.\n\n"
            f"Durée estimée : environ {en_heures(minimum)} à "
            f"{en_heures(maximum)}{quantite}.\n"
            "La durée dépend surtout de la quantité de mémoire : plus il y en "
            f"a, plus c'est long. {disque}\n\n"
            "Pendant le test, un écran bleu de Windows montre la progression : "
            "c'est normal. Ne touchez à rien et n'éteignez pas l'ordinateur. "
            "Il redémarre ensuite tout seul, et le résultat apparaîtra dans "
            "« Santé du PC ».\n\n"
            "Voulez-vous programmer le test pour le prochain redémarrage ?"
        )
        if not messagebox.askyesno("PC Fit - Tester la mémoire", texte,
                                   icon="warning", default="no"):
            return
        reussi, message = programmer_test_memoire()
        if not reussi:
            messagebox.showerror("PC Fit", message)
            return
        self.test_memoire_prevu = True
        if self.bouton_memoire:
            self.bouton_memoire.config(
                text="Test prévu au prochain redémarrage", state="disabled",
            )
        messagebox.showinfo(
            "PC Fit",
            f"{message}\n\nVous pouvez continuer à utiliser votre ordinateur "
            "normalement. Le test se lancera tout seul la prochaine fois que "
            "vous le redémarrerez.",
        )

    def sante_avant(self, cle, nom):
        # Pièce en cours d'examen : pastille jaune (▶)
        if not self.toile.winfo_exists():
            return
        self.app.etat.config(text=f"Examen : {nom}...")
        self.toile.itemconfig(f"pastille_{cle}", fill=JAUNE, outline=JAUNE)

    def sante_apres(self, cle, resultat, numero, total):
        # Pièce examinée : la pastille prend la couleur de son état
        if not self.toile.winfo_exists():
            return
        self.sante_resultats[cle] = resultat
        if cle == "plantages":
            self.dessiner_encadre_plantages()
        couleur = self.COULEURS_SANTE[resultat["niveau"]]
        self.toile.itemconfig(f"pastille_{cle}", fill=couleur, outline=couleur)
        self.app.barre.config(value=numero * 100 / total)
        if self.sante_choisi == cle:
            self.dessiner_panneau(cle)

    def fin_sante(self, resultats, erreur):
        self.app.arreter()
        self.retour_sante.config(state="normal")
        if erreur:
            self.app.etat.config(text="L'examen n'a pas fonctionné : voir le rapport")
            return
        self.app.barre.config(value=100)
        niveaux = [r["niveau"] for r in resultats.values()]
        morceaux = []
        for niveau, texte in (("vert", "en forme"), ("orange", "à surveiller"),
                              ("rouge", "avec un problème"),
                              ("gris", "sans information")):
            nombre = niveaux.count(niveau)
            if nombre:
                morceaux.append(f"{nombre} {texte}")
        self.app.etat.config(
            text="Examen terminé : " + ", ".join(morceaux)
                 + ". Rapport enregistré dans le dossier Rapports."
        )
        self.rotation_rappels()

    # ----- Mon matériel (sous le PC dessiné) -----

    def construire_defilement(self):
        # L'écran Santé est plus haut que la fenêtre : il défile à la molette.
        # Renvoie le cadre intérieur, où l'on place le PC et « Mon matériel ».
        cadre = tk.Frame(self.app.zone, bg=FOND)
        cadre.pack(fill="both", expand=True)
        toile = tk.Canvas(cadre, bg=FOND, highlightthickness=0)
        defilement = ttk.Scrollbar(cadre, command=toile.yview)
        interieur = tk.Frame(toile, bg=FOND)
        interieur.bind(
            "<Configure>",
            lambda e: toile.configure(scrollregion=toile.bbox("all")),
        )
        toile.create_window((0, 0), window=interieur, anchor="nw")
        toile.configure(yscrollcommand=defilement.set)
        defilement.pack(side="right", fill="y")
        toile.pack(side="left", fill="both", expand=True)

        def molette(evenement):
            if toile.winfo_exists():
                toile.yview_scroll(int(-evenement.delta / 120), "units")

        self.app.fenetre.bind_all("<MouseWheel>", molette)
        return interieur

    def arreter_sante(self):
        # Appelée en quittant l'écran Santé : on arrête les mesures,
        # les rappels et la molette
        if getattr(self, "capteurs", None):
            self.capteurs.arreter()
            self.capteurs = None
        if getattr(self, "id_rappel", None):
            self.app.phrase.config(text="")  # on efface le rappel affiché
        for nom in ("id_direct", "id_rappel", "id_checkup"):
            identifiant = getattr(self, nom, None)
            if identifiant:
                self.app.fenetre.after_cancel(identifiant)
                setattr(self, nom, None)
        self.app.fenetre.unbind_all("<MouseWheel>")

    def tableau_infos(self, parent, lignes, largeur=46):
        # Deux colonnes : le nom en vert, la valeur à côté
        cadre = tk.Frame(parent, bg=FOND)
        for numero, (nom, valeur) in enumerate(lignes):
            tk.Label(
                cadre, text=nom, font=("Segoe UI", 10, "bold"), fg=VERT, bg=FOND,
                anchor="w",
            ).grid(row=numero, column=0, sticky="nw", padx=(0, 12), pady=2)
            tk.Label(
                cadre, text=valeur, font=("Segoe UI", 10), fg=TEXTE, bg=FOND,
                anchor="w", justify="left", wraplength=largeur * 8,
            ).grid(row=numero, column=1, sticky="nw", pady=2)
        return cadre

    def lignes_direct(self, parent, cles):
        # Bloc « En direct » : une ligne par mesure (nom, valeur, barre).
        # cles : liste de (clé, nom, avec_barre). Les valeurs sont mises à
        # jour chaque seconde par maj_direct() (une mesure peut être
        # affichée dans plusieurs onglets).
        cadre = tk.Frame(parent, bg=CASE, padx=14, pady=10)
        tk.Label(cadre, text="En direct", font=("Segoe UI", 11, "bold"),
                 fg=VERT, bg=CASE).grid(row=0, column=0, columnspan=3,
                                        sticky="w", pady=(0, 6))
        for numero, (cle, nom, avec_barre) in enumerate(cles, start=1):
            tk.Label(cadre, text=nom, font=("Segoe UI", 10), fg=TEXTE, bg=CASE,
                     anchor="w").grid(row=numero, column=0, sticky="w", pady=2)
            valeur = tk.Label(cadre, text="...", font=("Segoe UI", 10, "bold"),
                              fg=TEXTE, bg=CASE, anchor="w", width=22)
            valeur.grid(row=numero, column=1, sticky="w", padx=10)
            barre = None
            if avec_barre:
                barre = ttk.Progressbar(cadre, length=160, maximum=100,
                                        style="vert.Horizontal.TProgressbar")
                barre.grid(row=numero, column=2, sticky="w")
            self.champs_direct.append((cle, valeur, barre))
        return cadre

    def construire_materiel(self, parent):
        tk.Label(
            parent, text="Mon matériel", font=("Segoe UI", 15, "bold"),
            fg=VERT, bg=FOND,
        ).pack(anchor="w", padx=30, pady=(20, 4))
        self.cadre_materiel = tk.Frame(parent, bg=FOND)
        self.cadre_materiel.pack(fill="x", padx=30, pady=(0, 30))
        tk.Label(
            self.cadre_materiel, text="Lecture de votre matériel après l'examen...",
            font=("Segoe UI", 11, "italic"), fg=TEXTE, bg=FOND,
        ).pack(anchor="w")

    def afficher_materiel(self, materiel, erreur):
        # Remplit les onglets de « Mon matériel », puis lance les mesures
        if not self.cadre_materiel.winfo_exists():
            return
        for element in self.cadre_materiel.winfo_children():
            element.destroy()
        if erreur:
            tk.Label(
                self.cadre_materiel, text="Windows n'a pas donné la description "
                "de votre matériel.", font=("Segoe UI", 11), fg=TEXTE, bg=FOND,
            ).pack(anchor="w")
            return

        self.champs_direct = []  # (clé, étiquette, barre) : une même mesure
        carnet = ttk.Notebook(self.cadre_materiel)
        carnet.pack(fill="x")

        def onglet(titre):
            page = tk.Frame(carnet, bg=FOND, padx=16, pady=14)
            carnet.add(page, text=titre)
            return page

        # Général
        page = onglet("Général")
        self.tableau_infos(page, materiel["general"], largeur=110).pack(anchor="w")

        # Processeur
        page = onglet("Processeur")
        self.tableau_infos(page, materiel["processeur"]).pack(side="left", anchor="n")
        self.lignes_direct(page, [
            ("cpu_charge", "Utilisation", True),
            ("cpu_mhz", "Fréquence actuelle", False),
            ("cpu_temp", "Température", False),
        ]).pack(side="right", anchor="n", padx=10)

        # RAM
        page = onglet("RAM")
        self.lignes_direct(page, [
            ("ram_pourcent", "Mémoire utilisée", True),
        ]).pack(anchor="w")
        barrettes = tk.Frame(page, bg=FOND)
        barrettes.pack(anchor="w", pady=(12, 0))
        for numero, barrette in enumerate(materiel["barrettes"]):
            self.tableau_infos(barrettes, barrette, largeur=22).grid(
                row=numero // 4, column=numero % 4, sticky="nw", padx=(0, 30), pady=6,
            )
        tk.Label(
            page, text="Windows ne donne pas l'utilisation de chaque barrette "
                       "séparément, seulement le total.",
            font=("Segoe UI", 9, "italic"), fg=GRIS, bg=FOND,
        ).pack(anchor="w", pady=(6, 0))

        # Carte graphique
        page = onglet("Carte graphique")
        self.tableau_infos(page, materiel["gpu"]).pack(side="left", anchor="n")
        if materiel["nvidia"]:
            mesures = [
                ("gpu_charge", "Utilisation", True),
                ("gpu_mhz", "Fréquence", False),
                ("gpu_mem_mhz", "Fréquence de la mémoire", False),
                ("gpu_temp", "Température", False),
                ("gpu_ventilateur", "Ventilateur", True),
                ("gpu_watts", "Consommation", False),
                ("gpu_mem", "Mémoire vidéo utilisée", True),
            ]
        else:
            mesures = [("gpu_charge_windows", "Utilisation", True)]
        cote = tk.Frame(page, bg=FOND)
        cote.pack(side="right", anchor="n", padx=10)
        self.lignes_direct(cote, mesures).pack(anchor="n")
        if not materiel["nvidia"]:
            tk.Label(
                cote, text="Pour cette carte, Windows ne donne que l'utilisation.",
                font=("Segoe UI", 9, "italic"), fg=GRIS, bg=FOND,
            ).pack(anchor="w", pady=(6, 0))

        # Entretien
        page = onglet("Entretien")
        gauche = tk.Frame(page, bg=FOND)
        gauche.pack(side="left", anchor="n")
        mesures = [("cpu_temp", "Processeur", False)]
        mesures.append(("gpu_temp", "Carte graphique", False) if materiel["nvidia"]
                       else ("gpu_temp_absente", "Carte graphique", False))
        self.lignes_direct(gauche, mesures).pack(anchor="w")
        self.etiquette_entretien = tk.Label(
            gauche, text="", font=("Segoe UI", 10), fg=TEXTE, bg=FOND,
            justify="left", wraplength=480,
        )
        self.etiquette_entretien.pack(anchor="w", pady=(8, 0))
        disques = self.sante_resultats.get("disk")
        if disques and disques["details"]:
            tk.Label(gauche, text="Disques (au moment de l'examen)",
                     font=("Segoe UI", 10, "bold"), fg=VERT, bg=FOND,
                     ).pack(anchor="w", pady=(10, 2))
            for detail in disques["details"]:
                tk.Label(gauche, text=f"•  {detail}", font=("Segoe UI", 9),
                         fg=TEXTE, bg=FOND, wraplength=480, justify="left",
                         ).pack(anchor="w")
        self.construire_bloc_checkup(gauche)
        droite = tk.Frame(page, bg=FOND)
        droite.pack(side="right", anchor="n", padx=10)
        tk.Label(droite, text="Bons réflexes", font=("Segoe UI", 11, "bold"),
                 fg=VERT, bg=FOND).pack(anchor="w", pady=(0, 4))
        for rappel in PHRASES["rappels"]:
            tk.Label(droite, text=f"•  {rappel}", font=("Segoe UI", 9),
                     fg=TEXTE, bg=FOND, wraplength=520, justify="left",
                     ).pack(anchor="w", pady=1)

        self.capteurs = Capteurs()
        self.capteurs.demarrer(materiel["nvidia"])
        self.maj_direct()

    def format_mesure(self, cle, m):
        # Texte affiché pour une mesure, et la valeur de sa barre (0 à 100)
        def v(nom):
            return m.get(nom)

        if cle == "gpu_temp_absente":
            return "Windows ne la donne pas", None
        valeur = v(cle)
        if cle == "gpu_mem":
            utilisee, totale = v("gpu_mem_utilisee"), v("gpu_mem_totale")
            if utilisee is None or not totale:
                return "...", None
            return (f"{utilisee / 1024:.1f} Go sur {totale / 1024:.0f} Go",
                    100 * utilisee / totale)
        if valeur is None:
            if cle == "cpu_temp":
                return "Windows ne la donne pas", None
            return "...", None
        if cle == "ram_pourcent":
            return (f"{v('ram_utilisee') / 1024**3:.1f} Go sur "
                    f"{v('ram_total') / 1024**3:.0f} Go ({valeur:.0f} %)", valeur)
        if cle in ("cpu_charge", "gpu_charge", "gpu_charge_windows", "gpu_ventilateur"):
            return f"{valeur:.0f} %", valeur
        if cle in ("cpu_mhz", "gpu_mhz", "gpu_mem_mhz"):
            if valeur >= 1000:
                return f"{valeur / 1000:.2f} GHz", None
            return f"{valeur:.0f} MHz", None
        if cle in ("cpu_temp", "gpu_temp"):
            return f"{valeur:.0f} °C", None
        if cle == "gpu_watts":
            texte = f"{valeur:.0f} W"
            if v("gpu_watts_max"):
                texte += f" (maximum {v('gpu_watts_max'):.0f} W)"
            return texte, None
        return str(valeur), None

    def couleur_temperature(self, cle, valeur):
        # Processeur : chaud au-dessus de 80 °C ; carte graphique : 75 °C
        if valeur is None or cle not in ("cpu_temp", "gpu_temp"):
            return TEXTE
        chaud, tres_chaud = (75, 85) if cle == "gpu_temp" else (80, 90)
        if valeur > tres_chaud:
            return ROUGE
        if valeur > chaud:
            return ORANGE
        return VERT

    def maj_direct(self):
        # Met à jour les mesures affichées, chaque seconde
        self.id_direct = None
        if not getattr(self, "capteurs", None):
            return
        m = dict(self.capteurs.mesures)
        for cle, valeur, barre in self.champs_direct:
            if not valeur.winfo_exists():
                continue
            texte, pourcent = self.format_mesure(cle, m)
            valeur.config(text=texte, fg=self.couleur_temperature(cle, m.get(cle)))
            if barre is not None and pourcent is not None:
                barre.config(value=pourcent)

        # Conseil d'entretien selon les températures du moment
        if getattr(self, "etiquette_entretien", None) and \
                self.etiquette_entretien.winfo_exists():
            chaud = [nom for cle, nom in (("cpu_temp", "le processeur"),
                                          ("gpu_temp", "la carte graphique"))
                     if self.couleur_temperature(cle, m.get(cle)) in (ORANGE, ROUGE)]
            if chaud:
                verbe = "chauffent" if len(chaud) > 1 else "chauffe"
                texte = (f"En ce moment, {' et '.join(chaud)} {verbe} beaucoup. "
                         "Si c'est souvent le cas sans jeu ni gros travail en "
                         "cours, un dépoussiérage s'impose.")
            else:
                texte = "Les températures du moment sont normales."
            self.etiquette_entretien.config(text=texte)
        self.id_direct = self.app.fenetre.after(1000, self.maj_direct)

    # ----- check-ups (onglet Entretien et écran « Mes check-ups ») -----

    def construire_bloc_checkup(self, parent):
        cadre = tk.Frame(parent, bg=CASE, padx=14, pady=10)
        cadre.pack(anchor="w", fill="x", pady=(14, 0))
        tk.Label(cadre, text="Check-up d'entretien", font=("Segoe UI", 11, "bold"),
                 fg=VERT, bg=CASE).pack(anchor="w")
        tk.Label(
            cadre, font=("Segoe UI", 9), fg=TEXTE, bg=CASE, justify="left",
            wraplength=470,
            text=f"Pendant {DUREE_CHECKUP_SECONDES} secondes, PC Fit mesure "
                 "les températures et l'utilisation de votre PC, puis les garde "
                 "en mémoire. En comparant les check-ups faits à quelques "
                 "semaines d'écart, on voit si votre PC chauffe de plus en plus "
                 "et s'il a besoin d'un nettoyage. Comptez au moins "
                 f"{DELAI_CHECKUP_JOURS} jours entre deux check-ups "
                 "(l'idéal : 1 à 2 semaines).",
        ).pack(anchor="w", pady=(2, 6))
        self.etat_checkup = tk.Label(cadre, font=("Segoe UI", 9, "italic"),
                                     fg=TEXTE, bg=CASE, justify="left",
                                     wraplength=470)
        self.etat_checkup.pack(anchor="w")
        boutons = tk.Frame(cadre, bg=CASE)
        boutons.pack(anchor="w", pady=(8, 0))
        self.bouton_checkup = tk.Button(
            boutons, text="Lancer un check-up", font=("Segoe UI", 10, "bold"),
            command=self.lancer_checkup,
        )
        self.bouton_checkup.pack(side="left")
        self.bouton_historique = tk.Button(
            boutons, text="Voir mes check-ups", font=("Segoe UI", 10),
            command=self.ecran_checkups,
        )
        self.bouton_historique.pack(side="left", padx=10)
        self.maj_bloc_checkup()

    def maj_bloc_checkup(self):
        # Bouton disponible ou non selon la date du dernier check-up
        checkups = lire_checkups()
        prochain = prochain_checkup(checkups)
        if not checkups:
            texte = "Aucun check-up pour l'instant : le premier servira de référence."
        else:
            texte = (f"{len(checkups)} check-up(s) enregistré(s). Le dernier : "
                     f"{date_lisible(checkups[-1])}.")
        if prochain:
            texte += f"\nProchain check-up possible à partir du {prochain:%d/%m/%Y}."
            self.bouton_checkup.config(
                state="disabled", text=f"Possible à partir du {prochain:%d/%m}",
            )
        else:
            self.bouton_checkup.config(state="normal", text="Lancer un check-up")
        self.bouton_historique.config(state="normal" if checkups else "disabled")
        self.etat_checkup.config(text=texte)

    def lancer_checkup(self):
        if self.app.occupe or not getattr(self, "capteurs", None):
            return
        if not messagebox.askyesno(
            "PC Fit - Check-up",
            f"Pendant {DUREE_CHECKUP_SECONDES} secondes, PC Fit va mesurer "
            "les températures et l'utilisation de votre ordinateur.\n\n"
            "Pour que les check-ups se comparent bien d'une fois sur l'autre :\n"
            "• fermez les jeux et les gros programmes ;\n"
            "• ne touchez pas à l'ordinateur pendant la mesure.\n\n"
            "Lancer le check-up maintenant ?",
        ):
            return
        self.echantillons = []
        self.app.demarrer("Check-up en cours, ne touchez à rien...", False, "checkup")
        self.retour_sante.config(state="disabled")
        self.bouton_checkup.config(state="disabled")
        self.bouton_historique.config(state="disabled")
        self.id_checkup = self.app.fenetre.after(2000, self.mesure_checkup)

    def mesure_checkup(self):
        # Une mesure toutes les 2 secondes, pendant toute la durée du check-up
        self.id_checkup = None
        if not getattr(self, "capteurs", None):
            return
        self.echantillons.append(dict(self.capteurs.mesures))
        total = DUREE_CHECKUP_SECONDES // 2
        self.app.barre.config(value=len(self.echantillons) * 100 / total)
        if len(self.echantillons) < total:
            self.id_checkup = self.app.fenetre.after(2000, self.mesure_checkup)
            return
        self.app.arreter()
        self.retour_sante.config(state="normal")
        try:
            enregistrer_checkup(self.echantillons, self.sante_resultats)
        except OSError as erreur:
            self.maj_bloc_checkup()
            messagebox.showerror("PC Fit", f"Le check-up n'a pas pu être "
                                           f"enregistré.\n\n{erreur}")
            return
        self.app.etat.config(text="Check-up enregistré dans le dossier Historique.")
        self.ecran_checkups()

    def ecran_checkups(self):
        # Ancien check-up à gauche, nouveau à droite, ce qui a changé au milieu
        if self.app.occupe:
            return
        self.app.vider_zone()
        self.app.bouton_retour()
        outils.titre(self.app.zone, "Mes check-ups")
        checkups = lire_checkups()
        if not checkups:
            outils.message(self.app.zone, "Aucun check-up pour l'instant.")
            return
        self.app.etat.config(text=f"{len(checkups)} check-up(s) enregistré(s)")
        nouveau = checkups[-1]
        anciens = checkups[:-1]

        entete = tk.Frame(self.app.zone, bg=FOND)
        entete.pack(fill="x", padx=40)
        for colonne, poids in ((0, 1), (1, 2), (2, 1)):
            entete.columnconfigure(colonne, weight=poids, uniform="c")
        gauche = tk.Frame(entete, bg=FOND)
        gauche.grid(row=0, column=0, sticky="w")
        tk.Label(gauche, text="Ancien check-up", font=("Segoe UI", 11, "bold"),
                 fg=VERT, bg=FOND).pack(anchor="w")
        choix_ancien = tk.StringVar()
        if anciens:
            dates = [date_lisible(c) for c in anciens]
            liste = ttk.Combobox(gauche, values=dates, textvariable=choix_ancien,
                                 state="readonly", width=22)
            liste.pack(anchor="w")
            choix_ancien.set(dates[-1])
        else:
            tk.Label(gauche, text="aucun pour l'instant", font=("Segoe UI", 10),
                     fg=TEXTE, bg=FOND).pack(anchor="w")
        tk.Label(entete, text="Ce qui a changé", font=("Segoe UI", 11, "bold"),
                 fg=VERT, bg=FOND).grid(row=0, column=1)
        droite = tk.Frame(entete, bg=FOND)
        droite.grid(row=0, column=2, sticky="e")
        tk.Label(droite, text="Nouveau check-up", font=("Segoe UI", 11, "bold"),
                 fg=VERT, bg=FOND).pack(anchor="e")
        tk.Label(droite, text=date_lisible(nouveau), font=("Segoe UI", 10),
                 fg=TEXTE, bg=FOND).pack(anchor="e")

        tableau = tk.Frame(self.app.zone, bg=FOND)
        tableau.pack(fill="x", padx=40, pady=(8, 0))
        bas = tk.Frame(self.app.zone, bg=FOND)
        bas.pack(fill="x", padx=40, pady=(8, 0))

        def afficher(*_):
            for element in tableau.winfo_children() + bas.winfo_children():
                element.destroy()
            for colonne, poids in ((0, 1), (1, 2), (2, 1)):
                tableau.columnconfigure(colonne, weight=poids, uniform="c")
            ancien = None
            if anciens:
                dates = [date_lisible(c) for c in anciens]
                ancien = anciens[dates.index(choix_ancien.get())]
            for ligne, (nom, a, b, difference, couleur) in enumerate(
                    comparer(ancien, nouveau)):
                fond = CASE if ligne % 2 == 0 else FOND
                tk.Label(tableau, text=a, font=("Segoe UI", 10), fg=TEXTE, bg=fond,
                         anchor="w", padx=8).grid(row=ligne, column=0, sticky="ew")
                milieu = tk.Frame(tableau, bg=fond)
                milieu.grid(row=ligne, column=1, sticky="ew")
                tk.Label(milieu, text=nom, font=("Segoe UI", 10), fg=TEXTE,
                         bg=fond).pack(side="left", padx=8)
                tk.Label(milieu, text=difference or "—",
                         font=("Segoe UI", 10, "bold"),
                         fg=self.COULEURS_SANTE[couleur] if couleur != "gris" else TEXTE,
                         bg=fond).pack(side="right", padx=8)
                tk.Label(tableau, text=b, font=("Segoe UI", 10), fg=TEXTE, bg=fond,
                         anchor="e", padx=8).grid(row=ligne, column=2, sticky="ew")

            remarques = []
            if ancien:
                jours = (nouveau["date_objet"] - ancien["date_objet"]).days
                remarques.append(f"{jours} jour(s) entre ces deux check-ups.")
                if not charges_comparables(ancien, nouveau):
                    remarques.append("Attention : le PC était bien plus occupé "
                                     "pendant l'un des deux check-ups, la "
                                     "comparaison des températures est moins fiable.")
            if remarques:
                tk.Label(bas, text=" ".join(remarques), font=("Segoe UI", 9, "italic"),
                         fg=GRIS, bg=FOND, wraplength=1100, justify="left",
                         ).pack(anchor="w")
            niveau, texte = verdict(checkups)
            couleur = self.COULEURS_SANTE[niveau]
            cadre = tk.Frame(bas, bg=CASE, highlightbackground=couleur,
                             highlightthickness=2, padx=14, pady=8)
            cadre.pack(fill="x", pady=(6, 0))
            tk.Label(cadre, text=f"●  Bilan sur {len(checkups)} check-up(s)",
                     font=("Segoe UI", 11, "bold"), fg=couleur, bg=CASE,
                     ).pack(anchor="w")
            tk.Label(cadre, text=texte, font=("Segoe UI", 10), fg=TEXTE, bg=CASE,
                     wraplength=1100, justify="left").pack(anchor="w")

        choix_ancien.trace_add("write", afficher)
        afficher()

    def rotation_rappels(self):
        # Rappels d'entretien sous la barre, toutes les 5 secondes
        self.id_rappel = None
        if self.app.occupe or not PHRASES.get("rappels"):
            return
        if not hasattr(self, "rappels") or not self.rappels:
            self.rappels = PHRASES["rappels"][:]
            random.shuffle(self.rappels)
        self.app.phrase.config(text=f"Rappel : {self.rappels.pop(0)}")
        self.id_rappel = self.app.fenetre.after(5000, self.rotation_rappels)
