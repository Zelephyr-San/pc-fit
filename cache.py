"""Nettoyage des caches : fichiers temporaires, shaders, miniatures, corbeille
(version 0.2).

On ne supprime que des fichiers que Windows recrée tout seul. La corbeille
est la seule exception : elle est vidée définitivement, et l'écran
demande toujours une confirmation avant.

La première partie fait le travail. La seconde (« L'écran ») affiche
les cases à cocher et la progression dans la fenêtre de PC Fit.
"""

import ctypes
import os
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

from outils import (
    FOND, JAUNE, ORANGE, ROUGE, VERT, case, ecrire_rapport, en_taille, titre,
)

# (clé, texte affiché, coché par défaut)
CATEGORIES_CACHE = [
    ("temp_user", "Fichiers temporaires de l'utilisateur", True),
    ("temp_win", "Fichiers temporaires de Windows", True),
    ("shaders", "Cache des shaders Nvidia et DirectX (jeux)", True),
    ("miniatures", "Cache des miniatures et des icônes", True),
    ("corbeille", "Vider la corbeille (suppression définitive)", False),
]


class INFOCORBEILLE(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("i64Size", ctypes.c_longlong),
        ("i64NumItems", ctypes.c_longlong),
    ]


def supprimer_fichier(chemin):
    # Renvoie la taille libérée, ou None si le fichier est en cours d'utilisation
    try:
        taille = os.lstat(chemin).st_size
        os.unlink(chemin)
        return taille
    except OSError:
        return None


def vider_dossier(dossier):
    # Supprime le CONTENU d'un dossier, jamais le dossier lui-même.
    # Renvoie (octets libérés, nombre de fichiers ignorés).
    liberes, ignores = 0, 0
    if not dossier.is_dir():
        return 0, 0
    for element in dossier.iterdir():
        if element.name.startswith("_MEI"):
            continue  # dossier de travail de PC Fit une fois transformé en exe
        if element.is_symlink() or element.is_junction():
            continue  # on ne suit jamais un raccourci de dossier
        if element.is_dir():
            a_retirer = []
            for racine, sous_dossiers, fichiers in os.walk(element):
                sous_dossiers[:] = [
                    d for d in sous_dossiers
                    if not os.path.islink(os.path.join(racine, d))
                    and not os.path.isjunction(os.path.join(racine, d))
                ]
                for nom in fichiers:
                    taille = supprimer_fichier(os.path.join(racine, nom))
                    if taille is None:
                        ignores += 1
                    else:
                        liberes += taille
                a_retirer.extend(os.path.join(racine, d) for d in sous_dossiers)
            for chemin in reversed(a_retirer):
                try:
                    os.rmdir(chemin)
                except OSError:
                    pass
            try:
                element.rmdir()
            except OSError:
                pass
        else:
            taille = supprimer_fichier(element)
            if taille is None:
                ignores += 1
            else:
                liberes += taille
    return liberes, ignores


def vider_corbeille():
    info = INFOCORBEILLE()
    info.cbSize = ctypes.sizeof(INFOCORBEILLE)
    ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
    taille = info.i64Size
    # 7 = sans confirmation, sans fenêtre de progression, sans son
    resultat = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 7)
    return (taille if resultat == 0 else 0), 0


def nettoyer_categorie(cle):
    # Nettoie un type de cache. Renvoie (octets libérés, fichiers ignorés).
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    donnees = Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData"))
    windows = Path(os.environ.get("SystemRoot", "C:\\Windows"))

    if cle == "temp_user":
        return vider_dossier(Path(os.environ.get("TEMP", str(local / "Temp"))))
    if cle == "temp_win":
        return vider_dossier(windows / "Temp")
    if cle == "shaders":
        total, ignores = 0, 0
        for dossier in (
            local / "NVIDIA" / "DXCache",
            local / "NVIDIA" / "GLCache",
            donnees / "NVIDIA Corporation" / "NV_Cache",
            local / "D3DSCache",
        ):
            liberes, en_cours = vider_dossier(dossier)
            total += liberes
            ignores += en_cours
        return total, ignores
    if cle == "miniatures":
        total, ignores = 0, 0
        explorer = local / "Microsoft" / "Windows" / "Explorer"
        if explorer.is_dir():
            for motif in ("thumbcache_*.db", "iconcache_*.db"):
                for fichier in explorer.glob(motif):
                    taille = supprimer_fichier(fichier)
                    if taille is None:
                        ignores += 1
                    else:
                        total += taille
        return total, ignores
    if cle == "corbeille":
        return vider_corbeille()
    return 0, 0


