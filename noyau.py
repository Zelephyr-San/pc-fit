"""Analyse et réparation des fichiers système de Windows (version 0.2).

SFC vérifie les fichiers de Windows, puis DISM répare l'image de Windows
qui sert de modèle. Ce fichier contient aussi son écran : la checklist
des deux étapes et le bouton « Annuler et revenir au menu principal ».
"""

import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox

from outils import (
    FOND, JAUNE, ORANGE, ROUGE, TEXTE, VERT,
    arreter_commandes, ecrire_rapport, lancer_commande,
)

# Les étapes de l'analyse, dans l'ordre : (clé, nom affiché, commande)
ETAPES = [
    ("sfc", "Vérification des fichiers de Windows (SFC)",
     ["sfc", "/scannow"]),
    ("dism", "Réparation de l'image de Windows (DISM)",
     ["DISM", "/Online", "/Cleanup-Image", "/RestoreHealth"]),
]

_annulation = threading.Event()


# ---------- Le travail ----------

def analyser_systeme(au_pourcentage=None, a_chaque_etape=None):
    # Lance SFC puis DISM et écrit le rapport.
    # au_pourcentage(valeur) : la barre, de 0 à 100 pour les deux étapes.
    # a_chaque_etape(clé, état, code) : état = "en cours", "fini" ou "annulé".
    # Renvoie (message de fin, chemin du rapport), ou None si l'utilisateur
    # a annulé.
    _annulation.clear()
    debut = datetime.now()
    resultats = []
    for numero, (cle, nom, commande) in enumerate(ETAPES):
        if _annulation.is_set():
            return None  # annulé entre deux étapes
        if a_chaque_etape:
            a_chaque_etape(cle, "en cours", None)

        def pourcentage(valeur, numero=numero):
            # SFC remplit la première moitié de la barre, DISM la seconde
            if au_pourcentage:
                au_pourcentage((numero * 100 + valeur) / len(ETAPES))

        code, sortie = lancer_commande(commande, pourcentage)
        if _annulation.is_set():
            if a_chaque_etape:
                a_chaque_etape(cle, "annulé", None)
            return None
        resultats.append((cle, code, sortie))
        if a_chaque_etape:
            a_chaque_etape(cle, "fini", code)

    ok = all(code == 0 for _, code, _ in resultats)
    contenu = f"Analyse du système - {debut:%d/%m/%Y %H:%M}\n"
    contenu += "".join(f"{cle.upper()} : code {code}\n" for cle, code, _ in resultats)
    contenu += "\n" + "".join(
        f"--- {cle.upper()} ---\n{sortie}\n" for cle, _, sortie in resultats
    )
    chemin = ecrire_rapport("Noyau", contenu)
    message = (
        "Analyse terminée, aucun problème." if ok
        else "Analyse terminée avec des avertissements."
    )
    return message, chemin


def annuler():
    # Arrête SFC ou DISM en cours. analyser_systeme() renvoie alors None.
    _annulation.set()
    arreter_commandes()


# ---------- L'écran ----------

def ecran(app):
    # Lance l'analyse et affiche son écran dans la fenêtre de PC Fit
    noms = {cle: nom for cle, nom, _ in ETAPES}

    def etape(cle, etat, code):
        nom = noms[cle]
        if etat == "en cours":
            app.changer_ligne(cle, f"▶  {nom} : en cours...", JAUNE)
        elif etat == "annulé":
            app.changer_ligne(cle, f"✖  {nom} : annulée", ROUGE)
        elif code == 0:
            app.changer_ligne(cle, f"✔  {nom} : terminée", VERT)
        else:
            app.changer_ligne(
                cle, f"✔  {nom} : terminée avec des avertissements (code {code})",
                ORANGE,
            )

    def preparer():
        app.creer_checklist(
            "Analyse et réparation du système",
            [(cle, nom) for cle, nom, _ in ETAPES],
        )
        tk.Label(
            app.zone,
            text="Cela peut prendre de 15 à 30 minutes. "
                 "Vous pouvez continuer à utiliser votre PC pendant ce temps.",
            font=("Segoe UI", 11), fg=TEXTE, bg=FOND,
        ).pack(pady=(20, 10))
        bouton = tk.Button(
            app.zone, text="Annuler et revenir au menu principal",
            font=("Segoe UI", 11), width=34,
        )
        bouton.config(command=lambda: demander_annulation(app, bouton))
        bouton.pack(pady=10)

    def a_la_fin(resultat):
        if resultat is None:
            app.arreter()
            app.afficher_menu()
            app.etat.config(text="Analyse annulée.")
        else:
            app.fin(*resultat)

    app.en_arriere_plan(
        "Analyse du système en cours...", False, "noyau",
        lambda: analyser_systeme(app.progression, etape),
        preparer=preparer, a_la_fin=a_la_fin,
    )


def demander_annulation(app, bouton):
    if not messagebox.askyesno(
        "PC Fit",
        "Arrêter l'analyse et revenir au menu principal ?\n\n"
        "C'est sans danger pour votre PC. Si la réparation (DISM) était "
        "commencée, Windows la terminera tout seul plus tard.\n"
        "Vous pourrez relancer l'analyse quand vous voudrez.",
        parent=app.fenetre,
    ):
        return
    if not app.occupe:
        return  # l'analyse s'est terminée pendant la question
    bouton.config(text="Annulation en cours...", state="disabled")
    app.etat.config(text="Annulation en cours...")
    # Arrêter SFC ou DISM peut prendre quelques secondes : on le fait à part
    # pour que la fenêtre ne se fige pas.
    threading.Thread(target=annuler, daemon=True).start()
