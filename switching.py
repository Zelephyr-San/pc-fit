"""Switching : allumer ou éteindre des périphériques, et régler la confidentialité
(version 0.5).

Deux parties :

1. Les périphériques (souris, claviers, manettes de jeu, joysticks et
   throttles, webcams, micros, sorties du son, Bluetooth, Wi-Fi, disques
   externes et clés USB).
   PC Fit ne montre qu'une liste sûre. Il ne montre JAMAIS :
       - le disque où est installé Windows, ni celui où se trouve PC Fit,
       - la carte graphique,
       - les contrôleurs et ports USB,
       - la souris et le clavier intégrés d'un ordinateur portable.
   Garde-fous :
       - la dernière souris et le dernier clavier qui marchent ont un cadenas,
       - pour une souris, un clavier, le Wi-Fi ou le Bluetooth, l'interface
         demande « Garder ce changement ? » et rallume tout seul après
         15 secondes si personne ne répond,
       - PC Fit note ce qu'il a éteint (Historique\\Peripheriques_eteints.json)
         pour pouvoir tout rallumer, même après un redémarrage.
   Attention : un périphérique éteint par Windows reste éteint après un
   redémarrage, jusqu'à ce qu'on le rallume.

2. La confidentialité : les réglages officiels de Windows (les mêmes que
   dans Paramètres > Confidentialité), écrits dans le registre.
   Pas de pare-feu, pas de fichier hosts : internet et Windows Update ne sont
   jamais touchés. Chaque réglage se remet comme avant d'un clic.

Tout vient de Windows lui-même (PowerShell et registre), rien d'externe.

La fin du fichier (classe EcranSwitching) affiche l'écran dans la fenêtre
de PC Fit.
"""

import json
import re
import sys
import threading
import tkinter as tk
import winreg
from pathlib import Path
from tkinter import messagebox, ttk

import outils
from health import en_liste, powershell
from outils import CASE, FOND, GRIS, JAUNE, ORANGE, ROUGE, TEXTE, VERT

# Conteneur de « l'ordinateur lui-même » : les pièces intégrées au PC
CONTENEUR_PC = "00000000-0000-0000-ffff-ffffffffffff"

# Code Windows d'un périphérique désactivé
DESACTIVE = 22
# Codes qui veulent dire « Windows le fera au prochain redémarrage »
REDEMARRAGE = (14, 21, 47)

# Secondes avant de rallumer tout seul une souris, un clavier, le Wi-Fi...
DELAI_ANNULATION = 15

# Fabricants, retrouvés grâce à l'identifiant USB (VID) du périphérique
FABRICANTS = {
    "046D": "Logitech", "1B1C": "Corsair", "1532": "Razer",
    "045E": "Microsoft", "413C": "Dell", "03F0": "HP", "17EF": "Lenovo",
    "1038": "SteelSeries", "0951": "HyperX",
    "2516": "Cooler Master", "3434": "Keychron", "05AC": "Apple",
    "0B05": "ASUS", "1E7D": "Roccat", "0738": "Mad Catz",
    "054C": "Sony", "057E": "Nintendo", "1058": "Western Digital",
    "0BC2": "Seagate", "0781": "SanDisk", "04E8": "Samsung",
    "0930": "Toshiba", "0480": "Toshiba", "059F": "LaCie",
    "8564": "Transcend", "0BDA": "Realtek", "8087": "Intel",
    "0CF3": "Qualcomm", "04CA": "Lite-On", "13D3": "AzureWave",
    "1395": "EPOS Sennheiser", "1397": "Behringer", "046A": "Cherry",
    "04F2": "Chicony", "093A": "PixArt", "24AE": "Rapoo", "1A86": "QinHeng",
    "0D8C": "C-Media", "1235": "Focusrite", "0B0E": "Jabra",
    "047F": "Plantronics", "2B7E": "Hikvision", "1E4E": "Cubeternet",
    "0C45": "Microdia", "32E4": "HD Camera", "2A70": "OnePlus",
    "18D1": "Google", "22B8": "Motorola", "0FCE": "Sony",
    "152D": "JMicron", "174C": "ASMedia", "05E3": "Genesys",
    "090C": "Silicon Motion", "13FE": "Phison", "1F75": "Innostor",
    "0E8D": "MediaTek", "0A12": "Cambridge Silicon Radio", "8086": "Intel",
    # Manettes, joysticks, throttles et volants
    "045E": "Microsoft", "054C": "Sony", "057E": "Nintendo",
    "044F": "Thrustmaster", "06A3": "Saitek", "0738": "Mad Catz",
    "231D": "VKB", "3344": "Virpil", "4098": "Winwing", "0E6F": "PDP",
    "0F0D": "Hori", "2DC8": "8BitDo", "28DE": "Valve", "24C6": "PowerA",
    "0EB7": "Fanatec", "16D0": "Simucube",
}

# Noms trop vagues donnés par Windows : on cherche mieux
NOMS_VAGUES = (
    "usb input device", "périphérique d'entrée usb", "usb composite device",
    "périphérique usb composite", "hid-compliant mouse", "souris hid",
    "hid keyboard device", "périphérique clavier hid", "usb receiver",
    "périphérique d'interface utilisateur", "usb device",
    "hid-compliant game controller", "contrôleur de jeu compatible hid",
    "hid-compliant vendor-defined device",
    "périphérique conforme aux spécifications hid défini par le fournisseur",
)

MOTS_CLAVIER = ("keyboard", "clavier", "keypad")
MOTS_RECEPTEUR = ("receiver", "récepteur", "dongle", "unifying", "lightspeed",
                  "nano", "wireless")
MOTS_SOURIS_CLAVIER = ("mouse", "souris", "keyboard", "clavier", "keypad")

# Manettes de jeu : Windows leur donne une « étiquette d'usage » HID qui ne
# dépend pas de la langue (4 = joystick, 5 = manette, 8 = multi-axes).
USAGE_JEU = re.compile(r"HID_DEVICE_UP:0001_U:000([458])", re.I)
CLASSES_XBOX = ("XnaComposite", "XboxComposite")
# Le nom dit-il ce que c'est ? (cherché dans l'ordre)
SORTES_JEU = (
    (("throttle", "manette des gaz"), "Simulation de vol (throttle)"),
    (("rudder", "pedal", "palonnier"), "Simulation de vol (palonnier)"),
    (("joystick", "hotas", "flight", "warthog", "gladiator", "t.16000",
      "t16000", "x52", "x56"), "Simulation de vol (joystick)"),
    (("wheel", "volant"), "Volant de jeu"),
)


