"""Mises à jour des logiciels avec winget (version 0.2).

La première partie fait le travail : recherche, lecture et installation.
La seconde (« L'écran ») affiche la liste à cocher dans la fenêtre de PC Fit.
"""

import re
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox

from outils import (
    FOND, case, ecrire_rapport, lancer_commande, message, titre, zone_defilante,
)


def lire_mises_a_jour(sortie):
    # Lit le tableau de 'winget upgrade' et renvoie une liste de
    # (nom, identifiant, version actuelle, nouvelle version).
    # Un retour chariot suivi d'un saut de ligne compte pour UN seul saut.
    texte = sortie.replace("\r\n", "\n").replace("\r", "\n")
    lignes = [l.rstrip() for l in texte.split("\n") if l.strip()]

    # 1. Trouver la ligne de tirets, puis l'en-tête juste au-dessus
    index = None
    for i, ligne in enumerate(lignes):
        t = ligne.strip()
        if len(t) > 20 and set(t) == {"-"}:
            index = i
            break
    if index is None or index == 0:
        return []
    entete = lignes[index - 1]

    # 2. Position de début de chaque titre (français ou anglais)
    titres = {
        "nom": ("Nom", "Name"),
        "id": ("ID", "Id"),
        "version": ("Version",),
        "dispo": ("Disponible", "Available"),
        "source": ("Source",),
    }
    positions = {}
    for cle, noms in titres.items():
        for mot in noms:
            m = re.search(r"(?<!\S)" + re.escape(mot) + r"(?!\S)", entete)
            if m:
                positions[cle] = m.start()
                break
    if not all(k in positions for k in ("nom", "id", "version", "dispo")):
        return []

    d_nom, d_id = positions["nom"], positions["id"]
    d_ver, d_dispo = positions["version"], positions["dispo"]
    f_dispo = positions.get("source", len(entete) + 200)

    # 3. Lire chaque ligne du tableau, s'arrêter à la phrase de fin
    resultat = []
    for ligne in lignes[index + 1:]:
        if len(ligne) <= d_dispo:
            break
        nom = ligne[d_nom:d_id].strip()
        ident = ligne[d_id:d_ver].strip()
        actuelle = ligne[d_ver:d_dispo].strip()
        nouvelle = ligne[d_dispo:f_dispo].strip()
        if nom and ident and nouvelle:
            resultat.append((nom, ident, actuelle, nouvelle))
    return resultat


def chercher_mises_a_jour():
    # Cherche les mises à jour disponibles, sans rien installer.
    # Renvoie (liste lue, réponse brute de winget).
    code, sortie = lancer_commande(
        ["winget", "upgrade", "--accept-source-agreements"]
    )
    return lire_mises_a_jour(sortie), sortie


def ecrire_rapport_recherche(sortie, erreur=None):
    # Écrit un rapport de recherche quand il n'y a rien à installer
    entete = f"Recherche des mises à jour - {datetime.now():%d/%m/%Y %H:%M}\n"
    if erreur:
        contenu = entete + f"Erreur : {erreur}\n"
    else:
        contenu = (
            entete + "Résultat : tout est à jour.\n\n"
            f"--- Réponse de winget ---\n{sortie}\n"
        )
    return ecrire_rapport("Recherche_Maj", contenu)


def installer_mises_a_jour(choix, avant=None, apres=None):
    # Installe les logiciels choisis, un par un, et écrit le rapport.
    # choix : liste de (nom, identifiant).
    # avant(numero, total, nom) est appelé avant chaque installation,
    # apres(numero, total) juste après.
    # Renvoie (résumé, chemin du rapport).
    lignes = [f"Mises à jour - {datetime.now():%d/%m/%Y %H:%M}\n"]
    reussies, echecs = 0, []
    total = len(choix)
    for i, (nom, ident) in enumerate(choix, start=1):
        if avant:
            avant(i, total, nom)
        try:
            code, sortie = lancer_commande([
                "winget", "upgrade", "--id", ident, "--exact",
                "--accept-source-agreements",
                "--accept-package-agreements",
            ])
        except Exception as erreur:
            code, sortie = -1, str(erreur)
        lignes.append(f"=== {nom} - code {code} ===\n{sortie}\n")
        if code == 0:
            reussies += 1
        else:
            echecs.append(nom)
        if apres:
            apres(i, total)

    resume = f"{reussies} mise(s) à jour réussie(s) sur {total}."
    if echecs:
        resume += (
            "\n\nCertaines mises à jour nécessitent d'être faites "
            "à la main (le logiciel doit souvent être fermé, ou "
            "téléchargé sur le site de son éditeur) :\n- "
            + "\n- ".join(echecs)
        )
    lignes.insert(1, resume + "\n")
    return resume, ecrire_rapport("Maj", "\n".join(lignes))


# =====================================================================
# L'écran « Mettre à jour les logiciels »
# =====================================================================

def ecran(app):
    # Lance la recherche des mises à jour, sans rien installer
    app.vider_zone()
    app.demarrer("Recherche des mises à jour...", True, "recherche")

    def tache():
        try:
            liste, sortie = chercher_mises_a_jour()
            erreur = None
        except Exception as e:
            liste, sortie, erreur = [], "", str(e)
        app.fenetre.after(0, lambda: afficher_liste(app, liste, sortie, erreur))

    threading.Thread(target=tache, daemon=True).start()


def afficher_liste(app, liste, sortie, erreur):
    app.arreter()
    app.vider_zone()
    app.bouton_retour()

    if erreur or not liste:
        ecrire_rapport_recherche(sortie, erreur)
        texte = (
            "La recherche n'a pas fonctionné." if erreur
            else "Tout est à jour, rien à faire !"
        )
        message(app.zone, texte)
        app.etat.config(text=texte)
        return

    app.etat.config(text=f"{len(liste)} mise(s) à jour disponible(s)")
    titre(app.zone, "Cochez les logiciels à mettre à jour")
    interieur = zone_defilante(app.zone)

    # Une case par logiciel : (case cochée ?, nom, identifiant winget)
    cases = []
    for nom, ident, actuelle, nouvelle in liste:
        variable = tk.BooleanVar(value=True)
        cases.append((variable, nom, ident))
        case(
            interieur, f"{nom}   ({actuelle} → {nouvelle})",
            variable, police=("Segoe UI", 10),
        ).pack(anchor="w", pady=1)

    def tout_cocher(valeur):
        for variable, _, _ in cases:
            variable.set(valeur)

    boutons = tk.Frame(app.zone, bg=FOND)
    boutons.pack(pady=8)
    tk.Button(
        boutons, text="Tout cocher", command=lambda: tout_cocher(True),
    ).pack(side="left", padx=5)
    tk.Button(
        boutons, text="Tout décocher", command=lambda: tout_cocher(False),
    ).pack(side="left", padx=5)
    tk.Button(
        boutons, text="Installer la sélection",
        font=("Segoe UI", 11, "bold"),
        command=lambda: installer(
            app, [(nom, ident) for v, nom, ident in cases if v.get()]
        ),
    ).pack(side="left", padx=15)


def installer(app, choix):
    # choix : liste de (nom, identifiant) des logiciels cochés
    if not choix:
        messagebox.showwarning("PC Fit", "Cochez au moins un logiciel.")
        return

    def avant(numero, total, nom):
        app.fenetre.after(
            0, lambda: app.etat.config(text=f"{numero}/{total} : {nom}"),
        )

    def apres(numero, total):
        app.progression(numero * 100 / total)

    app.en_arriere_plan(
        "Mise à jour des logiciels en cours...", False, "maj",
        lambda: installer_mises_a_jour(choix, avant, apres),
    )
