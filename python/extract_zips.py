#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import os
import sys
import subprocess
from pathlib import Path
from shutil import which
from zipfile import ZipFile, BadZipFile

def find_sevenzip(cli_path: str | None) -> str | None:
    """
    Trouve l'exécutable 7-Zip à utiliser.
    Priorité :
      1) --sevenzip fourni en CLI
      2) variable d'env SEVENZIP
      3) 7z ou 7z.exe dans le PATH
    """
    candidates = []
    if cli_path:
        candidates.append(cli_path)
    env_path = os.environ.get("SEVENZIP")
    if env_path:
        candidates.append(env_path)
    # which gère l'extension .exe sous Windows
    candidates.extend([which("7z"), which("7z.exe")])

    for p in candidates:
        if p and Path(p).exists():
            return str(Path(p))
    return None

def extract_with_7z(sevenzip: str, zip_path: Path, out_dir: Path) -> bool:
    """
    Extrait via 7-Zip (mode 'x' : conserve l'arborescence interne).
    Retourne True si succès, False sinon.
    """
    try:
        # -y = yes to all; -o<dir> = dossier de sortie
        # Important : ne pas mettre d'espace entre -o et le chemin
        cmd = [sevenzip, "x", str(zip_path), f"-o{out_dir}", "-y"]
        # On masque la sortie standard pour un affichage clean
        completed = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            check=False,
        )
        return completed.returncode == 0
    except Exception:
        return False

def extract_with_zipfile(zip_path: Path, out_dir: Path) -> bool:
    """
    Fallback avec la lib standard si 7z n'est pas dispo.
    """
    try:
        with ZipFile(zip_path, "r") as zf:
            zf.extractall(out_dir)
        return True
    except (BadZipFile, OSError):
        return False

def main():
    parser = argparse.ArgumentParser(
        description="Recherche et extrait récursivement tous les .zip dans un dossier (sortie = même dossier que l'archive)."
    )
    parser.add_argument(
        "directory",
        nargs="?",
        default=".",
        help="Dossier racine à scanner (défaut : dossier courant).",
    )
    parser.add_argument(
        "--sevenzip",
        help='Chemin explicite vers 7z/7z.exe (ex: "C:\\Program Files\\7-Zip\\7z.exe"). '
             "Si omis, on essaie $SEVENZIP puis 7z/7z.exe depuis le PATH.",
    )
    args = parser.parse_args()

    root = Path(args.directory).resolve()
    if not root.exists() or not root.is_dir():
        print(f"[ERREUR] Dossier invalide : {root}", file=sys.stderr)
        sys.exit(1)

    sevenzip_path = find_sevenzip(args.sevenzip)
    if sevenzip_path:
        print(f"Utilisation de 7-Zip : {sevenzip_path}")
    else:
        print("7-Zip introuvable — utilisation du fallback Python (zipfile).")

    print(f"Recherche des fichiers .zip sous : {root}")
    zip_files = list(root.rglob("*.zip"))

    if not zip_files:
        print("Aucune archive .zip trouvée. Terminé.")
        return

    for zp in zip_files:
        # Dossier de sortie = dossier de l'archive
        out_dir = zp.parent
        print(f"Extraction : {zp}")

        ok = False
        if sevenzip_path:
            ok = extract_with_7z(sevenzip_path, zp, out_dir)

        if not ok:
            # fallback ou retry via zipfile
            ok = extract_with_zipfile(zp, out_dir)

        if ok:
            print(f"[OK]   Extrait : {zp}")
        else:
            print(f"[ERREUR] Échec d'extraction : {zp}")

    print("Terminé.")

if __name__ == "__main__":
    main()
