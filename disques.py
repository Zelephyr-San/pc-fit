"""Disques : détection, type (SSD, HDD, USB), nom, renommage, formatage
des clés USB, espace libre et optimisation (version 0.8).

La première partie fait le travail. La seconde (« L'écran ») affiche
l'écran « Optimiser les disques » dans la fenêtre de PC Fit.
"""

import base64
import ctypes
import json
import os
import shutil
import string
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, simpledialog, ttk

from outils import (
    FOND, JAUNE, NIVEAUX, ORANGE, ROUGE, TEXTE, VERT,
    case, ecrire_rapport, en_go, en_taille, icone, lancer_commande, message,
    noter_action, titre, zone_defilante,
)

# Ce que PC Fit fait sur chaque type de disque (garde-fou SSD) :
#   SSD     : TRIM seulement (defrag /L), JAMAIS de défragmentation
#   HDD     : défragmentation (defrag /D), disque interne ou externe
#   INCONNU : rangé avec les HDD, mais c'est Windows qui choisit (defrag /O),
#             comme ça un SSD mal reconnu n'est jamais défragmenté
#   USB     : rien du tout, la clé est seulement affichée
ACTIONS = {
    "SSD": ("/L", "TRIM"),
    "HDD": ("/D", "défragmentation"),
    "INCONNU": ("/O", "optimisation choisie par Windows"),
}

# Petit script PowerShell : pour chaque lettre de lecteur, il donne le type
# de support (SSD, HDD...) et le branchement (SATA, NVMe, USB...).
SCRIPT_TYPES = r"""
$ProgressPreference = 'SilentlyContinue'
$physiques = @(Get-PhysicalDisk)
$liste = foreach ($partition in Get-Partition) {
    if ("$($partition.DriveLetter)" -notmatch '^[A-Z]$') { continue }
    $disque = $partition | Get-Disk
    $physique = $physiques |
        Where-Object { "$($_.DeviceId)" -eq "$($disque.Number)" } |
        Select-Object -First 1
    [pscustomobject]@{
        Lettre      = "$($partition.DriveLetter)"
        Support     = "$($physique.MediaType)"
        Branchement = "$($disque.BusType)"
    }
}
ConvertTo-Json -InputObject @($liste)
"""

# Selon la version de Windows, PowerShell donne soit le mot, soit un numéro
SUPPORTS = {"SSD": "SSD", "SCM": "SSD", "4": "SSD", "5": "SSD", "HDD": "HDD", "3": "HDD"}
BRANCHEMENTS_USB = ("USB", "7")


def types_disques():
    # Renvoie {lettre: "SSD" / "HDD" / "USB" / "INCONNU"} grâce à PowerShell.
    # Si PowerShell ne répond pas, renvoie {} : tous les disques deviennent
    # alors « INCONNU » et Windows choisit lui-même (aucun risque pour un SSD).
    script = base64.b64encode(SCRIPT_TYPES.encode("utf-16-le")).decode("ascii")
    try:
        code, sortie = lancer_commande(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-EncodedCommand", script]
        )
        # On ne garde que la partie JSON, entre le premier [ et le dernier ]
        debut, fin = sortie.find("["), sortie.rfind("]")
        donnees = json.loads(sortie[debut:fin + 1])
    except Exception:
        return {}

    if isinstance(donnees, dict):
        donnees = [donnees]
    types = {}
    for disque in donnees:
        lettre = str(disque.get("Lettre", "")).strip().upper()
        support = SUPPORTS.get(str(disque.get("Support", "")).strip().upper())
        branchement = str(disque.get("Branchement", "")).strip().upper()
        if support:
            types[lettre] = support
        elif branchement in BRANCHEMENTS_USB:
            types[lettre] = "USB"
        else:
            types[lettre] = "INCONNU"
    return types


def type_disque(lettre, types):
    # Une clé USB (lecteur amovible pour Windows) est toujours « USB »
    if ctypes.windll.kernel32.GetDriveTypeW(f"{lettre}:\\") == 2:
        return "USB"
    return types.get(lettre, "INCONNU")


