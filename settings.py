"""Paramètres de PC Fit (version 0.3).

La première partie fait le travail : retenir les fonctions actives du menu,
lire la version de chaque fichier et vérifier que les fichiers de PC Fit
sont en bon état. La seconde (« L'écran ») affiche l'écran « Paramètres ».

Les réglages sont rangés dans le dossier de PC Fit (parametres.json).
L'historique des actions est géré par outils.py (actions.json).

Fonctions à venir (boutons grisés de l'encadré « Future features ») :
    - changer le thème (couleurs, « enveloppes » de PC Fit) ;
    - changer la langue (français, anglais, espagnol, allemand, russe) ;
    - vérifier les mises à jour de PC Fit et les installer ;
    - désinstaller PC Fit et tous ses fichiers ;
    - réparer ou remplacer un fichier abîmé (avec GitHub).
"""

import json
import re
import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import outils
from outils import CASE, FOND, GRIS, ROUGE, TEXTE, VERT, ORANGE

# Les fonctions du menu principal, dans l'ordre du menu : (clé, nom du bouton)
FONCTIONS = [
    ("express", "Maintenance rapide"),
    ("noyau", "Analyser et réparer le système"),
    ("disques", "Optimiser les disques"),
    ("maj", "Mettre à jour les logiciels"),
    ("cache", "Vider les caches"),
    ("sante", "Santé du PC"),
    ("logiciels", "Logiciels installés"),
    ("switching", "Périphériques et confidentialité"),
]

# Les fichiers de PC Fit, avec ce que fait chacun
FICHIERS = [
    ("maintenance.py", "Menu principal"),
    ("outils.py", "Outils communs"),
    ("noyau.py", "Analyse du système"),
    ("disques.py", "Disques"),
    ("maj.py", "Mises à jour"),
    ("logiciels.py", "Logiciels installés"),
    ("cache.py", "Caches"),
    ("health.py", "Santé du PC"),
    ("switching.py", "Périphériques"),
    ("express.py", "Maintenance rapide"),
    ("settings.py", "Paramètres"),
    ("phrases.py", "Phrases"),
]

# Le dossier où se trouvent les fichiers .py de PC Fit. Dans l'exe, une
# copie des .py est rangée dans _internal\sources (voir pcfit.spec) pour
# que les versions et la vérification marchent aussi.
if getattr(sys, "frozen", False):
    DOSSIER_PC_FIT = Path(sys._MEIPASS) / "sources"
else:
    DOSSIER_PC_FIT = Path(__file__).resolve().parent


# ---------- Réglages enregistrés ----------

def fichier_parametres():
    return outils.dossier_pc_fit() / "parametres.json"


def lire_parametres():
    try:
        reglages = json.loads(fichier_parametres().read_text(encoding="utf-8"))
        return reglages if isinstance(reglages, dict) else {}
    except (OSError, ValueError):
        return {}  # pas encore de réglages : tout est actif


