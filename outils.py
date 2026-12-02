"""Outils communs à tout PC Fit (version 0.6).

Deux parties :
- le travail : droits administrateur, rapports, historique des actions,
  commandes, tailles ;
- l'interface commune : les couleurs, le style et les petits éléments
  (titres, cases, zone qui défile, icônes, fenêtre de message) que tous
  les écrans de PC Fit réutilisent.
"""

import ctypes
import json
import re
import subprocess
import sys
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk

DUREE_CONSERVATION_JOURS = 3
SANS_CONSOLE = 0x08000000  # empêche l'ouverture d'une fenêtre noire


# ---------- Droits administrateur ----------

def est_administrateur():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def relancer_en_administrateur():
    # Dans l'exe, sys.argv[0] est l'exe lui-même : on ne le repasse pas.
    arguments = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
    parametres = " ".join(f'"{arg}"' for arg in arguments)
    ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, parametres, None, 1
    )


# ---------- Dossier de PC Fit ----------

def dossier_pc_fit():
    # Le dossier où PC Fit est installé : celui de « PC Fit.exe », ou celui
    # de maintenance.py quand on lance les fichiers .py. Tout ce que PC Fit
    # crée y est rangé : Rapports, Historique, parametres.json, actions.json,
    # maintenance_rapide.json. PC Fit tourne en administrateur, il a donc le
    # droit d'écrire ici, même dans Program Files.
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


# ---------- Rapports ----------

def dossier_rapports():
    dossier = dossier_pc_fit() / "Rapports"
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier


def nettoyer_vieux_rapports(dossier):
    limite = time.time() - DUREE_CONSERVATION_JOURS * 24 * 3600
    for fichier in dossier.iterdir():
        if fichier.is_file() and fichier.stat().st_mtime < limite:
            try:
                fichier.unlink()
            except OSError:
                pass


def ecrire_rapport(nom, contenu):
    horodatage = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    chemin = dossier_rapports() / f"Rapport_{nom}_{horodatage}.txt"
    chemin.write_text(contenu, encoding="utf-8")
    return chemin


def vider_rapports():
    # Supprime tous les rapports, tout de suite. Renvoie le nombre supprimé.
    nombre = 0
    for fichier in dossier_rapports().iterdir():
        if fichier.is_file():
            try:
                fichier.unlink()
                nombre += 1
            except OSError:
                pass  # rapport ouvert ailleurs : on le laisse
    return nombre


# ---------- Historique des actions ----------

# Les dernières actions faites dans PC Fit, avec la date et l'heure à la
# seconde. Au-delà de HISTORIQUE_MAX, la plus ancienne est effacée.
# Rangé dans le dossier de PC Fit (actions.json) : un fichier à part, qui n'a rien
# à voir avec les check-ups du dossier Historique.
HISTORIQUE_MAX = 20
_ecran_actuel = ["Menu principal"]


def fichier_historique():
    return dossier_pc_fit() / "actions.json"


def lire_historique():
    # Renvoie la liste des actions, de la plus ancienne à la plus récente :
    # [{"quand": "02/12/2026 20:14:37", "action": "..."}, ...]
    try:
        actions = json.loads(fichier_historique().read_text(encoding="utf-8"))
        return actions if isinstance(actions, list) else []
    except (OSError, ValueError):
        return []


