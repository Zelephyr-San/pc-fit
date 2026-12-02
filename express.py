"""Maintenance rapide : toutes les fonctions d'entretien en un seul clic
(version 0.2).

Les tâches, dans l'ordre (toutes cochées au départ) :
    1. vider les caches              (cache.py, sans la corbeille)
    2. mettre à jour les logiciels   (maj.py, tout ce que winget propose)
    3. optimiser les disques         (disques.py, TRIM ou défragmentation)
    4. analyser le système           (noyau.py, SFC puis DISM)
    5. analyse antivirus complète    (Windows Defender, ici)
    6. programmer le test mémoire    (health.py, au prochain redémarrage)

Ce fichier ne recopie pas le travail des autres : il appelle les fonctions
de chaque fichier, l'une après l'autre.

Le résultat est gardé dans le dossier de PC Fit (maintenance_rapide.json). Au
prochain lancement de PC Fit, un rapport général s'ouvre dans une fenêtre
à part, avec le résultat du test de la mémoire lu dans le journal de
Windows (si l'ordinateur a redémarré entre-temps).

La première partie fait le travail. La seconde (« L'écran ») affiche
l'écran « Maintenance rapide » et la fenêtre du rapport.
"""

import ctypes
import json
import os
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

import cache
import disques
import health
import maj
import noyau
import outils
from outils import (
    CASE, FOND, GRIS, JAUNE, ORANGE, ROUGE, TEXTE, VERT, case, titre,
)

# Les tâches, dans l'ordre : (clé, nom affiché)
TACHES = [
    ("cache", "Vider les caches"),
    ("maj", "Mettre à jour les logiciels"),
    ("disques", "Optimiser les disques"),
    ("noyau", "Analyser et réparer le système (SFC puis DISM)"),
    ("defender", "Analyse antivirus complète (Windows Defender)"),
    ("ram", "Programmer le test de la mémoire (au prochain redémarrage)"),
]
NOMS = dict(TACHES)
# Dans le rapport, le test de la mémoire a déjà eu lieu : nom plus court
NOMS_RAPPORT = dict(NOMS, ram="Test de la mémoire (RAM)")

# Durée de chaque tâche, en minutes : (au moins, au plus).
# Les disques sont comptés à part, selon leur type (voir duree_estimee).
DUREES = {
    "cache": (1, 5),
    "maj": (5, 30),
    "noyau": (15, 40),
    "defender": (60, 180),
    "ram": (0, 1),
}

# Les logiciels que winget ne met pas à jour pendant la maintenance :
# Python fait tourner PC Fit, on ne le change pas pendant qu'il travaille.
NE_PAS_METTRE_A_JOUR = ("Python.",)

# Ce qu'on affiche pour chaque état d'une tâche : (symbole, couleur)
ETATS = {
    "ok": ("✔", VERT),
    "attention": ("⚠", ORANGE),
    "erreur": ("✖", ROUGE),
    "arretee": ("–", GRIS),
    "attente": ("○", JAUNE),
}

_arret = threading.Event()
_tache_en_cours = [None]


class ArretDemande(Exception):
    # Sert à sortir d'une tâche quand l'utilisateur a demandé l'arrêt
    pass


# =====================================================================
# Le travail
# =====================================================================

# ---------- Le fichier qui garde le résultat ----------

def fichier_etat():
    return outils.dossier_pc_fit() / "maintenance_rapide.json"


def lire_etat():
    try:
        etat = json.loads(fichier_etat().read_text(encoding="utf-8"))
        return etat if isinstance(etat, dict) else None
    except (OSError, ValueError):
        return None