def disques_detectes():
    # Renvoie la liste (lettre, taille totale, espace libre, type) des disques.
    # Le type vaut "SSD", "HDD", "USB" ou "INCONNU".
    # Les lecteurs CD et les lecteurs réseau sont ignorés.
    types = types_disques()
    disques = []
    for lettre in string.ascii_uppercase:
        racine = f"{lettre}:\\"
        # 2 = amovible (clé USB), 3 = disque fixe
        if ctypes.windll.kernel32.GetDriveTypeW(racine) not in (2, 3):
            continue
        try:
            total, utilise, libre = shutil.disk_usage(racine)
        except OSError:
            continue  # par exemple un lecteur de cartes sans carte
        if total == 0:
            continue
        disques.append((lettre, total, libre, type_disque(lettre, types)))
    return disques


def est_masque(total):
    # Les tout petits volumes (moins d'un demi-Go, affichés « 0 Go sur 0 Go »)
    # sont créés par Windows ou par un outil comme Rufus : on les cache.
    return total < 1024**3 / 2


def nom_volume(lettre):
    # Renvoie le nom du disque tel qu'il est dans Windows (ex. « Windows »),
    # ou "" si le disque n'a pas de nom
    tampon = ctypes.create_unicode_buffer(261)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(
        f"{lettre}:\\", tampon, 261, None, None, None, None, 0
    )
    return tampon.value.strip() if ok else ""


def nom_disque(lettre):
    # Renvoie « Disque C: (Windows) », ou « Disque C: » si le disque n'a pas de nom
    nom = nom_volume(lettre)
    return f"Disque {lettre}: ({nom})" if nom else f"Disque {lettre}:"


def renommer_disque(lettre, nouveau_nom):
    # Change le nom du disque dans Windows. Renvoie (réussi, message).
    nouveau_nom = nouveau_nom.strip()
    if len(nouveau_nom) > 32:
        return False, "Le nom est trop long : 32 caractères au maximum."
    ok = ctypes.windll.kernel32.SetVolumeLabelW(f"{lettre}:\\", nouveau_nom)
    if ok:
        return True, f"Le disque {lettre}: s'appelle maintenant « {nouveau_nom} »."
    # Erreur 123 : un caractère n'est pas accepté (souvent sur les clés USB)
    erreur = ctypes.GetLastError()
    return False, (
        f"Windows a refusé ce nom (erreur {erreur}). Essayez un nom plus "
        "court, sans caractères spéciaux."
    )


def formater_cle(lettre, fenetre):
    # Ouvre la fenêtre de formatage de Windows pour une clé USB.
    # PC Fit ne formate rien lui-même : c'est Windows qui le fait, après
    # que l'utilisateur a cliqué sur « Démarrer » dans sa fenêtre.
    # fenetre : numéro de la fenêtre PC Fit (pour que Windows s'ouvre devant).
    # Renvoie (fait, message).

    # Garde-fou : on revérifie que c'est bien une clé USB au moment du clic
    if type_disque(lettre, types_disques()) != "USB":
        return False, f"Le disque {lettre}: n'est pas une clé USB : formatage refusé."
    if lettre.upper() == disque_windows():
        return False, "Le disque de Windows ne peut jamais être formaté."

    numero = ord(lettre.upper()) - ord("A")  # A = 0, B = 1, C = 2...
    formater = ctypes.windll.shell32.SHFormatDrive
    formater.restype = ctypes.c_uint32
    resultat = formater(fenetre, numero, 0xFFFF, 0)
    if resultat == 0xFFFFFFFE:
        return False, "Formatage annulé."
    if resultat in (0xFFFFFFFF, 0xFFFFFFFD):
        return False, (
            "Le formatage n'a pas pu se faire. Fermez les fichiers ouverts "
            "sur la clé, puis réessayez."
        )
    return True, f"La clé {lettre}: a été formatée."


def disque_windows():
    # Renvoie la lettre du disque où Windows est installé (souvent "C")
    return os.environ.get("SystemDrive", "C:")[0].upper()


