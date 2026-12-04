"""
Module DÉTECTION : trouver les produits de 7 couleurs dans l'image, même si la lumière change.
Certaines couleurs sont volontairement proches (rouge / orange / jaune, bleu ciel / bleu) :
seule la TEINTE H permet de les séparer.

Étapes pour chaque image :
  1) BGR -> HSV : la couleur est dans un seul canal (H = teinte), séparée de la luminosité (V).
  2) CORRECTION DE LUMINOSITÉ sur le canal V : on ramène la luminosité moyenne de l'image à
     une valeur fixe (comme l'exposition automatique d'un appareil photo). Une scène sombre est
     éclaircie, une scène trop claire est assombrie -> les couleurs restent détectables.
     La teinte H n'est jamais modifiée : on ne change pas la couleur, seulement la lumière.
  3) Pour chaque couleur : masque (pixels dans l'intervalle HSV) -> nettoyage -> contours.
Chaque contour assez grand = un produit, avec son centre (x, y) et sa couleur.
"""
import cv2
import numpy as np

AIRE_MIN = 150              # taches plus petites = bruit (un produit fait environ 450 pixels)

# Intervalles HSV (H : 0-179, S et V : 0-255). Le rouge est aux 2 bouts de l'échelle -> 2 intervalles.
# S >= 90 : élimine le fond et la bande (gris/blanc = peu saturés)
# V >= 80 : élimine les bords noirs du convoyeur et les zones trop sombres
# Couleur d'affichage de chaque type de produit dans le tableau de bord (BGR)
COULEURS_AFFICHAGE = {"rouge": (40, 40, 225), "orange": (0, 120, 255), "jaune": (20, 210, 240),
                      "vert": (60, 180, 40), "bleu_ciel": (230, 180, 30), "bleu": (200, 90, 20),
                      "violet": (170, 50, 140)}

#   teintes des produits :  rouge 0 | orange 14 | jaune 26 | vert 64 | bleu ciel 97 | bleu 108 | violet 143
#   les limites sont placées au MILIEU entre deux couleurs voisines
COULEURS = {
    "rouge":     [((0, 90, 80), (6, 255, 255)), ((172, 90, 80), (179, 255, 255))],
    "orange":    [((10, 90, 80), (21, 255, 255))],
    "jaune":     [((22, 90, 80), (34, 255, 255))],
    "vert":      [((45, 90, 80), (80, 255, 255))],
    "bleu_ciel": [((88, 90, 80), (102, 255, 255))],
    "bleu":      [((103, 90, 80), (125, 255, 255))],
    "violet":    [((135, 90, 80), (160, 255, 255))],
}

LUMINOSITE_CIBLE = 150     # luminosité moyenne visée après correction (0-255)


def preparer_hsv(image, correction=True):
    """Image BGR -> HSV, avec correction de la luminosité si demandé."""
    hsv = cv2.cvtColor(cv2.GaussianBlur(image, (5, 5), 0), cv2.COLOR_BGR2HSV)
    if correction:
        h, s, v = cv2.split(hsv)
        gain = LUMINOSITE_CIBLE / max(float(v.mean()), 1.0)   # > 1 si sombre, < 1 si trop clair
        v = np.clip(v.astype(np.float32) * gain, 0, 255).astype(np.uint8)
        hsv = cv2.merge([h, s, v])                            # H (la couleur) n'est pas modifiée
    return hsv


def masque_couleur(hsv, intervalles):
    m = np.zeros(hsv.shape[:2], np.uint8)
    for bas, haut in intervalles:
        m |= cv2.inRange(hsv, np.array(bas), np.array(haut))
    noyau = np.ones((5, 5), np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, noyau)      # enlève les petits points
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, noyau)     # bouche les petits trous
    return m


def luminosite_moyenne(image):
    """Luminosité moyenne de la scène en % (pour l'affichage)."""
    return float(cv2.cvtColor(image, cv2.COLOR_BGR2HSV)[:, :, 2].mean()) / 255 * 100


def detecter_produits(image, correction=True):
    """Retourne (liste des produits, masque global).
    Produit = {"centre": (x, y), "boite": (x, y, w, h), "couleur": nom de la couleur}"""
    hsv = preparer_hsv(image, correction)
    produits = []
    masque_total = np.zeros(image.shape[:2], np.uint8)
    for nom, intervalles in COULEURS.items():
        m = masque_couleur(hsv, intervalles)
        masque_total |= m
        contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            if cv2.contourArea(c) < AIRE_MIN:
                continue
            M = cv2.moments(c)
            centre = (M["m10"] / M["m00"], M["m01"] / M["m00"])
            produits.append({"centre": centre, "boite": cv2.boundingRect(c), "couleur": nom})
    return produits, masque_total