def enregistrer_parametres(reglages):
    try:
        fichier = fichier_parametres()
        fichier.parent.mkdir(parents=True, exist_ok=True)
        fichier.write_text(
            json.dumps(reglages, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    except OSError:
        pass


def fonction_active(cle):
    return cle not in lire_parametres().get("desactivees", [])


def changer_fonction(cle, active):
    reglages = lire_parametres()
    desactivees = set(reglages.get("desactivees", []))
    if active:
        desactivees.discard(cle)
    else:
        desactivees.add(cle)
    reglages["desactivees"] = sorted(desactivees)
    enregistrer_parametres(reglages)


# ---------- Versions et vérification des fichiers ----------

def lire_version(texte):
    # La version est écrite en haut de chaque fichier : « (version 0.7) »
    trouve = re.search(r"\(version\s+([\d.]+)\)", texte[:1500])
    return trouve.group(1) if trouve else "?"


def version_fichier(nom):
    try:
        return lire_version((DOSSIER_PC_FIT / nom).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return "?"


def verifier_fichiers():
    # Pour chaque fichier : est-il là, se lit-il, et Python le
    # comprend-il sans erreur d'écriture ? Rien n'est modifié.
    # Renvoie une liste de (fichier, version, réussi, détail).
    resultats = []
    for nom, _ in FICHIERS:
        chemin = DOSSIER_PC_FIT / nom
        if not chemin.is_file():
            resultats.append((nom, "?", False, "fichier introuvable"))
            continue
        try:
            texte = chemin.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as erreur:
            resultats.append((nom, "?", False, f"illisible ({erreur})"))
            continue
        try:
            compile(texte, nom, "exec")
        except SyntaxError as erreur:
            resultats.append((nom, lire_version(texte), False,
                              f"erreur ligne {erreur.lineno} : {erreur.msg}"))
            continue
        resultats.append((nom, lire_version(texte), True, "en bon état"))
    return resultats


# =====================================================================
# L'écran
# =====================================================================

def encadre(parent, titre_encadre, colonne):
    # Un cadre avec un titre vert, placé dans une des trois colonnes
    boite = tk.Frame(parent, bg=FOND, highlightbackground=CASE,
                     highlightthickness=2)
    boite.grid(row=0, column=colonne, padx=12, sticky="n")
    tk.Label(
        boite, text=titre_encadre, font=("Segoe UI", 13, "bold"),
        fg=VERT, bg=FOND,
    ).pack(anchor="w", padx=15, pady=(10, 6))
    return boite


def ecran(app):
    app.vider_zone()
    tk.Button(
        app.zone, text="← Retour", font=("Segoe UI", 11),
        command=app.afficher_menu,
    ).pack(anchor="w", padx=15)
    colonnes = tk.Frame(app.zone, bg=FOND)
    colonnes.pack(pady=5)
    colonne_fonctions(app, colonnes)
    colonne_application(app, colonnes)
    colonne_fichiers(app, colonnes)
    app.etat.config(text="Paramètres")


# ---------- Colonne 1 : les fonctions du menu ----------

def colonne_fonctions(app, parent):
    boite = encadre(parent, "Fonctions du menu", 0)
    tk.Label(
        boite, text="Décochez ce que vous n'utilisez jamais :\n"
                    "le bouton disparaît du menu principal.",
        font=("Segoe UI", 10), fg=GRIS, bg=FOND, justify="left",
    ).pack(anchor="w", padx=15, pady=(0, 6))
    variables = {}
    for cle, nom in FONCTIONS:
        variable = tk.BooleanVar(value=fonction_active(cle))
        variables[cle] = variable
        case = outils.case(boite, nom, variable)
        case.config(command=lambda c=cle: basculer(app, variables, c))
        case.pack(anchor="w", padx=15, pady=2)
    tk.Frame(boite, bg=FOND, height=10).pack()


def basculer(app, variables, cle):
    variable = variables[cle]
    # Au moins une fonction doit rester dans le menu
    if not any(v.get() for v in variables.values()):
        variable.set(True)
        outils.fenetre_message(
            app.fenetre, "Gardez au moins une fonction", ORANGE,
            "Le menu principal ne peut pas être vide : "
            "laissez au moins une fonction cochée.",
        )
        return
    changer_fonction(cle, variable.get())
    app.etat.config(text="Réglage enregistré.")


# ---------- Colonne 2 : l'application ----------

def colonne_application(app, parent):
    boite = encadre(parent, "Application", 1)
    for texte, action in (
        ("Historique des actions", lambda: fenetre_historique(app)),
        ("Vider le dossier Rapports", lambda: vider_rapports(app)),
        ("Vérifier l'intégrité des fichiers", lambda: verifier(app)),
    ):
        tk.Button(
            boite, text=texte, font=("Segoe UI", 11), width=32,
            command=action,
        ).pack(padx=15, pady=4)

    # Les fonctions à venir : boutons grisés, reliés à rien pour l'instant
    futur = tk.Frame(boite, bg=FOND, highlightbackground=CASE,
                     highlightthickness=1)
    futur.pack(padx=15, pady=(12, 15), fill="x")
    tk.Label(
        futur, text="Future features", font=("Segoe UI", 11, "bold"),
        fg=GRIS, bg=FOND,
    ).pack(anchor="w", padx=10, pady=(6, 2))
    for texte in ("Thème", "Langue", "Mise à jour de l'application",
                  "Désinstaller PC Fit"):
        tk.Button(
            futur, text=f"{texte}  (bientôt)", font=("Segoe UI", 10),
            width=34, state="disabled",
        ).pack(padx=10, pady=3)
    tk.Frame(futur, bg=FOND, height=6).pack()


def vider_rapports(app):
    if not messagebox.askyesno(
        "PC Fit",
        "Supprimer tous les rapports du dossier Rapports ?\n\n"
        "(Ils s'effacent déjà tout seuls au bout de "
        f"{outils.DUREE_CONSERVATION_JOURS} jours.)",
    ):
        return
    nombre = outils.vider_rapports()
    outils.noter_action(f"{nombre} rapport(s) supprimé(s)")
    app.etat.config(text=f"Dossier Rapports vidé : {nombre} rapport(s) supprimé(s).")


# ---------- Colonne 3 : les fichiers de PC Fit ----------

def colonne_fichiers(app, parent):
    boite = encadre(parent, f"Fichiers de PC Fit  (v{app.version_pc_fit})", 2)
    tableau = tk.Frame(boite, bg=FOND)
    tableau.pack(padx=15, pady=(0, 12))
    app.lignes_fichiers = {}
    for numero, (nom, role) in enumerate(FICHIERS):
        # ○ : pas encore vérifié, ✔ ou ✖ après la vérification
        etat = tk.Label(tableau, text="○", font=("Segoe UI", 10),
                        fg=GRIS, bg=FOND)
        etat.grid(row=numero, column=0, padx=(0, 6))
        tk.Label(tableau, text=role, font=("Segoe UI", 10), fg=TEXTE,
                 bg=FOND, anchor="w", width=18).grid(row=numero, column=1)
        tk.Label(tableau, text=nom, font=("Segoe UI", 9), fg=GRIS,
                 bg=FOND, anchor="w", width=14).grid(row=numero, column=2)
        tk.Label(tableau, text=f"v{version_fichier(nom)}",
                 font=("Segoe UI", 10, "bold"), fg=VERT, bg=FOND,
                 anchor="e", width=7).grid(row=numero, column=3)
        app.lignes_fichiers[nom] = etat


def verifier(app):
    resultats = verifier_fichiers()
    rates = [r for r in resultats if not r[2]]
    lignes = [f"Vérification des fichiers de PC Fit ({DOSSIER_PC_FIT})", ""]
    for nom, version, reussi, detail in resultats:
        if nom in app.lignes_fichiers:
            app.lignes_fichiers[nom].config(
                text="✔" if reussi else "✖", fg=VERT if reussi else ROUGE
            )
        lignes.append(f"{'OK ' if reussi else 'ERREUR'}  {nom} (v{version}) : {detail}")
    chemin = outils.ecrire_rapport("Integrite", "\n".join(lignes) + "\n")
    if rates:
        texte = "\n".join(f"✖ {nom} : {detail}" for nom, _, _, detail in rates)
        app.etat.config(text=f"{len(rates)} fichier(s) avec un problème : voir le rapport.")
        outils.fenetre_message(
            app.fenetre, "Un problème a été trouvé", ROUGE,
            f"{texte}\n\nRapport : {chemin}",
        )
    else:
        app.etat.config(text="Tous les fichiers de PC Fit sont en bon état.")
        outils.fenetre_message(
            app.fenetre, "Tout est en ordre", VERT,
            f"Les {len(resultats)} fichiers de PC Fit sont présents et "
            f"en bon état.\n\nRapport : {chemin}",
        )


# ---------- La fenêtre de l'historique ----------

def fenetre_historique(app):
    # Petite fenêtre à part, en bas à droite de PC Fit.
    # Si elle est déjà ouverte, on la remet simplement devant.
    ancienne = getattr(app, "boite_historique", None)
    if ancienne is not None and ancienne.winfo_exists():
        ancienne.lift()
        return

    boite = tk.Toplevel(app.fenetre)
    app.boite_historique = boite
    boite.title("PC Fit - Historique")
    boite.configure(bg=FOND)
    boite.transient(app.fenetre)
    largeur, hauteur = 620, 470
    x = app.fenetre.winfo_rootx() + app.fenetre.winfo_width() - largeur - 20
    y = app.fenetre.winfo_rooty() + app.fenetre.winfo_height() - hauteur - 20
    boite.geometry(f"{largeur}x{hauteur}+{max(x, 0)}+{max(y, 0)}")

    tk.Label(
        boite, text=f"Les {outils.HISTORIQUE_MAX} dernières actions",
        font=("Segoe UI", 13, "bold"), fg=VERT, bg=FOND,
    ).pack(anchor="w", padx=15, pady=(12, 4))
    texte = tk.Text(
        boite, font=("Consolas", 9), bg=CASE, fg=TEXTE, relief="flat",
        wrap="none", height=20,
    )
    texte.pack(fill="both", expand=True, padx=15)

    boutons = tk.Frame(boite, bg=FOND)
    boutons.pack(pady=10)
    tk.Button(
        boutons, text="Sauvegarder", font=("Segoe UI", 11), width=14,
        command=lambda: sauvegarder(boite),
    ).pack(side="left", padx=8)
    tk.Button(
        boutons, text="Effacer", font=("Segoe UI", 11), width=14,
        command=lambda: effacer(boite),
    ).pack(side="left", padx=8)

    deja_affiche = [None]

    def rafraichir():
        # Toutes les secondes, tant que la fenêtre est ouverte :
        # les nouvelles actions apparaissent toutes seules
        if not boite.winfo_exists():
            return
        actions = outils.lire_historique()
        if actions != deja_affiche[0]:
            deja_affiche[0] = actions
            texte.config(state="normal")
            texte.delete("1.0", "end")
            if not actions:
                texte.insert("end", "Aucune action pour l'instant.")
            # La plus récente en haut
            for action in reversed(actions):
                texte.insert("end", f"{action['quand']}   {action['action']}\n")
            texte.config(state="disabled")
        boite.after(1000, rafraichir)

    rafraichir()


def sauvegarder(boite):
    chemin = filedialog.asksaveasfilename(
        parent=boite, title="Où enregistrer l'historique ?",
        defaultextension=".txt",
        initialfile=f"Historique_PC_Fit_{datetime.now():%Y-%m-%d_%Hh%M}.txt",
        filetypes=[("Fichier texte", "*.txt")],
    )
    if not chemin:
        return  # l'utilisateur a cliqué sur Annuler
    try:
        outils.sauvegarder_historique(chemin)
        messagebox.showinfo("PC Fit", f"Historique enregistré :\n{chemin}",
                            parent=boite)
    except OSError as erreur:
        messagebox.showwarning("PC Fit", f"Impossible d'enregistrer :\n{erreur}",
                               parent=boite)


def effacer(boite):
    if messagebox.askyesno(
        "PC Fit",
        "Effacer tout l'historique des actions ?\n\n"
        "(Vos check-ups et vos rapports ne sont pas touchés.)",
        parent=boite,
    ):
        outils.effacer_historique()
