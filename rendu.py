"""
Module RENDU : les éléments VIRTUELS ajoutés à l'image réelle.
  - le couloir du convoyeur découpé en zones (zone à problème en rouge)
  - les produits suivis (cercle + numéro)
  - une flèche + message à l'endroit exact où un produit sort du trajet
  - le tableau de bord : état MARCHE / ARRÊT, compteurs, zone à problème, gestes
"""
import time

import cv2
import numpy as np

from detection import COULEURS_AFFICHAGE

VERT, ROUGE, JAUNE, BLANC, GRIS, ORANGE = (0, 190, 0), (0, 0, 230), (0, 210, 255), (255, 255, 255), (90, 90, 90), (0, 140, 255)
ROUGE_CLAIR = (90, 90, 255)        # rouge plus lisible sur le fond sombre du tableau
DUREE_ALERTE = 4.0          # secondes d'affichage d'une alerte sur l'image
LARGEUR_TABLEAU = 215


def texte(image, t, pos, couleur=BLANC, taille=0.5, epaisseur=1, contour=True):
    """Texte, avec un contour noir pour rester lisible sur l'image de la scène."""
    if contour:
        cv2.putText(image, t, pos, cv2.FONT_HERSHEY_SIMPLEX, taille, (0, 0, 0), epaisseur + 2, cv2.LINE_AA)
    cv2.putText(image, t, pos, cv2.FONT_HERSHEY_SIMPLEX, taille, couleur, epaisseur, cv2.LINE_AA)


def ecrire(image, t, pos, couleur=BLANC, taille=0.45, epaisseur=1):
    """Texte du tableau de bord (fond sombre : pas besoin de contour)."""
    texte(image, t, pos, couleur, taille, epaisseur, contour=False)


def dessiner_trajet(image, trajet, suiveur):
    """Couloir semi-transparent découpé en zones. Orange = zone avec des sorties, rouge = zone à problème."""
    zone_pb = suiveur.zone_probleme()
    calque = image.copy()
    for z in range(1, trajet.nb_zones + 1):
        s1, s2 = (z - 1) * trajet.longueur / trajet.nb_zones, z * trajet.longueur / trajet.nb_zones
        abscisses = np.linspace(s1, s2, 15)
        poly = [trajet.point_a(s, trajet.largeur / 2) for s in abscisses] + \
               [trajet.point_a(s, -trajet.largeur / 2) for s in abscisses[::-1]]
        if z == zone_pb:
            couleur = (0, 0, 210)
        elif suiveur.sorties_par_zone[z]:
            couleur = ORANGE
        else:
            couleur = (160, 120, 40)
        cv2.fillPoly(calque, [np.array(poly, np.int32)], couleur)
    cv2.addWeighted(calque, 0.25, image, 0.75, 0, dst=image)

    for z in range(1, trajet.nb_zones + 1):
        # séparation de zone + nom de la zone
        s = z * trajet.longueur / trajet.nb_zones
        if z < trajet.nb_zones:
            a, b = trajet.point_a(s, trajet.largeur / 2), trajet.point_a(s, -trajet.largeur / 2)
            cv2.line(image, tuple(a.astype(int)), tuple(b.astype(int)), GRIS, 1, cv2.LINE_AA)
        c = trajet.point_a(s - trajet.longueur / trajet.nb_zones / 2, trajet.largeur / 2 - 14)
        texte(image, f"Z{z}", (int(c[0]) - 10, int(c[1]) + 5), BLANC, 0.5, 1)

    fin = trajet.point_a(trajet.longueur - 20)
    a, b = trajet.point_a(trajet.longueur - 20, trajet.largeur / 2), trajet.point_a(trajet.longueur - 20, -trajet.largeur / 2)
    cv2.line(image, tuple(a.astype(int)), tuple(b.astype(int)), VERT, 3)
    texte(image, "COMPTAGE", (int(fin[0]) - 40, int(fin[1]) + 22), VERT, 0.5, 1)


def dessiner_produits(image, suiveur):
    for p in suiveur.produits.values():
        if p.non_vu > 0:
            continue
        x, y = int(p.centre[0]), int(p.centre[1])
        couleur = {"trajet": VERT, "arrive": JAUNE, "sorti": ROUGE}[p.etat]
        cv2.circle(image, (x, y), 17, couleur, 2, cv2.LINE_AA)
        texte(image, f"#{p.id}", (x + 14, y - 12), couleur, 0.4, 1)


def dessiner_alertes(image, suiveur):
    """Flèche rouge du bord du couloir vers le produit sorti + message (quelques secondes)."""
    maintenant = time.time()
    tr = suiveur.trajet
    for ev in suiveur.sorties:
        if maintenant - ev["heure"] > DUREE_ALERTE:
            continue
        # position actuelle du produit s'il est encore suivi, sinon position au moment de la sortie
        p = suiveur.produits.get(ev["id"])
        px, py = (int(p.centre[0]), int(p.centre[1])) if p else (int(ev["point"][0]), int(ev["point"][1]))
        signe = 1 if ev["bord"] == "interieur" else -1
        bord = tr.point_a(ev["s"], signe * tr.largeur / 2)
        cv2.arrowedLine(image, (int(bord[0]), int(bord[1])), (px, py), ROUGE, 3, cv2.LINE_AA, tipLength=0.2)
        if int(maintenant * 4) % 2 == 0:                       # clignotement
            cv2.circle(image, (px, py), 32, ROUGE, 3, cv2.LINE_AA)
        texte(image, f"SORTIE Z{ev['zone']} - bord {ev['bord']}", (px - 90, py + 50), ROUGE, 0.55, 2)
    for ev in suiveur.pertes:
        if maintenant - ev["heure"] > DUREE_ALERTE:
            continue
        px, py = int(ev["point"][0]), int(ev["point"][1])
        cv2.circle(image, (px, py), 28, JAUNE, 2, cv2.LINE_AA)
        texte(image, f"#{ev['id']} perdu (Z{ev['zone']})", (px - 60, py + 45), JAUNE, 0.5, 2)