def enregistrer_etat(etat):
    try:
        fichier = fichier_etat()
        fichier.parent.mkdir(parents=True, exist_ok=True)
        fichier.write_text(json.dumps(etat, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    except OSError:
        pass


def resultat(statut, detail):
    # statut : "ok", "attention", "erreur", "arretee" ou "attente"
    return {"statut": statut, "detail": detail}


# ---------- Ce que Windows sait de l'ordinateur ----------

class ETATMEMOIRE(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def memoire_go():
    # Quantité de mémoire (RAM) de l'ordinateur, en Go (0 si inconnue)
    etat = ETATMEMOIRE()
    etat.dwLength = ctypes.sizeof(ETATMEMOIRE)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(etat)):
        return etat.ullTotalPhys / 1024**3
    return 0


def heure_demarrage():
    # Heure (en secondes, comme time.time()) du dernier démarrage de Windows
    compteur = ctypes.windll.kernel32.GetTickCount64
    compteur.restype = ctypes.c_ulonglong
    return time.time() - compteur() / 1000


def disques_a_optimiser():
    # Les disques que la maintenance optimise : pas les clés USB, ni les
    # petits volumes masqués. Renvoie la liste (lettre, type).
    return [(lettre, genre)
            for lettre, total, libre, genre in disques.disques_detectes()
            if genre != "USB" and not disques.est_masque(total)]


def empecher_la_veille(oui):
    # Pendant la maintenance, l'ordinateur ne doit pas s'endormir (l'écran,
    # lui, peut s'éteindre). À appeler depuis le travail en arrière-plan.
    CONTINU, SYSTEME = 0x80000000, 0x00000001
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(
            CONTINU | SYSTEME if oui else CONTINU
        )
    except Exception:
        pass


def duree_estimee(choix, liste_disques, go, ssd):
    # Durée totale de la maintenance, en minutes : (au moins, au plus).
    # Renvoie aussi la durée du test de la mémoire (au redémarrage).
    minimum = maximum = 0
    for cle in choix:
        if cle == "disques":
            for _, genre in liste_disques:
                # Un SSD (TRIM) va très vite, un disque dur beaucoup moins
                petit, grand = (1, 2) if genre == "SSD" else (10, 60)
                minimum, maximum = minimum + petit, maximum + grand
        else:
            petit, grand = DUREES[cle]
            minimum, maximum = minimum + petit, maximum + grand
    test_memoire = health.estimation_test_memoire(go, ssd)
    return (max(minimum, 1), max(maximum, 2)), test_memoire


# ---------- Les tâches ----------

def faire_cache(progression):
    # Les caches cochés par défaut dans l'écran « Vider les caches » :
    # tout sauf la corbeille
    choix = [(cle, texte) for cle, texte, coche in cache.CATEGORIES_CACHE
             if coche]
    erreurs = []

    def apres(cle, texte, numero, detail):
        if detail is None:
            erreurs.append(texte)
        progression(numero / len(choix))

    message, _ = cache.nettoyer_selection(choix, apres=apres)
    if erreurs:
        return resultat("attention", f"{message} Pas pu nettoyer : "
                                     f"{', '.join(erreurs)}.")
    return resultat("ok", message)


def faire_maj(progression):
    liste, sortie = maj.chercher_mises_a_jour()
    choix = [(nom, ident) for nom, ident, _, _ in liste
             if not ident.startswith(NE_PAS_METTRE_A_JOUR)]
    ignores = [nom for nom, ident, _, _ in liste
               if ident.startswith(NE_PAS_METTRE_A_JOUR)]
    note = ""
    if ignores:
        note = (f" Pas mis à jour pendant la maintenance (PC Fit s'en sert) : "
                f"{', '.join(ignores)}.")
    if not choix:
        maj.ecrire_rapport_recherche(sortie)
        return resultat("ok", "Tout était déjà à jour." + note)

    def apres(numero, total):
        progression(numero / total)

    resume, _ = maj.installer_mises_a_jour(choix, apres=apres)
    # Le résumé finit par la liste des échecs, une ligne « - nom » chacun
    echecs = [l[2:] for l in resume.split("\n") if l.startswith("- ")]
    premiere = resume.split("\n")[0]
    if echecs:
        return resultat("attention", f"{premiere} À faire à la main : "
                                     f"{', '.join(echecs)}.{note}")
    return resultat("ok", premiere + note)


def faire_disques(progression):
    lettres = [lettre for lettre, _ in disques_a_optimiser()]
    if not lettres:
        return resultat("ok", "Aucun disque à optimiser.")
    faits, rates = [], []

    def avant(lettre, nom):
        # Arrêt demandé : on ne passe pas au disque suivant
        if _arret.is_set():
            raise ArretDemande

    def apres(lettre, nom, code, action):
        if code == 0:
            faits.append(f"{lettre}: {action}")
        else:
            rates.append(f"{lettre}:")
        progression((len(faits) + len(rates)) / len(lettres))

    try:
        disques.optimiser_disques(lettres, avant, apres)
    except ArretDemande:
        pass
    if _arret.is_set():
        return resultat("arretee", "Arrêtée en cours de route.")
    detail = "Fait : " + ", ".join(faits) + "." if faits else ""
    if rates:
        return resultat("attention", f"{detail} Pas pu optimiser : "
                                     f"{', '.join(rates)}.".strip())
    return resultat("ok", detail)


def faire_noyau(progression):
    reponse = noyau.analyser_systeme(lambda v: progression(v / 100))
    if reponse is None:
        return resultat("arretee", "Arrêtée en cours de route.")
    message, _ = reponse
    if "aucun problème" in message:
        return resultat("ok", "Aucun problème trouvé dans les fichiers de Windows.")
    return resultat("attention", "Terminée avec des avertissements : "
                                 "relancez « Analyser et réparer le système » "
                                 "dans quelques jours pour voir si ça persiste.")


def chemin_defender():
    # L'outil en ligne de commande de Windows Defender (MpCmdRun.exe).
    # La version la plus récente est dans ProgramData\...\Platform.
    plateforme = Path(os.environ.get("ProgramData", "C:\\ProgramData")) / \
        "Microsoft" / "Windows Defender" / "Platform"
    if plateforme.is_dir():
        versions = sorted(
            (d for d in plateforme.iterdir() if (d / "MpCmdRun.exe").is_file()),
            key=lambda d: d.stat().st_mtime,
        )
        if versions:
            return versions[-1] / "MpCmdRun.exe"
    return Path(os.environ.get("ProgramFiles", "C:\\Program Files")) / \
        "Windows Defender" / "MpCmdRun.exe"


def faire_defender(progression):
    outil = chemin_defender()
    if not outil.is_file():
        return resultat("erreur", "Windows Defender est introuvable sur ce PC.")
    # D'abord les dernières définitions de virus (si Internet est là),
    # puis l'analyse complète de tout l'ordinateur (-ScanType 2)
    outils.lancer_commande([str(outil), "-SignatureUpdate"])
    progression(0.05)
    if _arret.is_set():
        return resultat("arretee", "Arrêtée avant le début de l'analyse.")
    debut = datetime.now()
    code, sortie = outils.lancer_commande(
        [str(outil), "-Scan", "-ScanType", "2"]
    )
    outils.ecrire_rapport(
        "Defender",
        f"Analyse antivirus complète - {debut:%d/%m/%Y %H:%M}\n"
        f"Code : {code}\n\n{sortie}\n",
    )
    if _arret.is_set():
        return resultat("arretee", "Arrêtée en cours de route.")
    duree = round((datetime.now() - debut).total_seconds() / 60)
    if code == 0:
        return resultat("ok", f"Aucune menace trouvée (analyse de "
                              f"{health.en_heures(max(duree, 1))}).")
    if code == 2:
        return resultat(
            "attention",
            "Des menaces ont été trouvées. Ouvrez « Sécurité Windows », "
            "puis « Protection contre les virus et menaces » et "
            "« Historique de protection » pour voir ce qui a été fait.",
        )
    return resultat(
        "erreur",
        f"Windows Defender n'a pas pu faire l'analyse (code {code}). Si un "
        "autre antivirus est installé, c'est normal : c'est lui qui protège "
        "l'ordinateur.",
    )


def faire_ram(progression):
    reussi, message = health.programmer_test_memoire()
    if reussi:
        return resultat("attente", "Programmé : le test aura lieu au prochain "
                                   "redémarrage.")
    return resultat("erreur", message.replace("\n", " "))


FAIRE = {
    "cache": faire_cache,
    "maj": faire_maj,
    "disques": faire_disques,
    "noyau": faire_noyau,
    "defender": faire_defender,
    "ram": faire_ram,
}


def faire_maintenance(choix, avant=None, apres=None, au_pourcentage=None):
    # Fait les tâches choisies, l'une après l'autre.
    # avant(clé) est appelé avant chaque tâche, apres(clé, résultat) juste
    # après. au_pourcentage(valeur) : la barre, de 0 à 100 pour le tout.
    # Renvoie l'état complet, aussi enregistré dans maintenance_rapide.json.
    _arret.clear()
    empecher_la_veille(True)
    etat = {
        "debut": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "taches": {},
        "ordre": choix,
        "rapport": "a_montrer",
    }
    try:
        for numero, cle in enumerate(choix):
            if _arret.is_set():
                etat["taches"][cle] = resultat(
                    "arretee", "Pas faite : la maintenance a été arrêtée."
                )
                if apres:
                    apres(cle, etat["taches"][cle])
                continue
            _tache_en_cours[0] = cle
            if avant:
                avant(cle)

            def progression(fraction, numero=numero):
                # Chaque tâche remplit sa part de la barre
                if au_pourcentage:
                    au_pourcentage((numero + min(fraction, 1)) * 100 / len(choix))

            try:
                etat["taches"][cle] = FAIRE[cle](progression)
            except Exception as erreur:
                etat["taches"][cle] = resultat("erreur", f"Erreur : {erreur}")
            if apres:
                apres(cle, etat["taches"][cle])
            progression(1)
    finally:
        _tache_en_cours[0] = None
        empecher_la_veille(False)

    etat["fin"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    etat["fin_secondes"] = time.time()
    if choix and choix[-1] == "ram" and etat["taches"]["ram"]["statut"] == "attente":
        etat["ram_programme_le"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    enregistrer_etat(etat)
    outils.ecrire_rapport("Maintenance_rapide", texte_rapport(etat))
    return etat


def arreter():
    # Arrête la maintenance. La tâche en cours est interrompue, sauf les
    # mises à jour et les caches : on les laisse finir proprement (couper
    # une installation au milieu peut abîmer un logiciel).
    _arret.set()
    en_cours = _tache_en_cours[0]
    if en_cours == "noyau":
        noyau.annuler()
    elif en_cours in ("disques", "defender"):
        outils.arreter_commandes()


# ---------- Au lancement suivant : le résultat du test de la mémoire ----------

SCRIPT_TEST_MEMOIRE = r"""
$depuis = [datetime]::ParseExact('{depuis}', 'yyyy-MM-dd HH:mm:ss', $null)
$e = Get-WinEvent -FilterHashtable @{{ LogName = 'System';
     ProviderName = 'Microsoft-Windows-MemoryDiagnostics-Results';
     StartTime = $depuis }} -MaxEvents 1 -ErrorAction SilentlyContinue
$t = $null
if ($e) {{ $t = @{{ Id = $e.Id; Date = $e.TimeCreated.ToString('dd/MM/yyyy HH:mm') }} }}
@{{ Test = $t }} | ConvertTo-Json
"""


def lire_test_memoire(depuis):
    # Cherche dans le journal de Windows le résultat d'un test de la mémoire
    # fait après « depuis » (texte « AAAA-MM-JJ HH:MM:SS »).
    # Renvoie (erreurs trouvées ?, date), ou None si pas de résultat.
    try:
        donnees = health.powershell(SCRIPT_TEST_MEMOIRE.format(depuis=depuis))
    except Exception:
        return None
    test = donnees.get("Test")
    if not test:
        return None
    erreurs = health.nombre(test.get("Id")) in health.TEST_MEMOIRE_ERREURS
    return erreurs, test.get("Date")


def mettre_a_jour_test_memoire(etat):
    # Regarde où en est le test de la mémoire et décide s'il faut montrer
    # le rapport. Renvoie True s'il faut l'ouvrir maintenant.
    # « rapport » vaut :
    #   a_montrer            maintenance finie, rapport jamais vu
    #   vu_avant_redemarrage déjà montré une fois, test mémoire pas encore fait
    #   attente_resultat     redémarré, mais Windows n'avait pas encore écrit
    #                        le résultat du test
    #   vu                   rapport complet montré : on ne le remontre plus
    if etat.get("rapport", "vu") == "vu":
        return False
    ram = etat.get("taches", {}).get("ram")
    if not ram or ram.get("statut") != "attente" or not etat.get("ram_programme_le"):
        etat["rapport"] = "vu"  # pas de test mémoire à attendre
        return True

    redemarre = heure_demarrage() > etat.get("fin_secondes", 0)
    if not redemarre:
        if etat["rapport"] == "vu_avant_redemarrage":
            return False  # déjà montré une fois : on attend le redémarrage
        ram["detail"] = ("Pas encore fait : l'ordinateur n'a pas redémarré "
                         "depuis la maintenance. Redémarrez quand vous voulez, "
                         "avec « Redémarrer » (pas « Arrêter »).")
        etat["rapport"] = "vu_avant_redemarrage"
        return True

    test = lire_test_memoire(etat["ram_programme_le"])
    if test is None:
        if etat["rapport"] == "attente_resultat":
            # Deuxième essai sans résultat : le test n'a sans doute pas eu lieu
            etat["taches"]["ram"] = resultat(
                "attention",
                "Aucun résultat trouvé : le test n'a sans doute pas eu lieu "
                "(par exemple si l'ordinateur a été éteint au lieu d'être "
                "redémarré). Vous pouvez le relancer depuis « Santé du PC ».",
            )
            etat["rapport"] = "vu"
            return True
        ram["detail"] = ("Windows n'a pas encore écrit le résultat (il le "
                         "fait quelques minutes après le démarrage). PC Fit "
                         "le cherchera au prochain lancement.")
        etat["rapport"] = "attente_resultat"
        return True

    erreurs, date = test
    if erreurs:
        etat["taches"]["ram"] = resultat(
            "erreur",
            f"Le test du {date} a trouvé des erreurs : une barrette de "
            "mémoire est peut-être abîmée. Faites vérifier l'ordinateur.",
        )
    else:
        etat["taches"]["ram"] = resultat(
            "ok", f"Aucune erreur trouvée (test du {date})."
        )
    etat["rapport"] = "vu"
    return True


def texte_rapport(etat):
    # Le rapport général, en texte (pour le dossier Rapports)
    lignes = [f"Maintenance rapide du {etat.get('debut', '?')} "
              f"(fin : {etat.get('fin', '?')})", ""]
    for cle in etat.get("ordre", []):
        tache = etat["taches"].get(cle)
        if tache:
            symbole = ETATS.get(tache["statut"], ("?", ""))[0]
            lignes.append(f"{symbole}  {NOMS_RAPPORT.get(cle, cle)} : "
                          f"{tache['detail']}")
    return "\n".join(lignes) + "\n"


# =====================================================================
# L'écran « Maintenance rapide »
# =====================================================================

def ecran(app):
    app.vider_zone()
    app.bouton_retour()
    titre(app.zone, "Maintenance rapide : tout l'entretien en un clic")

    cases = {}
    for cle, nom in TACHES:
        cases[cle] = tk.BooleanVar(value=True)
        case(app.zone, nom, cases[cle], police=("Segoe UI", 12)).pack(
            anchor="w", padx=80, pady=3
        )

    tk.Label(
        app.zone,
        text=(
            "Les tâches se font l'une après l'autre. Comptez plusieurs heures : "
            "l'analyse antivirus complète est la plus longue. La corbeille "
            "n'est pas vidée, et vos documents ne sont jamais touchés.\n"
            "À la fin, redémarrez quand vous voulez : le rapport complet "
            "s'ouvrira au prochain lancement de PC Fit."
        ),
        font=("Segoe UI", 10), fg=ORANGE, bg=FOND,
        wraplength=700, justify="left",
    ).pack(anchor="w", padx=80, pady=12)
    tk.Button(
        app.zone, text="Lancer la maintenance",
        font=("Segoe UI", 12, "bold"),
        command=lambda: confirmer(
            app, [cle for cle, _ in TACHES if cases[cle].get()]
        ),
    ).pack(pady=6)


def confirmer(app, choix):
    if not choix:
        messagebox.showwarning("PC Fit", "Cochez au moins une tâche.")
        return
    # Regarder les disques prend une ou deux secondes
    app.etat.config(text="Calcul de la durée...")
    app.fenetre.config(cursor="watch")
    app.fenetre.update_idletasks()
    try:
        liste_disques = disques_a_optimiser()
        windows = dict(liste_disques).get(disques.disque_windows())
        ssd = {"SSD": True, "HDD": False}.get(windows)
    except Exception:
        liste_disques, ssd = [], None
    (minimum, maximum), (test_min, test_max) = duree_estimee(
        choix, liste_disques, memoire_go(), ssd
    )
    app.fenetre.config(cursor="")
    app.etat.config(text="Prêt")

    texte = (
        f"La maintenance va enchaîner {len(choix)} tâche(s), l'une après "
        "l'autre.\n\n"
        f"Durée estimée : environ {health.en_heures(minimum)} à "
        f"{health.en_heures(maximum)}.\n"
    )
    if "defender" in choix:
        texte += ("L'analyse antivirus complète est la plus longue : souvent "
                  "1 à 3 heures à elle seule.\n")
    texte += (
        "\nPendant ce temps, n'utilisez pas l'ordinateur. Laissez-le allumé "
        "(et branché si c'est un portable) : PC Fit l'empêche de se mettre "
        "en veille.\n"
    )
    if "ram" in choix:
        texte += (
            "\nLe test de la mémoire, lui, se fera au prochain redémarrage "
            f"(environ {health.en_heures(test_min)} à "
            f"{health.en_heures(test_max)} de plus). Vous redémarrerez quand "
            "vous voudrez.\n"
        )
    texte += "\nLancer la maintenance maintenant ?"
    if not messagebox.askyesno("PC Fit - Maintenance rapide", texte,
                               icon="warning"):
        return
    lancer(app, choix)


def lancer(app, choix):
    def preparer():
        app.creer_checklist(
            "Maintenance rapide en cours",
            [(cle, NOMS[cle]) for cle in choix],
        )
        tk.Label(
            app.zone,
            text="N'utilisez pas l'ordinateur pendant la maintenance. "
                 "Vous pouvez aller faire autre chose : PC Fit s'occupe de tout.",
            font=("Segoe UI", 11), fg=TEXTE, bg=FOND,
        ).pack(pady=(20, 10))
        bouton = tk.Button(
            app.zone, text="Arrêter la maintenance", font=("Segoe UI", 11),
            width=30,
        )
        bouton.config(command=lambda: demander_arret(app, bouton))
        bouton.pack(pady=6)

    def avant(cle):
        numero = choix.index(cle) + 1
        app.fenetre.after(0, lambda: app.etat.config(
            text=f"Tâche {numero}/{len(choix)} : {NOMS[cle]}..."
        ))
        app.changer_ligne(cle, f"▶  {NOMS[cle]} : en cours...", JAUNE)

    def apres(cle, tache):
        symbole, couleur = ETATS[tache["statut"]]
        if tache["statut"] == "ok":
            texte = "terminé"
        elif tache["statut"] == "attente":
            texte = "programmé pour le prochain redémarrage"
        elif tache["statut"] == "arretee":
            texte = "non faite"
        elif tache["statut"] == "attention":
            texte = "terminé, avec un point à regarder"
        else:
            texte = "échec"
        app.changer_ligne(cle, f"{symbole}  {NOMS[cle]} : {texte}", couleur)

    def a_la_fin(etat):
        app.arreter()
        app.barre.config(value=100)
        taches = etat["taches"].values()
        arretee = any(t["statut"] == "arretee" for t in taches)
        soucis = sum(t["statut"] in ("attention", "erreur") for t in taches)
        if arretee:
            titre_boite, couleur = "Maintenance arrêtée", ORANGE
        elif soucis:
            titre_boite, couleur = "Maintenance terminée", ORANGE
        else:
            titre_boite, couleur = "Maintenance terminée", VERT
        texte = ""
        if soucis:
            texte += f"{soucis} tâche(s) avec un point à regarder.\n\n"
        if etat["taches"].get("ram", {}).get("statut") == "attente":
            texte += ("Redémarrez quand vous voulez, avec « Redémarrer » (pas "
                      "« Arrêter ») : le test de la mémoire se fera à ce "
                      "moment-là.\n\n")
        texte += ("Le rapport complet s'ouvrira au prochain lancement "
                  "de PC Fit.")
        app.etat.config(text=titre_boite)
        outils.fenetre_message(app.fenetre, titre_boite, couleur, texte)
        app.afficher_menu()

    app.en_arriere_plan(
        "Maintenance rapide en cours...", False, "express",
        lambda: faire_maintenance(choix, avant, apres, app.progression),
        preparer=preparer, a_la_fin=a_la_fin,
    )


def demander_arret(app, bouton):
    if not messagebox.askyesno(
        "PC Fit",
        "Arrêter la maintenance ?\n\n"
        "La tâche en cours s'arrête (si des logiciels sont en train de se "
        "mettre à jour, PC Fit attend qu'ils aient fini). Les tâches "
        "suivantes ne seront pas faites.\n"
        "C'est sans danger pour votre PC.",
        parent=app.fenetre,
    ):
        return
    if not app.occupe:
        return  # la maintenance s'est terminée pendant la question
    bouton.config(text="Arrêt en cours...", state="disabled")
    app.etat.config(text="Arrêt en cours...")
    threading.Thread(target=arreter, daemon=True).start()


# ---------- Le rapport général, au lancement de PC Fit ----------

def rapport_au_lancement(app):
    # Appelée par maintenance.py juste après l'ouverture de PC Fit.
    # La lecture du journal de Windows prend une seconde : on la fait à part.
    etat = lire_etat()
    if not etat or etat.get("rapport", "vu") == "vu":
        return

    def tache():
        try:
            montrer = mettre_a_jour_test_memoire(etat)
        except Exception:
            montrer = False
        if montrer:
            enregistrer_etat(etat)
            app.fenetre.after(0, lambda: fenetre_rapport(app, etat))

    threading.Thread(target=tache, daemon=True).start()


def fenetre_rapport(app, etat):
    # Fenêtre à part : une ligne par tâche, avec son symbole et le détail
    boite = tk.Toplevel(app.fenetre)
    boite.title("PC Fit - Rapport de la maintenance rapide")
    boite.configure(bg=FOND)
    boite.transient(app.fenetre)
    boite.resizable(False, False)

    tk.Label(
        boite, text="Rapport de la maintenance rapide",
        font=("Segoe UI", 15, "bold"), fg=VERT, bg=FOND,
    ).pack(anchor="w", padx=25, pady=(20, 2))
    tk.Label(
        boite, text=f"Faite le {etat.get('debut', '?')}, "
                    f"terminée le {etat.get('fin', '?')}",
        font=("Segoe UI", 10), fg=GRIS, bg=FOND,
    ).pack(anchor="w", padx=25, pady=(0, 12))

    liste = tk.Frame(boite, bg=FOND, highlightbackground=CASE,
                     highlightthickness=2)
    liste.pack(padx=25, fill="x")
    soucis = 0
    for numero, cle in enumerate(etat.get("ordre", [])):
        tache = etat["taches"].get(cle)
        if not tache:
            continue
        if tache["statut"] in ("attention", "erreur"):
            soucis += 1
        symbole, couleur = ETATS.get(tache["statut"], ("?", TEXTE))
        tk.Label(
            liste, text=symbole, font=("Segoe UI", 14, "bold"),
            fg=couleur, bg=FOND, width=2,
        ).grid(row=numero * 2, column=0, rowspan=2, sticky="n",
               padx=(10, 6), pady=(8, 0))
        tk.Label(
            liste, text=NOMS_RAPPORT.get(cle, cle),
            font=("Segoe UI", 11, "bold"),
            fg=TEXTE, bg=FOND, anchor="w",
        ).grid(row=numero * 2, column=1, sticky="w", pady=(8, 0), padx=(0, 12))
        tk.Label(
            liste, text=tache["detail"], font=("Segoe UI", 10),
            fg=couleur if tache["statut"] != "ok" else GRIS, bg=FOND,
            anchor="w", justify="left", wraplength=560,
        ).grid(row=numero * 2 + 1, column=1, sticky="w", pady=(0, 6),
               padx=(0, 12))

    if soucis:
        conclusion = f"{soucis} point(s) à regarder, détaillé(s) ci-dessus."
        couleur = ORANGE
    elif any(t["statut"] == "attente" for t in etat["taches"].values()):
        conclusion = "Tout s'est bien passé. Il ne reste que le test de la mémoire."
        couleur = VERT
    else:
        conclusion = "Tout s'est bien passé, votre PC est en pleine forme !"
        couleur = VERT
    tk.Label(
        boite, text=conclusion, font=("Segoe UI", 12, "bold"),
        fg=couleur, bg=FOND,
    ).pack(anchor="w", padx=25, pady=(14, 0))
    tk.Button(
        boite, text="Fermer", font=("Segoe UI", 11, "bold"), width=12,
        command=boite.destroy,
    ).pack(pady=18)
    boite.bind("<Escape>", lambda e: boite.destroy())
    # Au milieu de la fenêtre de PC Fit
    boite.update_idletasks()
    x = app.fenetre.winfo_rootx() + (app.fenetre.winfo_width()
                                     - boite.winfo_width()) // 2
    y = app.fenetre.winfo_rooty() + (app.fenetre.winfo_height()
                                     - boite.winfo_height()) // 2
    boite.geometry(f"+{max(x, 0)}+{max(y, 0)}")
    boite.lift()
    boite.focus_set()
    # Le rapport complet est aussi gardé en texte dans le dossier Rapports
    outils.ecrire_rapport("Maintenance_rapide", texte_rapport(etat))