def niveau_espace(total, libre, lettre=None):
    # Renvoie (niveau, message) selon l'espace libre du disque.
    # Le niveau est "vert", "orange" ou "rouge" : c'est l'interface
    # qui choisit les couleurs correspondantes.
    # Le message parle de Windows seulement pour le disque de Windows.
    # Le seuil fixe de 20 Go ne compte que pour le disque de Windows (il en a
    # besoin pour ses mises à jour). Les autres disques, et les clés USB,
    # sont jugés seulement en pourcentage, donc selon leur taille.
    pourcent = libre / total * 100
    libre_go = libre / 1024**3
    windows = lettre is not None and lettre.upper() == disque_windows()
    trop_peu = windows and libre_go < 20

    if pourcent < 15 or trop_peu:
        if windows:
            return (
                "rouge",
                "Danger : disque presque plein, Windows ne peut plus "
                "bien fonctionner. Libérez de la place.",
            )
        if pourcent < 2:
            return "rouge", "Disque plein : il n'y a presque plus de place."
        return "rouge", "Disque presque plein : pensez à faire de la place."
    if pourcent < 30:
        if windows:
            return (
                "orange",
                "Attention : l'espace libre devient juste, "
                "l'ordinateur peut ralentir.",
            )
        return "orange", "Attention : l'espace libre devient juste."
    return "vert", "Tout va bien : il reste beaucoup de place."


def optimiser_disques(lettres, avant=None, apres=None):
    # Optimise les disques choisis, un par un, et écrit le rapport.
    # avant(lettre, nom) est appelé avant chaque disque,
    # apres(lettre, nom, code, action) juste après.
    # Renvoie (message de fin, chemin du rapport).

    # Garde-fou : on revérifie le type de chaque disque juste avant d'agir,
    # sans faire confiance à ce que l'écran a affiché.
    types = types_disques()

    lignes = [f"Optimisation des disques - {datetime.now():%d/%m/%Y %H:%M}\n"]
    echecs = 0
    for lettre in lettres:
        nom = nom_disque(lettre)
        genre = type_disque(lettre, types)
        if avant:
            avant(lettre, nom)

        if genre not in ACTIONS:
            # Clé USB : on n'y touche pas
            code, action, sortie = 0, "aucune action (clé USB)", ""
        else:
            option, action = ACTIONS[genre]
            try:
                code, sortie = lancer_commande(["defrag", f"{lettre}:", option])
            except Exception as erreur:
                code, sortie = -1, str(erreur)

        if code != 0:
            echecs += 1
        if apres:
            apres(lettre, nom, code, action)
        lignes.append(f"{nom} - {genre} - {action} - code {code}\n{sortie}\n")

    message = "Optimisation terminée."
    if echecs:
        message += f"\n{echecs} disque(s) n'ont pas pu être optimisé(s)."
    lignes.insert(1, message + "\n")
    return message, ecrire_rapport("Defrag", "\n".join(lignes))



# =====================================================================
# L'écran « Optimiser les disques »
# =====================================================================

# Les trois colonnes de l'écran : (type, titre, explication)
COLONNES = [
    ("SSD", "SSD", "TRIM seulement, jamais de défragmentation."),
    ("HDD", "HDD (disques durs)", "Défragmentation, disques internes ou externes."),
    ("USB", "Clés USB", "Affichées seulement, aucune optimisation."),
]

# Afficher aussi les disques masqués ? (retenu tant que PC Fit est ouvert)
_voir_masques = False


def icone_crayon(parent, action):
    # Crayon dans un carré : renommer
    traits = [
        # le carré, ouvert en haut à droite pour laisser passer le crayon
        ((11, 3, 3, 3, 3, 17, 17, 17, 17, 9), 2),
        ((8, 12, 17, 3), 3),  # le crayon, en diagonale
        ((6, 14, 7, 13), 2),  # la pointe du crayon
    ]
    return icone(parent, traits, action, VERT)


def icone_poubelle(parent, action):
    # Poubelle avec une croix : formater (rouge au survol, c'est sérieux)
    traits = [
        ((3, 5, 17, 5), 2),                  # le couvercle
        ((8, 5, 8, 3, 12, 3, 12, 5), 2),     # la poignée
        ((5, 5, 6, 17, 14, 17, 15, 5), 2),   # la poubelle
        ((8, 9, 12, 13), 2),                 # la croix
        ((12, 9, 8, 13), 2),
    ]
    return icone(parent, traits, action, ROUGE)


