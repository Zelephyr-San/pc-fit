"""PC Fit by Zéléphyr - menu principal (version 0.9.16).

Ce fichier ne contient que la fenêtre, le menu et les raccourcis vers les
fonctions. Chaque fichier gère son propre écran :

    outils.py   droits administrateur, rapports, commandes,
                couleurs et petits éléments communs à tous les écrans
    noyau.py    analyse et réparation du système (et son écran)
    disques.py  disques (SSD, HDD, USB), nom, espace libre, optimisation
                (et son écran)
    maj.py      mises à jour des logiciels (et son écran)
    logiciels.py  logiciels installés, rangés par disque (et son écran)
    cache.py    nettoyage des caches (et son écran)
    health.py   santé du PC (processeur, RAM, carte graphique, carte mère, disques)
                (et son écran, avec Mon matériel et les check-ups)
    express.py    maintenance rapide : toutes les tâches d'entretien
                  l'une après l'autre, et le rapport général (et son écran)
    switching.py  allumer/éteindre les périphériques, réglages de confidentialité
                  (et son écran)
    settings.py   paramètres : fonctions du menu, historique des actions,
                  rapports, versions et vérification des fichiers (et son écran)
    phrases.py  phrases rassurantes affichées pendant les actions
"""

import math
import random
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import cache
import disques
import express
import health
import logiciels
import maj
import noyau
import outils
import settings
import switching
from outils import FOND, GRIS, TEXTE, VERT
from phrases import PHRASES

# Version de PC Fit affichée en haut à gauche du menu.
# À changer ici, et seulement ici, à chaque nouvelle version de PC Fit.
VERSION_PC_FIT = "0.9"