def detail_nettoyage(liberes, ignores):
    detail = f"{en_taille(liberes)} libérés"
    if ignores:
        detail += f" ({ignores} fichier(s) en cours d'utilisation, ignorés)"
    return detail


def nettoyer_selection(choix, avant=None, apres=None):
    # Nettoie les caches choisis, un par un, et écrit le rapport.
    # choix : liste de (clé, texte).
    # avant(cle, texte) est appelé avant chaque nettoyage,
    # apres(cle, texte, numero, detail) juste après (detail vaut None
    # si le nettoyage a échoué).
    # Renvoie (message de fin, chemin du rapport).
    lignes = [f"Nettoyage des caches - {datetime.now():%d/%m/%Y %H:%M}\n"]
    total = 0
    for i, (cle, texte) in enumerate(choix, start=1):
        if avant:
            avant(cle, texte)
        try:
            liberes, ignores = nettoyer_categorie(cle)
        except Exception as erreur:
            lignes.append(f"{texte} : erreur - {erreur}")
            if apres:
                apres(cle, texte, i, None)
            continue
        total += liberes
        detail = detail_nettoyage(liberes, ignores)
        lignes.append(f"{texte} : {detail}")
        if apres:
            apres(cle, texte, i, detail)

    message = f"Nettoyage terminé : {en_taille(total)} libérés."
    lignes.insert(1, message + "\n")
    return message, ecrire_rapport("Cache", "\n".join(lignes))


# =====================================================================
# L'écran « Vider les caches »
# =====================================================================

def ecran(app):
    app.vider_zone()
    app.bouton_retour()
    titre(app.zone, "Quels caches vider ?")

    cases = {}
    for cle, texte, coche in CATEGORIES_CACHE:
        cases[cle] = tk.BooleanVar(value=coche)
        case(app.zone, texte, cases[cle]).pack(anchor="w", padx=60, pady=4)

    tk.Label(
        app.zone,
        text=(
            "Seuls des fichiers que Windows recrée tout seul sont "
            "supprimés, jamais vos documents. La corbeille, elle, "
            "est vidée définitivement."
        ),
        font=("Segoe UI", 9), fg=ORANGE, bg=FOND,
        wraplength=560, justify="left",
    ).pack(anchor="w", padx=60, pady=10)
    tk.Button(
        app.zone, text="Vider la sélection",
        font=("Segoe UI", 12, "bold"),
        command=lambda: lancer(app, [
            (cle, texte) for cle, texte, _ in CATEGORIES_CACHE
            if cases[cle].get()
        ]),
    ).pack(pady=10)


def lancer(app, choix):
    # choix : liste de (clé, texte) des caches cochés
    if not choix:
        messagebox.showwarning("PC Fit", "Cochez au moins une case.")
        return
    if any(cle == "corbeille" for cle, _ in choix):
        if not messagebox.askyesno(
            "PC Fit",
            "La corbeille sera vidée définitivement : les fichiers "
            "qu'elle contient ne pourront plus être récupérés.\n\n"
            "Continuer ?",
        ):
            return

    def preparer():
        app.creer_checklist("Progression du nettoyage", choix)

    def avant(cle, texte):
        app.changer_ligne(cle, f"▶  {texte}...", JAUNE)

    def apres(cle, texte, numero, detail):
        if detail is None:
            app.changer_ligne(cle, f"✖  {texte} : erreur", ROUGE)
        else:
            app.changer_ligne(cle, f"✔  {texte} : {detail}", VERT)
        app.progression(numero * 100 / len(choix))

    app.en_arriere_plan(
        "Nettoyage en cours...", False, "cache",
        lambda: nettoyer_selection(choix, avant, apres),
        preparer,
    )