# ---------- Mémoire de ce que PC Fit a éteint ----------

def fichier_memoire():
    dossier = outils.dossier_pc_fit() / "Historique"
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier / "Peripheriques_eteints.json"


def lire_memoire():
    try:
        return json.loads(fichier_memoire().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def ecrire_memoire(memoire):
    try:
        fichier_memoire().write_text(
            json.dumps(memoire, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass


# ---------- Petits outils ----------

def fabricant(texte):
    trouve = re.search(r"VID_([0-9A-F]{4})", texte or "", re.I)
    return FABRICANTS.get(trouve.group(1).upper()) if trouve else None


def avec_fabricant(nom, *identifiants):
    # Ajoute la marque devant le nom, si on la connaît et qu'elle n'y est pas
    for identifiant in identifiants:
        marque = fabricant(identifiant)
        if marque:
            if marque.lower() not in nom.lower():
                return f"{marque} {nom}"
            return nom
    return nom


def est_vague(nom):
    return not nom or nom.strip().lower() in NOMS_VAGUES


def contient(texte, mots):
    texte = (texte or "").lower()
    return any(mot in texte for mot in mots)


def guillemets(texte):
    # Met un texte entre guillemets simples pour PowerShell
    return "'" + texte.replace("'", "''") + "'"


# ---------- Lecture des périphériques ----------

SCRIPT_LISTE = r"""
$classes = 'Mouse','Keyboard','HIDClass','USB','Bluetooth','Camera','Image',
           'AudioEndpoint','DiskDrive','Net','XnaComposite','XboxComposite'
$tous = @(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
          Where-Object { $classes -contains $_.Class })
$ids = @($tous | ForEach-Object { $_.InstanceId })
$props = @{}
if ($ids.Count -gt 0) {
    Get-PnpDeviceProperty -InstanceId $ids -ErrorAction SilentlyContinue -KeyName `
        'DEVPKEY_Device_ContainerId','DEVPKEY_Device_Parent',
        'DEVPKEY_Device_BusReportedDeviceDesc','DEVPKEY_Device_HardwareIds' |
    ForEach-Object {
        if (-not $props.ContainsKey($_.InstanceId)) { $props[$_.InstanceId] = @{} }
        if ($_.Data) { $props[$_.InstanceId][$_.KeyName] = "$($_.Data)" }
    }
}
$appareils = @(foreach ($d in $tous) {
    $p = $props[$d.InstanceId]
    if (-not $p) { $p = @{} }
    [ordered]@{
        id = $d.InstanceId
        nom = "$($d.FriendlyName)"
        classe = "$($d.Class)"
        code = [int]$d.ConfigManagerErrorCode
        conteneur = "$($p['DEVPKEY_Device_ContainerId'])"
        parent = "$($p['DEVPKEY_Device_Parent'])"
        produit = "$($p['DEVPKEY_Device_BusReportedDeviceDesc'])"
        materiel = "$($p['DEVPKEY_Device_HardwareIds'])"
    }
})
$wifi = @(Get-NetAdapter -Physical -ErrorAction SilentlyContinue |
    Where-Object { $_.NdisPhysicalMedium -eq 9 -or "$($_.PhysicalMediaType)" -match '802\.11' } |
    ForEach-Object { [ordered]@{ id = "$($_.PnPDeviceID)"; nom = "$($_.InterfaceDescription)" } })
$exclus = @()
foreach ($l in @($env:SystemDrive.Substring(0, 1), '__LETTRE__')) {
    try { $exclus += [int](Get-Partition -DriveLetter $l -ErrorAction Stop).DiskNumber } catch {}
}
$disques = @(Get-CimInstance Win32_DiskDrive -ErrorAction SilentlyContinue | ForEach-Object {
    [ordered]@{
        id = "$($_.PNPDeviceID)"
        modele = "$($_.Model)"
        taille = [double]$_.Size
        media = "$($_.MediaType)"
        exclu = ($exclus -contains [int]$_.Index)
    }
})
@{ appareils = $appareils; wifi = $wifi; disques = $disques } |
    ConvertTo-Json -Depth 4 -Compress
"""


def nouvel_element(cle, nom, fonction, categorie, noeuds, allume,
                   sensible=False, confirmation=None, roles=(), bluetooth=False):
    return {
        "cle": cle, "nom": nom, "fonction": fonction, "categorie": categorie,
        "noeuds": noeuds, "allume": allume, "sensible": sensible,
        "confirmation": confirmation, "roles": list(roles),
        "bluetooth": bluetooth, "verrou": None,
    }


def racines_de(membres):
    # Les « racines » : le haut de l'objet, branché sur l'ordinateur.
    # Les éteindre éteint tout l'objet.
    ids = {a["id"].upper() for a in membres}
    return [
        a for a in membres
        if a["parent"].upper() not in ids
        and a["id"].upper().startswith(("USB\\", "BTHENUM\\", "BTHLE"))
    ]


def meilleur_nom(racines, membres):
    for a in racines + membres:
        for candidat in (a.get("produit"), a.get("nom")):
            if not est_vague(candidat):
                return candidat.strip()
    return ""


def est_manette(membres):
    # Vrai si cet objet physique est une manette, un joystick, un throttle...
    # Une souris ou un clavier qui aurait aussi cette étiquette reste une
    # souris ou un clavier (on regarde son nom).
    jeu = any(
        a["classe"] in CLASSES_XBOX or USAGE_JEU.search(a.get("materiel") or "")
        for a in membres
        if not a["id"].upper().startswith(("ROOT\\", "SWD\\"))
    )
    if not jeu:
        return False
    souris_clavier = any(a["classe"] in ("Mouse", "Keyboard") for a in membres)
    if souris_clavier and contient(meilleur_nom(racines_de(membres), membres),
                                   MOTS_SOURIS_CLAVIER):
        return False
    return True


def sorte_de_manette(nom, membres):
    for mots, fonction in SORTES_JEU:
        if contient(nom, mots):
            return fonction
    usages = set()
    for a in membres:
        usages.update(USAGE_JEU.findall(a.get("materiel") or ""))
    if "4" in usages and "5" not in usages:
        return "Manette ou joystick"
    return "Manette de jeu"


def lire_peripheriques():
    # Renvoie la liste des périphériques qu'on peut allumer et éteindre.
    # Chaque élément est un dictionnaire (voir nouvel_element).
    lettre_pc_fit = (outils.dossier_pc_fit().drive or "C:")[0]
    d = powershell(SCRIPT_LISTE.replace("__LETTRE__", lettre_pc_fit))
    appareils = en_liste(d.get("appareils"))
    par_id = {a["id"].upper(): a for a in appareils}
    elements = []

    # --- Souris et claviers, rangés par objet physique (conteneur) ---
    internes = {"souris": 0, "clavier": 0}
    conteneurs = {}
    for a in appareils:
        conteneur = (a.get("conteneur") or "").strip("{}").lower()
        if a["classe"] in ("Mouse", "Keyboard"):
            virtuel = a["id"].upper().startswith(("ROOT\\", "SWD\\"))
            if (not conteneur or conteneur == CONTENEUR_PC) and not virtuel:
                if a["code"] == 0:
                    role = "souris" if a["classe"] == "Mouse" else "clavier"
                    internes[role] += 1
                continue
        if conteneur and conteneur != CONTENEUR_PC:
            conteneurs.setdefault(conteneur, []).append(a)

    for conteneur, membres in conteneurs.items():
        # --- Manettes de jeu, joysticks, throttles, volants ---
        if est_manette(membres):
            racines = racines_de(membres)
            if not racines:
                continue
            nom = meilleur_nom(racines, membres)
            xbox = [a for a in racines if a["classe"] in CLASSES_XBOX]
            if xbox and xbox[0]["nom"]:
                nom = xbox[0]["nom"]  # « Contrôleur XBOX 360 pour Windows »
            fonction = sorte_de_manette(nom, membres)
            bluetooth = racines[0]["id"].upper().startswith("BTH")
            if bluetooth:
                fonction += " (Bluetooth)"
            if not contient(nom, ("xbox",)):
                nom = avec_fabricant(nom or "Manette de jeu",
                                     *(a["id"] for a in racines))
            elements.append(nouvel_element(
                "manette:" + conteneur, nom, fonction, "manette",
                [a["id"] for a in racines],
                all(a["code"] != DESACTIVE for a in racines),
                bluetooth=bluetooth,
            ))
            continue

        a_souris = any(a["classe"] == "Mouse" for a in membres)
        a_clavier = any(a["classe"] == "Keyboard" for a in membres)
        if not (a_souris or a_clavier):
            continue
        if any(a["classe"] == "AudioEndpoint" for a in membres):
            continue  # un casque avec des touches de volume, pas un clavier
        racines = racines_de(membres)
        if not racines:
            continue
        nom = meilleur_nom(racines, membres)
        bluetooth = racines[0]["id"].upper().startswith("BTH")
        texte = nom.lower()
        if a_souris and a_clavier and contient(texte, MOTS_RECEPTEUR):
            fonction, roles = "Récepteur sans fil (souris, clavier)", ("souris", "clavier")
        elif a_clavier and (not a_souris or contient(texte, MOTS_CLAVIER)):
            fonction, roles = "Clavier de l'ordinateur", ("clavier",)
            if a_souris:
                roles = ("clavier", "souris")
        else:
            fonction, roles = "Souris de l'ordinateur", ("souris",)
        if bluetooth:
            fonction += " (Bluetooth)"
        if not nom:
            nom = "Souris" if roles[0] == "souris" else "Clavier"
        nom = avec_fabricant(nom, *(a["id"] for a in racines))
        allume = all(a["code"] != DESACTIVE for a in racines)
        elements.append(nouvel_element(
            "entree:" + conteneur, nom, fonction, "entree",
            [a["id"] for a in racines], allume, sensible=True,
            roles=roles, bluetooth=bluetooth,
        ))

    # --- Webcams (et scanners) ---
    for a in appareils:
        if a["classe"] not in ("Camera", "Image"):
            continue
        if a["id"].upper().startswith(("ROOT\\", "SWD\\")):
            continue
        nom = a["nom"] or "Caméra"
        if a["classe"] == "Camera" or contient(nom, ("cam", "caméra")):
            fonction = "Webcam (caméra)"
        else:
            fonction = "Scanner ou appareil photo"
        elements.append(nouvel_element(
            "camera:" + a["id"], avec_fabricant(nom, a["id"]), fonction,
            "camera", [a["id"]], a["code"] != DESACTIVE,
        ))

    # --- Micros et sorties du son ---
    for a in appareils:
        if a["classe"] != "AudioEndpoint":
            continue
        micro = "{0.0.1." in a["id"]
        trouve = re.match(r"\s*(.*?)\s*\((.*)\)\s*$", a["nom"] or "")
        if trouve:
            genre, nom = trouve.group(1), trouve.group(2)
        else:
            genre, nom = "", a["nom"] or ("Micro" if micro else "Son")
        if micro:
            fonction = "Micro"
            if genre and not contient(genre, ("micro",)):
                fonction += f" ({genre})"
            categorie = "micro"
        else:
            fonction = f"Sortie du son ({genre})" if genre else "Sortie du son"
            categorie = "son"
        elements.append(nouvel_element(
            "son:" + a["id"], nom, fonction, categorie, [a["id"]],
            a["code"] != DESACTIVE,
        ))

    # --- Bluetooth (la puce radio de l'ordinateur) ---
    for a in appareils:
        if a["classe"] == "Bluetooth" and a["id"].upper().startswith(("USB\\", "PCI\\")):
            elements.append(nouvel_element(
                "bluetooth:" + a["id"], a["nom"] or "Bluetooth",
                "Bluetooth de l'ordinateur", "bluetooth", [a["id"]],
                a["code"] != DESACTIVE, sensible=True,
            ))

    # --- Wi-Fi ---
    for w in en_liste(d.get("wifi")):
        appareil = par_id.get(w["id"].upper())
        if not appareil:
            continue
        elements.append(nouvel_element(
            "wifi:" + w["id"], w["nom"] or "Carte Wi-Fi",
            "Wi-Fi (internet sans fil)", "wifi", [appareil["id"]],
            appareil["code"] != DESACTIVE, sensible=True,
        ))

    # --- Disques externes et clés USB ---
    infos = {x["id"].upper(): x for x in en_liste(d.get("disques"))}
    memoire = lire_memoire()
    for a in appareils:
        if a["classe"] != "DiskDrive":
            continue
        identifiant = a["id"].upper()
        externe = (identifiant.startswith("USBSTOR\\")
                   or a["parent"].upper().startswith("USB\\"))
        if not externe:
            continue
        info = infos.get(identifiant)
        cle = "disque:" + a["id"]
        if info and info.get("exclu"):
            continue  # disque de Windows ou de PC Fit : jamais montré
        if not info and cle not in memoire:
            continue  # éteint par quelqu'un d'autre : on ne sait pas ce que c'est
        if info:
            nom = a["nom"] or info["modele"]
            for fin in (" USB Device", " Périphérique USB", " SCSI Disk Device"):
                nom = nom.replace(fin, "")
            nom = avec_fabricant(nom.strip(), a["parent"], a["id"])
            if info.get("taille"):
                nom += f" – {info['taille'] / 1e9:.0f} Go"
            cle_usb = "removable" in info.get("media", "").lower()
            fonction = "Clé USB" if cle_usb else "Disque dur externe"
        else:
            nom, fonction = memoire[cle]["nom"], memoire[cle]["fonction"]
        elements.append(nouvel_element(
            cle, nom, fonction, "disque", [a["id"]], a["code"] != DESACTIVE,
            confirmation=(
                "Avant d'éteindre ce disque, fermez les fichiers et les "
                "dossiers ouverts dessus.\n\nL'éteindre maintenant ?"
            ),
        ))

    # --- Ce que PC Fit a éteint et que Windows ne décrit plus ---
    # (une souris éteinte « disparaît » : on la retrouve grâce à la mémoire)
    deja = {e["cle"] for e in elements}
    for cle, e in memoire.items():
        if cle in deja:
            continue
        noeuds = [par_id.get(n.upper()) for n in e.get("noeuds", [])]
        if not noeuds or not all(noeuds):
            continue  # débranché pour l'instant
        if all(n["code"] != DESACTIVE for n in noeuds):
            continue  # rallumé par quelqu'un d'autre
        copie = dict(e)
        copie["allume"] = False
        elements.append(copie)

    ordre = ["entree", "manette", "camera", "micro", "son", "bluetooth",
             "wifi", "disque"]
    elements.sort(key=lambda e: (ordre.index(e["categorie"]), e["nom"].lower()))
    for e in elements:
        e["internes"] = internes
    calculer_verrous(elements)
    return elements


def calculer_verrous(elements):
    # Met un cadenas sur ce qu'on ne doit pas éteindre :
    # la dernière souris, le dernier clavier, et le Bluetooth quand la seule
    # souris ou le seul clavier passent par lui.
    internes = elements[0].get("internes", {}) if elements else {}

    def compter(role, sans=None, sans_bluetooth=False):
        total = internes.get(role, 0)
        for e in elements:
            if e["categorie"] != "entree" or not e["allume"] or e is sans:
                continue
            if sans_bluetooth and e["bluetooth"]:
                continue
            if role in e["roles"]:
                total += 1
        return total

    textes = {
        "souris": (
            "C'est la seule souris qui marche sur cet ordinateur. Sans elle, "
            "vous ne pourriez plus la rallumer.\n\n"
            "Branchez une autre souris si vous voulez éteindre celle-ci."
        ),
        "clavier": (
            "C'est le seul clavier qui marche sur cet ordinateur. Sans lui, "
            "vous pourriez rester bloqué.\n\n"
            "Branchez un autre clavier si vous voulez éteindre celui-ci."
        ),
    }
    bluetooth_coupe = any(
        e["categorie"] == "bluetooth" and not e["allume"] for e in elements
    )
    for e in elements:
        e["verrou"] = None
        if not e["allume"]:
            continue
        if e["categorie"] == "entree":
            for role in e["roles"]:
                if compter(role, sans=e) == 0:
                    e["verrou"] = textes[role]
                    break
        elif e["categorie"] == "bluetooth" and not bluetooth_coupe:
            for role in ("souris", "clavier"):
                if compter(role) > 0 and compter(role, sans_bluetooth=True) == 0:
                    e["verrou"] = (
                        f"Votre {role} passe par le Bluetooth. En l'éteignant, "
                        "vous ne pourriez plus rien rallumer.\n\n"
                        f"Branchez un{'e' if role == 'souris' else ''} {role} "
                        "avec un fil si vous voulez éteindre le Bluetooth."
                    )
                    break


# ---------- Allumer et éteindre ----------

def basculer(element, allumer):
    # Allume (allumer=True) ou éteint un périphérique.
    # Renvoie (réussi, message à montrer si ça n'a pas marché).
    ids = ", ".join(guillemets(n) for n in element["noeuds"])
    commande = "Enable-PnpDevice" if allumer else "Disable-PnpDevice"
    script = f"""
$ids = @({ids})
$erreurs = @()
foreach ($i in $ids) {{
    try {{ {commande} -InstanceId $i -Confirm:$false -ErrorAction Stop }}
    catch {{ $erreurs += "$($_.Exception.Message)" }}
}}
Start-Sleep -Milliseconds 500
$etats = @(foreach ($i in $ids) {{
    $d = Get-PnpDevice -InstanceId $i -ErrorAction SilentlyContinue
    if ($d) {{ [int]$d.ConfigManagerErrorCode }} else {{ -1 }}
}})
@{{ erreurs = $erreurs; etats = $etats }} | ConvertTo-Json -Compress
"""
    try:
        d = powershell(script)
    except Exception as erreur:
        return False, f"PowerShell n'a pas répondu ({erreur})."
    etats = [int(x) for x in en_liste(d.get("etats"))]
    erreurs = [x for x in en_liste(d.get("erreurs")) if x]

    if allumer:
        reussi = bool(etats) and all(x not in (DESACTIVE, -1) for x in etats)
    else:
        reussi = bool(etats) and all(x == DESACTIVE for x in etats)

    memoire = lire_memoire()
    if reussi and not allumer:
        a_garder = {k: v for k, v in element.items() if k != "internes"}
        a_garder["allume"] = False
        memoire[element["cle"]] = a_garder
    elif reussi:
        memoire.pop(element["cle"], None)
    ecrire_memoire(memoire)

    if reussi:
        return True, ""
    if any(x in REDEMARRAGE for x in etats):
        return False, ("Windows terminera ce changement au prochain "
                       "redémarrage de l'ordinateur.")
    if element["categorie"] == "disque" and not allumer:
        return False, ("Le disque est sans doute encore utilisé. Fermez ce qui "
                       "est ouvert dessus (fichiers, dossiers, logiciels), "
                       "puis réessayez.")
    detail = erreurs[0] if erreurs else "aucune explication donnée"
    return False, f"Windows a refusé ce changement.\n\nDétail : {detail}"


# ---------- Confidentialité (réglages officiels de Windows) ----------

CU = winreg.HKEY_CURRENT_USER
LM = winreg.HKEY_LOCAL_MACHINE
SUPPRIMER = None  # « off » : on enlève la valeur, Windows reprend son réglage

CDM = r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"
AVANCE = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"


def windows_11():
    return sys.getwindowsversion().build >= 22000


def options_confidentialite():
    # Chaque option : clé, nom, ce qu'elle fait, réglages, besoin d'une
    # nouvelle session pour être visible.
    # Un réglage = (racine, chemin, valeur, si on, si off).
    # « on » (vert) veut toujours dire : protégé / coupé.
    w11 = windows_11()
    options = [
        {
            "cle": "pub", "nom": "Identifiant publicitaire",
            "fonction": "Les applis ne vous suivent plus pour la pub",
            "session": False,
            "reglages": [
                (CU, r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo",
                 "Enabled", 0, 1),
            ],
        },
        {
            "cle": "experiences", "nom": "Expériences personnalisées",
            "fonction": "Pas de conseils ni de pubs selon votre usage",
            "session": False,
            "reglages": [
                (CU, r"Software\Microsoft\Windows\CurrentVersion\Privacy",
                 "TailoredExperiencesWithDiagnosticDataEnabled", 0, 1),
            ],
        },
        {
            "cle": "diagnostic", "nom": "Données de diagnostic",
            "fonction": "Envoyer seulement le minimum obligatoire",
            "session": True,
            "reglages": [
                (LM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\DataCollection",
                 "AllowTelemetry", 1, 3),
                (CU, r"Software\Microsoft\Input\TIPC", "Enabled", 0, 1),
            ],
        },
        {
            "cle": "historique", "nom": "Historique d'activité",
            "fonction": "Windows ne note plus ce que vous ouvrez",
            "session": True,
            "reglages": [
                (LM, r"SOFTWARE\Policies\Microsoft\Windows\System",
                 "PublishUserActivities", 0, SUPPRIMER),
                (LM, r"SOFTWARE\Policies\Microsoft\Windows\System",
                 "UploadUserActivities", 0, SUPPRIMER),
            ],
        },
        {
            "cle": "widgets", "nom": "Widgets (actualités, météo)",
            "fonction": "Retirés de la barre des tâches",
            "session": True,
            "reglages": [
                (LM, r"SOFTWARE\Policies\Microsoft\Dsh",
                 "AllowNewsAndInterests", 0, SUPPRIMER)
                if w11 else
                (LM, r"SOFTWARE\Policies\Microsoft\Windows\Windows Feeds",
                 "EnableFeeds", 0, SUPPRIMER),
            ],
        },
        {
            "cle": "demarrer", "nom": "Pubs du menu Démarrer",
            "fonction": "Plus de suggestions ni d'applis installées toutes seules",
            "session": True,
            "reglages": [
                (CU, CDM, "SystemPaneSuggestionsEnabled", 0, 1),
                (CU, CDM, "SubscribedContent-338388Enabled", 0, 1),
                (CU, CDM, "SubscribedContent-338389Enabled", 0, 1),
                (CU, CDM, "SubscribedContent-338393Enabled", 0, 1),
                (CU, CDM, "SubscribedContent-353694Enabled", 0, 1),
                (CU, CDM, "SubscribedContent-353696Enabled", 0, 1),
                (CU, CDM, "SilentInstalledAppsEnabled", 0, 1),
            ] + ([
                (CU, AVANCE, "Start_IrisRecommendations", 0, 1),
            ] if w11 else []),
        },
        {
            "cle": "verrouillage", "nom": "Pubs de l'écran de verrouillage",
            "fonction": "Plus d'astuces ni de « le saviez-vous »",
            "session": True,
            "reglages": [
                (CU, CDM, "RotatingLockScreenOverlayEnabled", 0, 1),
                (CU, CDM, "SubscribedContent-338387Enabled", 0, 1),
            ],
        },
        {
            "cle": "bing", "nom": "Bing dans la recherche",
            "fonction": "La recherche du menu Démarrer reste sur le PC",
            "session": True,
            "reglages": [
                (CU, r"Software\Policies\Microsoft\Windows\Explorer",
                 "DisableSearchBoxSuggestions", 1, SUPPRIMER),
                (CU, r"Software\Microsoft\Windows\CurrentVersion\Search",
                 "BingSearchEnabled", 0, 1),
            ],
        },
        {
            "cle": "notifications", "nom": "Notifications",
            "fonction": "Couper les petites fenêtres en bas de l'écran",
            "session": True,
            "reglages": [
                (CU, r"Software\Microsoft\Windows\CurrentVersion\PushNotifications",
                 "ToastEnabled", 0, 1),
            ],
        },
    ]
    for option in options:
        option["actif"] = option_active(option)
    return options


def lire_valeur(racine, chemin, nom):
    try:
        with winreg.OpenKey(racine, chemin, 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as cle:
            return winreg.QueryValueEx(cle, nom)[0]
    except OSError:
        return None


def ecrire_valeur(racine, chemin, nom, valeur):
    if valeur is SUPPRIMER:
        try:
            with winreg.OpenKey(racine, chemin, 0,
                                winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as cle:
                winreg.DeleteValue(cle, nom)
        except FileNotFoundError:
            pass  # déjà absente
        return
    with winreg.CreateKeyEx(racine, chemin, 0,
                            winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as cle:
        winreg.SetValueEx(cle, nom, 0, winreg.REG_DWORD, int(valeur))


def option_active(option):
    return all(
        lire_valeur(racine, chemin, nom) == si_on
        for racine, chemin, nom, si_on, _ in option["reglages"]
    )


def regler_option(option, activer):
    # Active (protège) ou désactive une option. Renvoie (réussi, message).
    try:
        for racine, chemin, nom, si_on, si_off in option["reglages"]:
            ecrire_valeur(racine, chemin, nom, si_on if activer else si_off)
    except OSError as erreur:
        return False, f"Windows a refusé ce changement.\n\nDétail : {erreur}"
    option["actif"] = option_active(option)
    return True, ""


# =====================================================================
# L'écran « Périphériques et confidentialité »
# =====================================================================

class EcranSwitching:
    # Tout l'écran. self.app est la fenêtre de PC Fit : on y trouve
    # la zone d'affichage, la barre et le bouton Retour.

    def __init__(self, app):
        self.app = app

    LARGEUR_SWITCHING = 1000

    def ecran_switching(self):
        if self.app.occupe:
            return
        self.app.en_arriere_plan(
            "Recherche de vos périphériques...", True, "switching",
            self.lire_switching,
            preparer=lambda: outils.message(self.app.zone,
                "PC Fit regarde ce qui est branché sur votre ordinateur..."
            ),
            a_la_fin=self.afficher_switching,
        )

    def lire_switching(self):
        # Travail en arrière-plan : renvoie (périphériques, erreur).
        # Si Windows ne répond pas, on affiche quand même la confidentialité.
        try:
            return lire_peripheriques(), None
        except Exception as erreur:
            outils.ecrire_rapport("Erreur", f"Switching : {erreur}\n")
            return [], erreur

    def afficher_switching(self, resultat):
        self.app.arreter()
        self.peripheriques, erreur = resultat
        self.options = options_confidentialite()
        self.interrupteurs = {}
        self.app.vider_zone()
        self.app.etat.config(text="Prêt")

        haut = tk.Frame(self.app.zone, bg=FOND)
        haut.pack(fill="x")
        tk.Button(
            haut, text="← Retour", font=("Segoe UI", 11),
            command=self.app.afficher_menu,
        ).pack(side="left", padx=15)
        tk.Label(
            haut, text="Faites défiler vers le bas pour la confidentialité ↓",
            font=("Segoe UI", 10, "italic"), fg=GRIS, bg=FOND,
        ).pack(side="right", padx=30)

        interieur = self.defilement_centre()

        # --- Encadré 1 : les périphériques ---
        boite = self.encadre(interieur, "Mes périphériques")
        entete = tk.Frame(boite, bg=FOND)
        entete.pack(fill="x", padx=15, pady=(0, 8))
        tk.Label(
            entete, text="Vert : allumé.  Rouge : éteint.  Un clic pour changer.",
            font=("Segoe UI", 10), fg=GRIS, bg=FOND,
        ).pack(side="left")
        tk.Button(
            entete, text="Tout réactiver", font=("Segoe UI", 10, "bold"),
            command=self.tout_reactiver,
        ).pack(side="right")

        lignes = tk.Frame(boite, bg=FOND)
        lignes.pack(fill="x", padx=15)
        if erreur:
            texte = "Windows n'a pas donné la liste de vos périphériques."
        elif not self.peripheriques:
            texte = "Aucun périphérique à allumer ou éteindre n'a été trouvé."
        else:
            texte = None
        if texte:
            tk.Label(lignes, text=texte, font=("Segoe UI", 11),
                     fg=TEXTE, bg=FOND).pack(anchor="w", pady=10)
        for numero, element in enumerate(self.peripheriques):
            self.ligne_switching(
                lignes, numero, element["nom"], element["fonction"],
                ("periph", element["cle"]),
            )
        tk.Label(
            boite,
            text="Par sécurité, PC Fit ne montre jamais le disque de Windows, "
                 "la carte graphique, les ports USB, ni la souris et le clavier "
                 "intégrés d'un ordinateur portable.\nUn périphérique éteint "
                 "reste éteint après un redémarrage, jusqu'à ce que vous le "
                 "rallumiez.",
            font=("Segoe UI", 9, "italic"), fg=GRIS, bg=FOND,
            justify="left", wraplength=self.LARGEUR_SWITCHING - 40,
        ).pack(anchor="w", padx=15, pady=(10, 12))

        # --- Encadré 2 : la confidentialité ---
        boite = self.encadre(interieur, "Ma confidentialité")
        tk.Label(
            boite,
            text="Vert : protégé, c'est coupé.  Rouge : réglage de Windows "
                 "d'origine.",
            font=("Segoe UI", 10), fg=GRIS, bg=FOND,
        ).pack(anchor="w", padx=15, pady=(0, 8))
        lignes = tk.Frame(boite, bg=FOND)
        lignes.pack(fill="x", padx=15)
        for numero, option in enumerate(self.options):
            self.ligne_switching(
                lignes, numero, option["nom"], option["fonction"],
                ("option", option["cle"]),
            )
        self.note_session = tk.Label(
            boite, text="", font=("Segoe UI", 10, "bold"), fg=JAUNE, bg=FOND,
        )
        self.note_session.pack(anchor="w", padx=15, pady=(8, 0))
        tk.Label(
            boite,
            text="Ces réglages coupent ce que Windows et Microsoft utilisent "
                 "pour la publicité et le suivi. Ce que font les navigateurs, "
                 "les sites, les jeux ou Steam de leur côté ne dépend pas de "
                 "Windows : PC Fit ne peut pas le bloquer. Internet et les mises "
                 "à jour de Windows ne sont jamais touchés.",
            font=("Segoe UI", 9, "italic"), fg=GRIS, bg=FOND,
            justify="left", wraplength=self.LARGEUR_SWITCHING - 40,
        ).pack(anchor="w", padx=15, pady=(6, 12))

        self.dessiner_interrupteurs()

    def defilement_centre(self):
        # Zone qui défile à la molette, avec le contenu centré
        cadre = tk.Frame(self.app.zone, bg=FOND)
        cadre.pack(fill="both", expand=True, pady=(8, 0))
        toile = tk.Canvas(cadre, bg=FOND, highlightthickness=0)
        defilement = ttk.Scrollbar(cadre, command=toile.yview)
        interieur = tk.Frame(toile, bg=FOND)
        interieur.bind(
            "<Configure>",
            lambda e: toile.configure(scrollregion=toile.bbox("all")),
        )
        fenetre = toile.create_window((0, 0), window=interieur, anchor="nw")
        # Le cadre intérieur prend toute la largeur : les encadrés sont centrés
        toile.bind("<Configure>",
                   lambda e: toile.itemconfigure(fenetre, width=e.width))
        toile.configure(yscrollcommand=defilement.set)
        defilement.pack(side="right", fill="y")
        toile.pack(side="left", fill="both", expand=True)

        def molette(evenement):
            if toile.winfo_exists():
                toile.yview_scroll(int(-evenement.delta / 120), "units")

        self.app.fenetre.bind_all("<MouseWheel>", molette)
        return interieur

    def encadre(self, parent, titre):
        boite = tk.Frame(
            parent, bg=FOND, highlightbackground=CASE, highlightthickness=2,
            width=self.LARGEUR_SWITCHING,
        )
        boite.pack(pady=(4, 18), padx=20)
        tk.Label(
            boite, text=titre, font=("Segoe UI", 14, "bold"), fg=VERT, bg=FOND,
        ).pack(anchor="w", padx=15, pady=(10, 4))
        # Une ligne invisible de la bonne largeur, pour fixer la taille
        tk.Frame(boite, bg=FOND, width=self.LARGEUR_SWITCHING,
                 height=1).pack()
        return boite

    def ligne_switching(self, parent, numero, nom, fonction, cle):
        # Une ligne : nom à gauche, fonction au milieu, interrupteur à droite
        fond = CASE if numero % 2 == 0 else FOND
        ligne = tk.Frame(parent, bg=fond)
        ligne.pack(fill="x")
        tk.Label(
            ligne, text=nom, font=("Segoe UI", 11, "bold"), fg=TEXTE, bg=fond,
            width=40, anchor="w",
        ).pack(side="left", padx=(10, 0), pady=5)
        tk.Label(
            ligne, text=fonction, font=("Segoe UI", 10), fg=TEXTE, bg=fond,
            width=44, anchor="w",
        ).pack(side="left", pady=5)
        toile = tk.Canvas(
            ligne, width=170, height=30, bg=fond, highlightthickness=0,
            cursor="hand2",
        )
        toile.pack(side="right", padx=10, pady=3)
        toile.bind("<Button-1>", lambda e: self.clic_interrupteur(cle))
        self.interrupteurs[cle] = {"toile": toile, "fond": fond, "attente": False}

    def etat_interrupteur(self, cle):
        # Renvoie (allumé ?, cadenas : texte ou None)
        genre, identifiant = cle
        if genre == "periph":
            element = self.element_switching(identifiant)
            return element["allume"], element["verrou"]
        option = self.option_switching(identifiant)
        return option["actif"], None

    def element_switching(self, identifiant):
        return next(e for e in self.peripheriques if e["cle"] == identifiant)

    def option_switching(self, identifiant):
        return next(o for o in self.options if o["cle"] == identifiant)

    def dessiner_interrupteurs(self):
        for cle in self.interrupteurs:
            self.dessiner_interrupteur(cle)

    def dessiner_interrupteur(self, cle):
        # Dessine : « on »  [ glissière ]  « off »  (voyant)  (cadenas)
        infos = self.interrupteurs.get(cle)
        if not infos or not infos["toile"].winfo_exists():
            return
        toile, fond = infos["toile"], infos["fond"]
        allume, verrou = self.etat_interrupteur(cle)
        toile.delete("all")

        if infos["attente"]:
            couleur, voyant = GRIS, JAUNE
        elif verrou:
            couleur, voyant = GRIS, VERT
        else:
            couleur = VERT if allume else ROUGE
            voyant = couleur

        toile.create_text(
            16, 15, text="on", font=("Segoe UI", 10, "bold"),
            fill=VERT if allume and not infos["attente"] else GRIS,
        )
        # La glissière : un rectangle aux bouts arrondis
        x1, x2, y1, y2 = 32, 82, 5, 25
        toile.create_oval(x1, y1, x1 + 20, y2, fill=couleur, outline=couleur)
        toile.create_oval(x2 - 20, y1, x2, y2, fill=couleur, outline=couleur)
        toile.create_rectangle(x1 + 10, y1, x2 - 10, y2, fill=couleur,
                               outline=couleur)
        # Le bouton rond : à gauche si allumé, à droite si éteint
        x = x1 + 3 if allume else x2 - 17
        toile.create_oval(x, y1 + 3, x + 14, y2 - 3, fill=TEXTE, outline=TEXTE)
        toile.create_text(
            100, 15, text="off", font=("Segoe UI", 10, "bold"),
            fill=ROUGE if not allume and not infos["attente"] else GRIS,
        )
        # Le voyant, avec un petit halo
        toile.create_oval(122, 6, 140, 24, fill=fond, outline=voyant, width=1)
        toile.create_oval(126, 10, 136, 20, fill=voyant, outline=voyant)
        if verrou:
            toile.create_image(158, 15, image=outils.image_cadenas())

    def clic_interrupteur(self, cle):
        if self.app.occupe or self.interrupteurs[cle]["attente"]:
            return
        genre, identifiant = cle
        if genre == "option":
            nom = self.option_switching(identifiant)["nom"]
        else:
            nom = self.element_switching(identifiant)["nom"]
        outils.noter_action(f"Interrupteur « {nom} »")
        if genre == "option":
            self.basculer_option(identifiant)
            return
        element = self.element_switching(identifiant)
        if element["verrou"]:
            outils.fenetre_message(self.app.fenetre, "Impossible de l'éteindre", ORANGE,
                                 element["verrou"])
            return
        allumer = not element["allume"]
        if not allumer and element["confirmation"]:
            if not messagebox.askyesno("PC Fit", element["confirmation"]):
                return
        self.basculer_peripherique(element, allumer, demander=True)

    def basculer_peripherique(self, element, allumer, demander=False):
        # Allume ou éteint, à part, pour que la fenêtre ne se fige pas.
        # demander=True : pour une souris, un clavier, le Wi-Fi ou le
        # Bluetooth, on demande ensuite « Garder ce changement ? ».
        cle = ("periph", element["cle"])
        self.interrupteurs[cle]["attente"] = True
        self.dessiner_interrupteur(cle)
        verbe = "Allumage" if allumer else "Extinction"
        self.app.demarrer(f"{verbe} : {element['nom']}...", True, "switching")

        def tache():
            reussi, message = basculer(element, allumer)
            self.app.fenetre.after(
                0, lambda: self.fin_bascule(element, allumer, reussi, message,
                                            demander)
            )

        threading.Thread(target=tache, daemon=True).start()

    def fin_bascule(self, element, allumer, reussi, message, demander):
        self.app.arreter()
        cle = ("periph", element["cle"])
        if cle in self.interrupteurs:
            self.interrupteurs[cle]["attente"] = False
        if reussi:
            element["allume"] = allumer
            self.app.etat.config(
                text=f"{element['nom']} : {'allumé' if allumer else 'éteint'}"
            )
        else:
            self.app.etat.config(text="Prêt")
        calculer_verrous(self.peripheriques)
        self.dessiner_interrupteurs()
        if not reussi:
            outils.fenetre_message(self.app.fenetre, "Ça n'a pas marché", ORANGE, message)
        elif not allumer and demander and element["sensible"]:
            self.garder_changement(element)

    def garder_changement(self, element):
        # Petite fenêtre « Garder ce changement ? ». Sans réponse au bout de
        # 15 secondes, on rallume tout seul (comme pour la résolution d'écran).
        boite = tk.Toplevel(self.app.fenetre)
        boite.title("PC Fit")
        boite.configure(bg=FOND)
        boite.transient(self.app.fenetre)
        boite.resizable(False, False)
        tk.Label(
            boite, text="Garder ce changement ?", font=("Segoe UI", 13, "bold"),
            fg=JAUNE, bg=FOND,
        ).pack(padx=25, pady=(20, 10), anchor="w")
        tk.Label(
            boite,
            text=f"« {element['nom']} » est éteint.\nTout le reste marche "
                 "encore comme vous voulez ?",
            font=("Segoe UI", 11), fg=TEXTE, bg=FOND, justify="left",
        ).pack(padx=25, anchor="w")
        compteur = tk.Label(boite, text="", font=("Segoe UI", 10, "italic"),
                            fg=GRIS, bg=FOND)
        compteur.pack(padx=25, pady=(10, 0), anchor="w")
        boutons = tk.Frame(boite, bg=FOND)
        boutons.pack(pady=20)
        etat = {"reste": DELAI_ANNULATION, "id": None}

        def fermer(rallumer):
            if etat["id"]:
                self.app.fenetre.after_cancel(etat["id"])
                etat["id"] = None
            if boite.winfo_exists():
                boite.destroy()
            if rallumer:
                self.basculer_peripherique(element, True)

        def tic():
            etat["id"] = None
            if not boite.winfo_exists():
                return
            if etat["reste"] <= 0:
                fermer(True)
                return
            compteur.config(
                text=f"Sans réponse, PC Fit le rallume dans {etat['reste']} s."
            )
            etat["reste"] -= 1
            etat["id"] = self.app.fenetre.after(1000, tic)

        tk.Button(
            boutons, text="Oui, garder éteint", font=("Segoe UI", 11, "bold"),
            width=16, command=lambda: fermer(False),
        ).pack(side="left", padx=8)
        tk.Button(
            boutons, text="Non, rallumer", font=("Segoe UI", 11), width=16,
            command=lambda: fermer(True),
        ).pack(side="left", padx=8)
        boite.bind("<Escape>", lambda e: fermer(True))
        boite.protocol("WM_DELETE_WINDOW", lambda: fermer(True))
        boite.grab_set()
        boite.focus_set()
        tic()

    def tout_reactiver(self):
        if self.app.occupe:
            return
        eteints = [e for e in self.peripheriques if not e["allume"]]
        if not eteints:
            outils.fenetre_message(self.app.fenetre, "Tout est déjà allumé", VERT,
                                 "Aucun périphérique n'est éteint.")
            return
        self.app.demarrer("Rallumage de vos périphériques...", True, "switching")

        def tache():
            rates = []
            for element in eteints:
                reussi, _ = basculer(element, True)
                if not reussi:
                    rates.append(element["nom"])
            self.app.fenetre.after(0, lambda: self.fin_tout_reactiver(rates))

        threading.Thread(target=tache, daemon=True).start()

    def fin_tout_reactiver(self, rates):
        self.app.arreter()
        if rates:
            outils.fenetre_message(self.app.fenetre,
                "Presque tout est rallumé", ORANGE,
                "Ceux-ci n'ont pas voulu se rallumer (un redémarrage de "
                "l'ordinateur règle souvent le problème) :\n\n• "
                + "\n• ".join(rates),
            )
        # On relit la liste : les souris et claviers rallumés réapparaissent
        self.ecran_switching()

    def basculer_option(self, identifiant):
        option = self.option_switching(identifiant)
        reussi, message = regler_option(option, not option["actif"])
        self.dessiner_interrupteur(("option", identifiant))
        if not reussi:
            outils.fenetre_message(self.app.fenetre, "Ça n'a pas marché", ORANGE, message)
            return
        etat = "protégé" if option["actif"] else "réglage de Windows d'origine"
        self.app.etat.config(text=f"{option['nom']} : {etat}")
        if option["session"]:
            self.note_session.config(
                text="Certains changements seront visibles à la prochaine "
                     "ouverture de session (ou après un redémarrage)."
            )
