# -*- mode: python ; coding: utf-8 -*-
# PC Fit by Zéléphyr - recette de l'exe pour PyInstaller (version 0.1)
#
# Ne se lance pas tout seul : c'est construire.bat qui l'utilise.
# Résultat : dist\PC Fit\PC Fit.exe (+ son dossier _internal).

import glob

# Une copie des fichiers .py va dans _internal\sources : Paramètres y lit
# les versions et y fait la vérification des fichiers.
sources = [(fichier, "sources") for fichier in sorted(glob.glob("*.py"))]

a = Analysis(
    ["maintenance.py"],
    pathex=["."],
    datas=sources,
    hiddenimports=[],
    excludes=[],
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PC Fit",
    console=False,             # pas de fenêtre noire
    uac_admin=True,            # Windows demande les droits administrateur au lancement
    version="version_pcfit.txt",
    icon=None,                 # à remplacer par le logo plus tard (icon="logo.ico")
    upx=False,                 # UPX fait souvent réagir les antivirus
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="PC Fit",
    upx=False,
)