def ecran(app):
    # La détection prend une ou deux secondes : on prévient l'utilisateur
    app.etat.config(text="Recherche des disques...")
    app.fenetre.update_idletasks()
    liste = disques_detectes()
    app.etat.config(text="Prêt")

    app.vider_zone()
    app.bouton_retour()

    if not liste:
        message(app.zone, "Aucun disque détecté.")
        return

    masques = [d for d in liste if est_masque(d[1])]
    if not _voir_masques:
        liste = [d for d in liste if not est_masque(d[1])]

    titre(app.zone, "Quels disques optimiser ?")
    interieur = zone_defilante(app.zone)

    # Une colonne par type de disque, côte à côte
    colonnes = {}
    for numero, (cle, nom_colonne, explication) in enumerate(COLONNES):
        colonne = tk.Frame(interieur, bg=FOND)
        colonne.grid(row=0, column=numero, sticky="n", padx=15)
        tk.Label(
            colonne, text=nom_colonne, font=("Segoe UI", 13, "bold"),
            fg=VERT, bg=FOND,
        ).pack(anchor="w")
        tk.Label(
            colonne, text=explication, font=("Segoe UI", 9, "italic"),
            fg=TEXTE, bg=FOND, wraplength=360, justify="left",
        ).pack(anchor="w", pady=(0, 6))
        colonnes[cle] = colonne

    choix = {}
    remplies = set()
    for lettre, total, libre, genre in liste:
        # Un disque non reconnu va dans la colonne HDD
        cle = "HDD" if genre == "INCONNU" else genre
        remplies.add(cle)
        bloc_disque(app, colonnes[cle], lettre, total, libre, genre, choix)

    # Une colonne vide affiche « Aucun disque »
    for cle, colonne in colonnes.items():
        if cle not in remplies:
            tk.Label(
                colonne, text="Aucun disque", font=("Segoe UI", 10),
                fg=TEXTE, bg=FOND,
            ).pack(anchor="w", pady=8)

    def lancer():
        selection = [l for l, v in choix.items() if v.get()]
        if not selection:
            messagebox.showwarning("PC Fit", "Cochez au moins un disque.")
            return
        optimiser(app, selection)

    boutons = tk.Frame(app.zone, bg=FOND)
    boutons.pack(pady=12)
    tk.Button(
        boutons, text="Lancer l'optimisation",
        font=("Segoe UI", 12, "bold"), command=lancer,
    ).pack(side="left", padx=10)
    if masques:
        # Bouton pour montrer ou cacher les petits volumes de Windows
        texte = (
            "Cacher les disques masqués" if _voir_masques
            else f"Afficher les disques masqués ({len(masques)})"
        )
        tk.Button(
            boutons, text=texte, font=("Segoe UI", 10),
            command=lambda: basculer_masques(app),
        ).pack(side="left", padx=10)


def basculer_masques(app):
    global _voir_masques
    _voir_masques = not _voir_masques
    ecran(app)