class PCFit:
    def __init__(self):
        self.fenetre = tk.Tk()
        outils.appliquer_style()
        self.fenetre.title("PC Fit by Zéléphyr")
        self.fenetre.geometry("1280x720")
        self.fenetre.configure(bg=FOND)
        self.occupe = False
        self.phrases = []
        self.id_phrase = None
        self.etiquettes = {}
        self.version_pc_fit = VERSION_PC_FIT
        # Phrase de bienvenue : une nouvelle à chaque lancement
        self.bienvenue = random.choice(PHRASES["bienvenue"])
        # L'écran Santé garde ses mesures en cours : il faut pouvoir les
        # arrêter quand on change d'écran ou qu'on ferme PC Fit
        self.sante = health.EcranSante(self)

        self.construire_entete()
        self.zone = tk.Frame(self.fenetre, bg=FOND)
        self.zone.pack(fill="both", expand=True)
        self.construire_bas()
        self.suivre_les_clics()
        outils.noter_action("Ouverture de PC Fit", avec_ecran=False)
        self.afficher_menu()
        # Si une maintenance rapide a eu lieu, son rapport général s'ouvre
        # dans une fenêtre à part, une fois le menu affiché
        self.fenetre.after(800, lambda: express.rapport_au_lancement(self))
        # En fermant la fenêtre, on arrête aussi les mesures en temps réel
        self.fenetre.protocol("WM_DELETE_WINDOW", self.quitter)

    def quitter(self):
        outils.noter_action("Fermeture de PC Fit", avec_ecran=False)
        self.sante.arreter_sante()
        self.fenetre.destroy()

    # ----- éléments fixes -----

    def construire_entete(self):
        entete = tk.Frame(self.fenetre, bg=FOND)
        entete.pack(pady=15)
        tk.Label(
            entete, text="PC Fit", font=("Segoe UI", 32, "bold"),
            fg=VERT, bg=FOND,
        ).pack(side="left")
        tk.Label(
            entete, text=" by Zéléphyr", font=("Segoe UI", 12),
            fg=TEXTE, bg=FOND,
        ).pack(side="left", anchor="s", pady=8)

        # Version de PC Fit, dans le coin en haut à gauche
        tk.Label(
            self.fenetre, text=f"v{VERSION_PC_FIT}", font=("Segoe UI", 10),
            fg=GRIS, bg=FOND,
        ).place(x=20, y=20, anchor="nw")

        # Bouton Paramètres : un engrenage dans le coin en haut à droite.
        # Il est posé par-dessus la fenêtre, donc il reste visible sur
        # tous les écrans.
        engrenage = self.icone_engrenage(self.fenetre, self.ouvrir_parametres)
        engrenage.place(relx=1.0, x=-20, y=20, anchor="ne")

    def construire_bas(self):
        bas = tk.Frame(self.fenetre, bg=FOND)
        bas.pack(side="bottom", fill="x", pady=15)
        self.etat = tk.Label(
            bas, text="Prêt", font=("Segoe UI", 11), fg=TEXTE, bg=FOND
        )
        self.etat.pack()
        self.barre = ttk.Progressbar(
            bas, length=500, mode="determinate", maximum=100
        )
        self.barre.pack(pady=5)
        self.phrase = tk.Label(
            bas, text="", font=("Segoe UI", 11, "italic"),
            fg=VERT, bg=FOND, wraplength=600,
            height=2, justify="center",
        )
        self.phrase.pack(pady=(5, 20))

    # ----- petits éléments réutilisés par les écrans -----

    def vider_zone(self):
        self.sante.arreter_sante()
        for element in self.zone.winfo_children():
            element.destroy()

    def bouton_retour(self):
        tk.Button(
            self.zone, text="← Retour", font=("Segoe UI", 11),
            command=self.afficher_menu,
        ).pack(anchor="w", padx=15)

    def creer_checklist(self, titre, elements):
        # elements : liste de (clé, texte de départ). Une ligne par élément.
        tk.Label(
            self.zone, text=titre,
            font=("Segoe UI", 13, "bold"), fg=TEXTE, bg=FOND,
        ).pack(pady=(25, 10))
        self.etiquettes = {}
        for cle, texte in elements:
            etiquette = tk.Label(
                self.zone, text=f"○  {texte}",
                font=("Segoe UI", 12), fg=TEXTE, bg=FOND,
            )
            etiquette.pack(anchor="w", padx=60, pady=4)
            self.etiquettes[cle] = etiquette

    def changer_ligne(self, cle, texte, couleur):
        # Peut être appelée depuis le travail en arrière-plan
        self.fenetre.after(
            0, lambda: self.etiquettes[cle].config(text=texte, fg=couleur)
        )

    # ----- barre, phrases, état -----

    def demarrer(self, message, indeterminee, theme):
        self.occupe = True
        self.etat.config(text=message)
        if indeterminee:
            self.barre.config(mode="indeterminate")
            self.barre.start(12)
        else:
            self.barre.config(mode="determinate")
            self.barre["value"] = 0
        self.phrases = PHRASES[theme][:]
        random.shuffle(self.phrases)
        self.rotation_phrases()

    def rotation_phrases(self):
        if not self.occupe:
            return
        if not self.phrases:
            return
        self.phrase.config(text=self.phrases[0])
        self.phrases.append(self.phrases.pop(0))
        self.id_phrase = self.fenetre.after(6000, self.rotation_phrases)

    def arreter(self):
        self.occupe = False
        self.barre.stop()
        self.barre.config(mode="determinate", value=0)
        self.phrase.config(text="")
        if self.id_phrase:
            self.fenetre.after_cancel(self.id_phrase)
            self.id_phrase = None

    def progression(self, valeur):
        self.fenetre.after(0, lambda: self.barre.config(value=valeur))

    def fin(self, message, chemin):
        self.arreter()
        self.barre.config(value=100)
        self.etat.config(text=message.split("\n")[0])
        messagebox.showinfo("PC Fit", f"{message}\n\nRapport :\n{chemin}")
        self.afficher_menu()

    def en_arriere_plan(self, message, indeterminee, theme, travail, preparer=None,
                        a_la_fin=None):
        # Affiche la barre et les phrases, puis lance travail() à part pour que
        # la fenêtre ne se fige pas. travail() renvoie (message de fin, rapport).
        # preparer() peut dessiner des éléments dans la zone avant le départ.
        # a_la_fin(résultat) remplace le message de fin habituel : travail()
        # peut alors renvoyer ce qu'il veut.
        self.vider_zone()
        self.demarrer(message, indeterminee, theme)
        if preparer:
            preparer()

        def tache():
            try:
                resultat = travail()
                if a_la_fin:
                    self.fenetre.after(0, lambda: a_la_fin(resultat))
                    return
                texte, chemin = resultat
            except Exception as erreur:
                chemin = outils.ecrire_rapport("Erreur", f"Erreur : {erreur}\n")
                texte = "Une erreur est survenue."
            self.fenetre.after(0, lambda: self.fin(texte, chemin))

        threading.Thread(target=tache, daemon=True).start()

    # ----- historique : chaque clic est noté -----

    def suivre_les_clics(self):
        # Au lieu d'ajouter une ligne dans chaque écran, PC Fit écoute tous
        # les boutons, toutes les cases et tous les onglets de la fenêtre.
        # « add="+" » : on ajoute notre écoute sans enlever le fonctionnement
        # normal du bouton.
        self.fenetre.bind_class("Button", "<ButtonPress-1>",
                                self.noter_bouton, add="+")
        # Les cases : au relâchement du clic, quand la case a déjà changé
        self.fenetre.bind_class("Checkbutton", "<ButtonRelease-1>",
                                self.noter_case, add="+")
        self.fenetre.bind_class("TNotebook", "<ButtonPress-1>",
                                self.noter_onglet, add="+")

    def noter_bouton(self, evenement):
        try:
            bouton = evenement.widget
            if str(bouton.cget("state")) == "disabled":
                return
            texte = bouton.cget("text").replace("←", "").strip()
        except tk.TclError:
            return
        # « Fermer » d'une petite fenêtre de message : rien d'intéressant
        if texte and texte != "Fermer":
            outils.noter_action(texte.replace("\n", " "))

    def noter_case(self, evenement):
        try:
            case = evenement.widget
            if str(case.cget("state")) == "disabled":
                return
            valeur = case.getvar(case.cget("variable"))
            oui = case.cget("onvalue")
            # Une case BooleanVar vaut True, une case IntVar vaut 1 : on
            # compare comme du texte, ou comme un oui/non
            cochee = str(valeur) == str(oui) or (
                isinstance(valeur, bool) and valeur == case.tk.getboolean(oui)
            )
            texte = case.cget("text").strip()
        except tk.TclError:
            return
        # La case vient de changer : cochée = l'utilisateur l'a cochée
        outils.noter_action(f"{'Coche' if cochee else 'Décoche'} « {texte} »")

    def noter_onglet(self, evenement):
        carnet = evenement.widget
        try:
            numero = carnet.index(f"@{evenement.x},{evenement.y}")
            texte = carnet.tab(numero, "text").strip()
        except tk.TclError:
            return  # clic à côté des onglets
        outils.noter_action(f"Onglet « {texte} »")

    # ----- menu -----

    def raccourcis(self):
        # Une fonction du menu : clé (utilisée par les Paramètres) -> ce que
        # fait le bouton. Les noms des boutons sont dans settings.FONCTIONS.
        return {
            "express": lambda: express.ecran(self),
            "noyau": lambda: noyau.ecran(self),
            "disques": lambda: disques.ecran(self),
            "maj": lambda: maj.ecran(self),
            "cache": lambda: cache.ecran(self),
            "sante": self.sante.ecran_sante,
            "logiciels": lambda: logiciels.ecran(self),
            "switching": lambda: switching.EcranSwitching(self).ecran_switching(),
        }

    def ouvrir(self, nom, fonction):
        # Retient l'écran ouvert, pour l'historique, puis l'ouvre
        outils.changer_ecran(nom)
        fonction()

    def afficher_menu(self):
        if self.occupe:
            return
        self.vider_zone()
        outils.changer_ecran("Menu principal")
        tk.Label(
            self.zone, text=self.bienvenue, font=("Segoe UI", 15, "italic"),
            fg=VERT, bg=FOND,
        ).pack(pady=(0, 12))

        # Seulement les fonctions laissées actives dans les Paramètres
        raccourcis = self.raccourcis()
        actives = [(nom, raccourcis[cle]) for cle, nom in settings.FONCTIONS
                   if settings.fonction_active(cle)]
        if not actives:
            # Sécurité : si tout a été désactivé, on remet tout
            actives = [(nom, raccourcis[cle]) for cle, nom in settings.FONCTIONS]

        # Deux colonnes qui se complètent, sans trou : la première prend
        # la moitié (arrondie au-dessus), la seconde le reste.
        # 8 boutons -> 4 + 4, 7 -> 4 + 3, 1 -> un seul bouton centré.
        moitie = (len(actives) + 1) // 2
        menu = tk.Frame(self.zone, bg=FOND)
        menu.pack()
        for numero, (nom, fonction) in enumerate(actives):
            tk.Button(
                menu, text=nom, font=("Segoe UI", 13), width=30, height=2,
                command=lambda n=nom, f=fonction: self.ouvrir(n, f),
            ).grid(row=numero % moitie, column=numero // moitie,
                   padx=30, pady=5)
        self.etat.config(text="Prêt")

    # ----- paramètres -----

    def ouvrir_parametres(self):
        # Pas pendant une action : on ne quitte pas un écran qui travaille
        if self.occupe:
            return
        outils.noter_action("Paramètres")
        outils.changer_ecran("Paramètres")
        settings.ecran(self)

    # ----- icône du menu -----

    def icone_engrenage(self, parent, action):
        # Engrenage : ouvrir les paramètres (vert au survol).
        # On fait le tour du centre : chaque dent est un petit plateau
        # plus loin du centre (rayon 14), entre les dents on revient
        # au rayon 10. Au milieu, un rond (le trou de l'engrenage).
        centre, dents = 16, 8
        contour = []
        for i in range(dents * 4 + 1):
            # 4 points par dent : bas, haut, haut, bas
            rayon = 14 if i % 4 in (1, 2) else 10
            angle = 2 * math.pi * i / (dents * 4)
            contour += [centre + rayon * math.cos(angle),
                        centre + rayon * math.sin(angle)]
        trou = []
        for i in range(25):
            angle = 2 * math.pi * i / 24
            trou += [centre + 4 * math.cos(angle),
                     centre + 4 * math.sin(angle)]
        traits = [(contour, 2), (trou, 2)]
        return outils.icone(parent, traits, action, VERT, taille=32)

    def lancer(self):
        self.fenetre.mainloop()


if __name__ == "__main__":
    if outils.est_administrateur():
        outils.nettoyer_vieux_rapports(outils.dossier_rapports())
        PCFit().lancer()
    else:
        outils.relancer_en_administrateur()
        sys.exit()