def _ecrire_historique(actions):
    try:
        fichier = fichier_historique()
        fichier.parent.mkdir(parents=True, exist_ok=True)
        fichier.write_text(
            json.dumps(actions, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    except OSError:
        pass  # l'historique ne doit jamais bloquer PC Fit


def changer_ecran(nom):
    # L'écran où l'on se trouve : il est écrit devant chaque action
    _ecran_actuel[0] = nom


def noter_action(texte, avec_ecran=True):
    # Ajoute une action, par exemple « Santé du PC › Onglet « Entretien » »
    if avec_ecran:
        texte = f"{_ecran_actuel[0]} › {texte}"
    actions = lire_historique()
    actions.append({
        "quand": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "action": texte,
    })
    _ecrire_historique(actions[-HISTORIQUE_MAX:])


def effacer_historique():
    _ecrire_historique([])


def sauvegarder_historique(chemin):
    # Copie l'historique dans un fichier texte choisi par l'utilisateur
    lignes = [f"Historique de PC Fit, enregistré le "
              f"{datetime.now().strftime('%d/%m/%Y à %H:%M:%S')}", ""]
    for action in lire_historique():
        lignes.append(f"{action['quand']}   {action['action']}")
    Path(chemin).write_text("\n".join(lignes) + "\n", encoding="utf-8")


# ---------- Commandes ----------

# Commandes Windows en train de tourner, pour pouvoir les arrêter
# (bouton « Annuler »)
_en_cours = set()

def decoder(octets):
    for codage in ("utf-8", "cp850", "cp1252"):
        try:
            return octets.decode(codage)
        except UnicodeDecodeError:
            continue
    return octets.decode("utf-8", errors="replace")


def lancer_commande(commande, au_pourcentage=None):
    # Lance une commande Windows sans fenêtre noire. Renvoie (code, sortie).
    # Si au_pourcentage est fourni, il est appelé à chaque pourcentage lu.
    processus = subprocess.Popen(
        commande,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=SANS_CONSOLE,
    )
    _en_cours.add(processus)
    morceaux = []
    tampon = b""
    try:
        while True:
            octet = processus.stdout.read(1)
            if not octet:
                break
            morceaux.append(octet)
            if octet in (b"\r", b"\n"):
                ligne = decoder(tampon)
                tampon = b""
                trouve = re.search(r"(\d{1,3}(?:[.,]\d+)?)\s*%", ligne)
                if trouve and au_pourcentage:
                    valeur = float(trouve.group(1).replace(",", "."))
                    au_pourcentage(min(valeur, 100))
            else:
                tampon += octet
        processus.wait()
    finally:
        _en_cours.discard(processus)
    return processus.returncode, decoder(b"".join(morceaux))


def arreter_commandes():
    # Arrête toutes les commandes lancées par lancer_commande(), avec ce
    # qu'elles ont elles-mêmes lancé (/T). Leur lancer_commande() se termine
    # alors normalement, avec ce qui avait été lu jusque-là.
    for processus in list(_en_cours):
        subprocess.run(
            ["taskkill", "/PID", str(processus.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=SANS_CONSOLE,
        )


# ---------- Affichage des tailles ----------

def en_go(octets):
    return f"{octets / 1024**3:.0f} Go"


def en_taille(octets):
    if octets >= 1024**3:
        return f"{octets / 1024**3:.2f} Go"
    return f"{octets / 1024**2:.0f} Mo"


# =====================================================================
# Interface commune
# =====================================================================

# ---------- Couleurs de PC Fit ----------

FOND = "#1e1e2e"
TEXTE = "#cdd6f4"
VERT = "#a6e3a1"
CASE = "#313244"
JAUNE = "#f9e2af"
ORANGE = "#fab387"
ROUGE = "#f38ba8"
GRIS = "#6c7086"

# Niveau d'espace d'un disque -> couleur de la barre et du message
NIVEAUX = {"vert": VERT, "orange": ORANGE, "rouge": ROUGE}


def appliquer_style():
    # Barres de progression colorées, onglets et tableaux aux couleurs de PC Fit
    style = ttk.Style()
    style.theme_use("clam")
    for niveau, couleur in NIVEAUX.items():
        style.configure(
            f"{niveau}.Horizontal.TProgressbar",
            background=couleur, troughcolor=CASE, borderwidth=0,
        )
    style.configure("TNotebook", background=FOND, borderwidth=0)
    style.configure(
        "TNotebook.Tab", background=CASE, foreground=TEXTE,
        padding=(10, 4), font=("Segoe UI", 10),
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", VERT)], foreground=[("selected", FOND)],
    )
    style.configure(
        "Treeview", background=CASE, fieldbackground=CASE,
        foreground=TEXTE, rowheight=24, font=("Segoe UI", 10), borderwidth=0,
    )
    style.configure(
        "Treeview.Heading", background=FOND, foreground=VERT,
        font=("Segoe UI", 10, "bold"),
    )
    style.map("Treeview", background=[("selected", "#45475a")])


# ---------- Petits éléments réutilisés par les écrans ----------

def titre(parent, texte):
    tk.Label(
        parent, text=texte, font=("Segoe UI", 13, "bold"), fg=TEXTE, bg=FOND,
    ).pack(pady=8)


def message(parent, texte):
    tk.Label(
        parent, text=texte, font=("Segoe UI", 14), fg=TEXTE, bg=FOND,
    ).pack(pady=40)


def case(parent, texte, variable, police=("Segoe UI", 11)):
    # Case à cocher aux couleurs de PC Fit (à placer avec .pack ou .grid)
    return tk.Checkbutton(
        parent, text=texte, variable=variable, font=police,
        fg=TEXTE, bg=FOND, selectcolor=CASE,
        activebackground=FOND, activeforeground=TEXTE,
    )


def zone_defilante(parent):
    # Crée une zone avec barre de défilement, renvoie le cadre intérieur
    cadre = tk.Frame(parent, bg=FOND)
    cadre.pack(fill="both", expand=True, padx=20)
    toile = tk.Canvas(cadre, bg=FOND, highlightthickness=0)
    defilement = ttk.Scrollbar(cadre, command=toile.yview)
    interieur = tk.Frame(toile, bg=FOND)
    interieur.bind(
        "<Configure>",
        lambda e: toile.configure(scrollregion=toile.bbox("all")),
    )
    toile.create_window((0, 0), window=interieur, anchor="nw")
    toile.configure(yscrollcommand=defilement.set)
    toile.pack(side="left", fill="both", expand=True)
    defilement.pack(side="right", fill="y")
    return interieur


def icone(parent, traits, action, couleur_survol, taille=20):
    # Petit pictogramme blanc dessiné par PC Fit (pas besoin de fichier
    # image). traits : liste de (coordonnées, épaisseur).
    # Il change de couleur au survol et lance action() au clic.
    toile = tk.Canvas(
        parent, width=taille, height=taille, bg=FOND,
        highlightthickness=0, cursor="hand2",
    )
    dessins = [
        toile.create_line(*points, fill="white", width=epaisseur,
                          capstyle="round", joinstyle="round")
        for points, epaisseur in traits
    ]

    def couleur(teinte):
        for dessin in dessins:
            toile.itemconfig(dessin, fill=teinte)

    toile.bind("<Enter>", lambda e: couleur(couleur_survol))
    toile.bind("<Leave>", lambda e: couleur("white"))
    toile.bind("<Button-1>", lambda e: action())
    return toile


_cadenas = []  # l'image, gardée une fois créée (sinon Tkinter l'efface)


def image_cadenas():
    # Petit cadenas rouge de 16 x 16 points, dessiné par PC Fit (pas besoin
    # de fichier image). Utilisé par les logiciels et les interrupteurs.
    if not _cadenas:
        image = tk.PhotoImage(width=16, height=16)
        # put(couleur, to=(x début, y début, x fin, y fin)), fin non comprise
        image.put(ROUGE, to=(5, 1, 11, 3))    # haut de l'anse
        image.put(ROUGE, to=(4, 2, 6, 8))     # anse, côté gauche
        image.put(ROUGE, to=(10, 2, 12, 8))   # anse, côté droit
        image.put(ROUGE, to=(2, 7, 14, 15))   # le corps du cadenas
        image.put(FOND, to=(7, 9, 9, 13))     # le trou de la serrure
        _cadenas.append(image)
    return _cadenas[0]


def fenetre_message(fenetre, titre_boite, couleur, texte):
    # Petite fenêtre de fin avec un bouton « Fermer ».
    # PC Fit attend qu'elle soit fermée avant de continuer.
    boite = tk.Toplevel(fenetre)
    boite.title("PC Fit")
    boite.configure(bg=FOND)
    boite.transient(fenetre)
    boite.resizable(False, False)
    tk.Label(
        boite, text=titre_boite, font=("Segoe UI", 13, "bold"),
        fg=couleur, bg=FOND,
    ).pack(padx=25, pady=(20, 10), anchor="w")
    tk.Label(
        boite, text=texte, font=("Segoe UI", 10), fg=TEXTE, bg=FOND,
        justify="left", wraplength=560,
    ).pack(padx=25, anchor="w")
    tk.Button(
        boite, text="Fermer", font=("Segoe UI", 11, "bold"), width=12,
        command=boite.destroy,
    ).pack(pady=20)
    boite.bind("<Return>", lambda e: boite.destroy())
    boite.bind("<Escape>", lambda e: boite.destroy())
    boite.grab_set()  # on ne peut pas cliquer ailleurs tant qu'elle est ouverte
    boite.focus_set()
    fenetre.wait_window(boite)