def dessiner_tableau(image, en_marche, suiveur, gestes, message, api=None, lumiere=None, correction=True):
    H, W = image.shape[:2]
    x0 = W - LARGEUR_TABLEAU
    calque = image.copy()
    cv2.rectangle(calque, (x0, 0), (W, H), (30, 30, 30), -1)
    cv2.addWeighted(calque, 0.85, image, 0.15, 0, dst=image)
    x = x0 + 10

    # État de la ligne
    cv2.rectangle(image, (x, 10), (W - 10, 42), VERT if en_marche else ROUGE, -1)
    ecrire(image, "MARCHE" if en_marche else "ARRET", (x + 55, 33), BLANC, 0.7, 2)

    # Liaison avec l'automate
    if api is not None and api.connecte:
        ecrire(image, "Automate : connecte", (x, 58), VERT)
        ecrire(image, "Gestes acceptes : " + ("oui" if api.gestes_ok else "non"), (x, 75),
               VERT if api.gestes_ok else ROUGE_CLAIR)
    else:
        ecrire(image, "Automate : NON connecte", (x, 58), ROUGE_CLAIR)
        ecrire(image, "(mode local)", (x, 75), (150, 150, 150))

    # Production : un compteur par couleur, sur 2 colonnes (petit carré de la couleur + nombre)
    ecrire(image, "PRODUCTION", (x, 100), JAUNE)
    for i, (nom, n) in enumerate(suiveur.arrives.items()):
        cx, cy = x + (i % 2) * 100, 118 + (i // 2) * 18
        cv2.rectangle(image, (cx, cy - 9), (cx + 9, cy), COULEURS_AFFICHAGE.get(nom, BLANC), -1)
        ecrire(image, f"{nom.replace('_', ' ')[:9]} {n}", (cx + 14, cy), BLANC, 0.4)
    y = 118 + ((len(suiveur.arrives) + 1) // 2) * 18 + 2
    ecrire(image, f"Total : {sum(suiveur.arrives.values())}   Sur ligne : {suiveur.sur_la_ligne()}", (x, y), BLANC)

    # Anomalies
    y += 24
    ecrire(image, "ANOMALIES", (x, y), JAUNE)
    y += 18
    ecrire(image, f"Sorties : {len(suiveur.sorties)}", (x, y), ROUGE_CLAIR if suiveur.sorties else BLANC)
    ecrire(image, f"Perdus : {len(suiveur.pertes)}", (x + 100, y), JAUNE if suiveur.pertes else BLANC)
    for z in range(1, suiveur.trajet.nb_zones + 1):
        y += 17
        n = suiveur.sorties_par_zone[z]
        ecrire(image, f" Z{z} {suiveur.trajet.noms_zones[z - 1][:12]:<12}: {n}", (x, y), ORANGE if n else GRIS, 0.42)

    # Origine du problème
    zone_pb = suiveur.zone_probleme()
    y += 24
    ecrire(image, "ORIGINE DU PROBLEME", (x, y), JAUNE)
    y += 19
    if zone_pb:
        evs = [e for e in suiveur.sorties if e["zone"] == zone_pb]
        bord = max(("interieur", "exterieur"), key=lambda b: sum(e["bord"] == b for e in evs))
        ecrire(image, f"Zone Z{zone_pb} : {suiveur.trajet.noms_zones[zone_pb - 1]}", (x, y), ROUGE_CLAIR)
        ecrire(image, f"Verifier guide {bord}", (x, y + 18), ROUGE_CLAIR)
    else:
        ecrire(image, "Aucun probleme", (x, y), VERT)

    # Lumière de la scène + correction de luminosité
    y += 44
    ecrire(image, "LUMIERE", (x, y), JAUNE)
    if lumiere is not None:
        ecrire(image, f"Scene : {lumiere:.0f} %", (x, y + 18), BLANC)
    ecrire(image, "Correction " + ("ON" if correction else "OFF"), (x + 95, y + 18),
           VERT if correction else ROUGE_CLAIR)

    # Gestes : vignette de la webcam + geste en cours
    y = H - 190
    ecrire(image, "COMMANDE GESTUELLE", (x, y), JAUNE)
    if gestes.actif and gestes.vignette is not None:
        v = gestes.vignette
        hv = min(v.shape[0], 105)
        image[y + 8:y + 8 + hv, x:x + v.shape[1]] = v[:hv]
        ecrire(image, f"Geste : {gestes.geste}", (x, y + 132))
        p = gestes.progression()
        cv2.rectangle(image, (x, y + 140), (x + 190, y + 150), GRIS, 1)
        if p > 0:
            cv2.rectangle(image, (x, y + 140), (x + int(190 * p), y + 150), JAUNE, -1)
    else:
        ecrire(image, "desactivee (clavier)", (x, y + 25), (150, 150, 150))

    # Message + aide
    if message:
        cv2.rectangle(image, (0, H - 34), (x0, H), (30, 30, 30), -1)
        ecrire(image, message, (10, H - 12), JAUNE, 0.55)
    ecrire(image, "Clavier : m a r c v s q", (x, H - 10), (150, 150, 150))