def bloc_disque(app, colonne, lettre, total, libre, genre, choix):
    # Un disque dans sa colonne : nom, crayon (et poubelle pour une clé USB),
    # barre d'espace et message
    masque = est_masque(total)
    niveau, texte_niveau = niveau_espace(total, libre, lettre)
    # Les petits volumes en Mo, pour ne pas afficher « 0 Go sur 0 Go »
    taille = en_taille if masque else en_go

    bloc = tk.Frame(colonne, bg=FOND)
    bloc.pack(anchor="w", pady=8, fill="x")
    texte = f"{nom_disque(lettre)}\n{taille(libre)} libres sur {taille(total)}"

    # Ligne du haut : nom du disque, puis le crayon pour le renommer
    ligne = tk.Frame(bloc, bg=FOND)
    ligne.pack(anchor="w")
    if genre == "USB":
        # Pas de case à cocher : on n'optimise pas les clés USB
        tk.Label(
            ligne, text=texte, font=("Segoe UI", 11, "bold"),
            fg=TEXTE, bg=FOND, justify="left",
        ).pack(side="left", padx=(25, 0))
    else:
        # Un disque masqué n'est pas coché d'office
        variable = tk.BooleanVar(value=not masque)
        choix[lettre] = variable
        case(
            ligne, texte, variable, police=("Segoe UI", 11, "bold"),
        ).pack(side="left")
    icone_crayon(
        ligne, lambda: renommer(app, lettre)
    ).pack(side="left", anchor="n", padx=8, pady=4)
    if genre == "USB":
        # Formater : seulement pour les clés USB
        icone_poubelle(
            ligne, lambda: formater(app, lettre)
        ).pack(side="left", anchor="n", pady=4)

    remarques = []
    if masque:
        remarques.append("Petit volume créé par Windows ou un outil : "
                         "normalement masqué.")
    if genre == "INCONNU":
        remarques.append("Type non reconnu : Windows choisira lui-même "
                         "le bon traitement.")
    for remarque in remarques:
        tk.Label(
            bloc, text=remarque, font=("Segoe UI", 9), fg=ORANGE, bg=FOND,
            wraplength=340, justify="left",
        ).pack(anchor="w", padx=25)

    # La barre montre l'espace UTILISÉ : plus elle est pleine,
    # plus le disque est proche de la saturation
    ttk.Progressbar(
        bloc, length=320, maximum=100, value=(total - libre) / total * 100,
        style=f"{niveau}.Horizontal.TProgressbar",
    ).pack(anchor="w", padx=25, pady=(3, 2))
    tk.Label(
        bloc, text=texte_niveau, font=("Segoe UI", 9),
        fg=NIVEAUX[niveau], bg=FOND, wraplength=340, justify="left",
    ).pack(anchor="w", padx=25)


def renommer(app, lettre):
    noter_action(f"Renommer le disque {lettre}:")
    nouveau = simpledialog.askstring(
        "PC Fit",
        f"Nouveau nom pour le disque {lettre}: ?",
        initialvalue=nom_volume(lettre),
        parent=app.fenetre,
    )
    if nouveau is None:
        return  # l'utilisateur a cliqué sur Annuler
    reussi, texte = renommer_disque(lettre, nouveau)
    if reussi:
        ecran(app)  # on réaffiche l'écran avec le nouveau nom
        app.etat.config(text=texte)
    else:
        messagebox.showwarning("PC Fit", texte)


def formater(app, lettre):
    noter_action(f"Formater la clé {lettre}:")
    if not messagebox.askyesno(
        "PC Fit",
        f"Formater {nom_disque(lettre)} ?\n\n"
        "Tout ce qu'il y a sur cette clé USB sera effacé définitivement.\n"
        "La fenêtre de formatage de Windows va s'ouvrir : cliquez sur "
        "« Démarrer » pour confirmer, ou sur « Fermer » pour annuler.",
        icon="warning",
    ):
        return
    # Numéro de la fenêtre PC Fit pour Windows
    fenetre = ctypes.windll.user32.GetParent(app.fenetre.winfo_id())
    fait, texte = formater_cle(lettre, fenetre)
    ecran(app)  # on réaffiche l'écran (nom et espace à jour)
    app.etat.config(text=texte)
    if not fait and texte != "Formatage annulé.":
        messagebox.showwarning("PC Fit", texte)


def optimiser(app, lettres):
    # Lance l'optimisation et affiche la checklist des disques
    noms = {lettre: nom_disque(lettre) for lettre in lettres}

    def preparer():
        app.creer_checklist(
            "Progression des disques",
            [(lettre, f"{noms[lettre]} : en attente") for lettre in lettres],
        )

    def avant(lettre, nom):
        app.changer_ligne(lettre, f"▶  {nom} : en cours...", JAUNE)

    def apres(lettre, nom, code, action):
        if code == 0:
            app.changer_ligne(lettre, f"✔  {nom} : terminé ({action})", VERT)
        else:
            app.changer_ligne(lettre, f"✖  {nom} : échec (code {code})", ROUGE)

    app.en_arriere_plan(
        "Optimisation des disques en cours...", True, "disques",
        lambda: optimiser_disques(lettres, avant, apres),
        preparer,
    )


# ----------------------------------------------------------------------
# NOTE DE version 0.6
# --------------------------------------------------------------------------
