# Surveillance d'une ligne de production en réalité augmentée

Mini-projet du module **Réalité Virtuelle et Réalité Augmentée pour l'Industrie 4.0** — ENSA Béni Mellal.

Application Python qui surveille un **convoyeur ouvert transportant des produits en vrac** : elle détecte les produits qui sortent du trajet, indique **la zone et le bord** d'où vient le problème, compte les produits par couleur, et permet de **commander la ligne par gestes de la main**. Les commandes sont envoyées à un **automate simulé** via **Modbus TCP**.

## Problématique

Sur un convoyeur en vrac (sans ordre, sans espacement, produits côte à côte), un produit peut facilement sortir du trajet. C'est souvent le signe d'un défaut de la ligne ou du produit.

> Comment détecter automatiquement un produit qui sort du trajet et indiquer l'endroit exact à l'opérateur ?

## Fonctionnalités

- Détection des produits de **7 couleurs proches** par segmentation **HSV** (OpenCV)
- **Correction automatique de la luminosité** : détection fiable même quand une ombre passe
- **Suivi** de chaque produit avec un numéro unique, de l'entrée à la sortie
- **Comptage** en fin de ligne par couleur
- Détection des **sorties de trajet** (validées sur 3 images pour éviter les fausses alertes) avec la **zone** (Z1 à Z4) et le **bord** (intérieur / extérieur)
- **Affichage en réalité augmentée** : zones colorées, cercles numérotés, flèches d'alerte, tableau de bord
- **Commande gestuelle** (MediaPipe), traitée dans un thread séparé pour garder le temps réel :
  - main ouverte → MARCHE
  - poing → ARRÊT
  - pincement → remise à zéro des compteurs
- **Automate simulé** (schéma ladder, voyants, journal) relié par **Modbus TCP**, avec :
  - auto-maintien du moteur
  - arrêt d'urgence et défaut moteur prioritaires
  - **bit de vie / chien de garde** : les gestes sont refusés si le PC ne répond plus pendant 2 s

## Architecture

| Fichier | Rôle |
|---|---|
| `convoyeur_simulation.mp4` | Scène simulée : 253 produits, 7 couleurs, virage, changements de lumière, 8 sorties |
| `acquisition.py` | Lecture de la vidéo image par image, saut d'images en cas de retard |
| `detection.py` | Détection des produits par couleur (HSV) et correction de la luminosité |
| `suivi.py` | Trajet virtuel, suivi des produits, comptage et détection des sorties |
| `rendu.py` | Affichage des éléments de réalité augmentée et du tableau de bord |
| `interaction.py` | Reconnaissance des gestes de la main (MediaPipe) dans un thread |
| `communication_api.py` | Envoi des commandes et du bit de vie à l'automate |
| `modbus_simple.py` | Protocole Modbus TCP (client et serveur) |
| `automate_simule.py` | Automate simulé : ladder, voyants, journal |
| `main.py` | Programme principal qui relie tous les modules en temps réel |

## Installation

Python 3.10 ou plus récent est nécessaire.

```bash
pip install -r requirements.txt
```

Le modèle `hand_landmarker.task` est fourni. S'il manque, il est téléchargé automatiquement au premier lancement.

## Lancement

Ouvrir **deux terminaux** dans le dossier du projet :

```bash
# Terminal 1 : l'automate
python automate_simule.py

# Terminal 2 : la surveillance du convoyeur
python main.py
```

Sans automate, `main.py` fonctionne aussi, en mode local.

## Touches

**Fenêtre de la simulation (`main.py`)**

| Touche | Action |
|---|---|
| `m` | Marche |
| `a` | Arrêt |
| `r` | Remise à zéro des compteurs |
| `c` | Activer / désactiver la correction de luminosité |
| `v` | Afficher le masque de détection |
| `s` | Capture d'écran |
| `q` | Quitter |

**Fenêtre de l'automate (`automate_simule.py`)**

| Touche | Action |
|---|---|
| `b` | Bouton marche |
| `n` | Bouton arrêt |
| `u` | Arrêt d'urgence (appuyer / relâcher) |
| `d` | Défaut moteur (activer / effacer) |
| `q` | Quitter |

## Résultats

Sur la vidéo de simulation :

- **8 / 8** sorties de trajet détectées et localisées
- **0** produit perdu avec la correction de luminosité
- **7** couleurs proches comptées sans confusion

## Technologies

Python · OpenCV · MediaPipe · NumPy · Modbus TCP

## Auteur

**Doha Erraihani** — Filière Transformation Digitale et Industrielle, ENSA Béni Mellal
