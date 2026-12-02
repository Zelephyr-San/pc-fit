# PC Fit <sub>by Zéléphyr</sub>

**Un tableau de bord d'entretien Windows en un clic, pensé pour les personnes peu à l'aise avec l'informatique.**

> ⚠️ Version bêta 0.9 : PC Fit fonctionne, mais il est encore en développement.

## Ce que fait PC Fit

**Entretien**
- **Analyser le système** : vérifie et répare les fichiers de Windows (SFC puis DISM).
- **Disques** : repère les SSD, HDD et clés USB, affiche l'espace libre en couleur et optimise chaque disque comme il faut (TRIM pour les SSD, défragmentation pour les HDD).
- **Mises à jour** : met à jour les logiciels avec winget, en choisissant lesquels.
- **Nettoyage des caches** : fichiers temporaires, caches des cartes graphiques, miniatures, corbeille (avec confirmation).
- **Maintenance rapide** : toutes ces tâches l'une après l'autre, avec un rapport général.

**Mon PC**
- **Santé du PC** : processeur, mémoire, carte graphique, carte mère et disques, écrans bleus récents et leur explication, test de la mémoire, check-ups comparés dans le temps.
- **Logiciels installés** : liste par disque, triable, avec désinstallation.
- **Périphériques et confidentialité** : allumer ou éteindre caméra, micro, Wi-Fi, Bluetooth et quelques réglages de confidentialité.

**Paramètres** : choisir les boutons du menu, historique des dernières actions, rapports, vérification des fichiers.

Pendant les actions, de petites phrases rassurantes s'affichent sous la barre de progression.

## Principe

PC Fit n'installe **aucun logiciel ni pilote externe**. Il n'utilise que ce que Windows fournit déjà (PowerShell, winget, SFC, DISM…), plus `nvidia-smi` quand une carte NVIDIA est présente. Il n'envoie rien sur Internet.

## Installer PC Fit

Téléchargez le dernier installateur dans la page **[Releases](https://github.com/Zelephyr-San/pc-fit/releases)**, décompressez le `.zip`, puis lancez `PC_Fit_Beta_..._Setup.exe`.

Windows peut afficher « Windows a protégé votre ordinateur » (SmartScreen), car l'application n'est pas encore signée. Cliquez sur **Informations complémentaires**, puis **Exécuter quand même**.

PC Fit demande les droits administrateur, car l'entretien de Windows en a besoin. Ses rapports et réglages sont rangés dans son propre dossier d'installation.

## Lancer depuis le code source

Il faut Windows 10 ou 11 et Python 3 (développé avec Python 3.15). Aucune bibliothèque à installer : seulement la bibliothèque standard (Tkinter compris).

```
python maintenance.py
```

PC Fit se relance tout seul en administrateur.

## Fabriquer l'exe et l'installateur

Il faut [Inno Setup](https://jrsoftware.org/isinfo.php) (version 6 ou 7). Double-cliquez sur `construire.bat` : il installe PyInstaller, fabrique l'exe dans `dist\`, puis l'installateur dans `Installateur\`.

## Les fichiers

| Fichier | Rôle |
|---|---|
| `maintenance.py` | La fenêtre et le menu principal (point de départ) |
| `outils.py` | Outils communs : couleurs, rapports, commandes, droits administrateur |
| `noyau.py` | Analyse et réparation du système |
| `disques.py` | Disques et optimisation |
| `maj.py` | Mises à jour winget |
| `cache.py` | Nettoyage des caches |
| `logiciels.py` | Logiciels installés |
| `health.py` | Santé du PC, Mon matériel, check-ups |
| `express.py` | Maintenance rapide |
| `switching.py` | Périphériques et confidentialité |
| `settings.py` | Paramètres |
| `phrases.py` | Les petites phrases |
| `pcfit.spec`, `version_pcfit.txt`, `installateur.iss`, `construire.bat` | Fabrication de l'exe et de l'installateur |

## Licence

Code ouvert sous licence [MIT](LICENSE) : vous pouvez l'utiliser, le modifier et le partager librement.

---

## English

**PC Fit** is a one-click Windows maintenance dashboard (Tkinter) for people who are not comfortable with computers: system file repair (SFC/DISM), disk optimisation (TRIM for SSDs, defrag for HDDs), winget updates, cache cleaning, PC health, installed software, and device/privacy switches. It only uses tools built into Windows, installs nothing external and sends nothing online. The interface is in French for now. Run `python maintenance.py` on Windows 10/11 with Python 3, or download the installer from the Releases page. MIT licence.
