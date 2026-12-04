"""
Module SUIVI :
  - Trajet  : le couloir VIRTUEL du convoyeur (ligne centrale + largeur), découpé en zones.
  - Suiveur : donne un numéro à chaque produit et le suit d'image en image.
              Il compte les produits arrivés au bout, détecte les SORTIES de trajet
              (zone + bord) et les PERTES de détection (produit disparu en route).
"""
import math
import time

import numpy as np

from detection import COULEURS

DISTANCE_MAX = 25          # écart max entre la position PRÉVUE d'un produit et sa détection (px)
IMAGES_PERTE = 12          # invisible pendant 12 images -> perdu
IMAGES_SORTIE = 3          # hors du couloir pendant 3 images -> sortie confirmée


# ------------------------------------------------------------------
# Trajet virtuel
# ------------------------------------------------------------------
class Trajet:
    def __init__(self, points, largeur, noms_zones):
        self.points = np.array(points, dtype=np.float32)    # ligne centrale, du début vers la fin
        self.largeur = largeur
        self.noms_zones = noms_zones
        self.nb_zones = len(noms_zones)
        seg = np.diff(self.points, axis=0)
        self.longueurs = np.linalg.norm(seg, axis=1)
        self.cumul = np.concatenate([[0], np.cumsum(self.longueurs)])   # distance depuis le début
        self.longueur = float(self.cumul[-1])

    def projeter(self, p):
        """Retourne (s, d) : s = distance parcourue le long du trajet,
        d = écart à la ligne centrale (d > 0 : bord gauche = intérieur du virage, d < 0 : bord droit)."""
        p = np.asarray(p, dtype=np.float32)
        a, b = self.points[:-1], self.points[1:]
        ab = b - a
        t = np.clip(np.einsum("ij,ij->i", p - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-6), 0, 1)
        proches = a + ab * t[:, None]
        dist = np.linalg.norm(p - proches, axis=1)
        i = int(np.argmin(dist))
        vectoriel = ab[i, 0] * (p - a[i])[1] - ab[i, 1] * (p - a[i])[0]
        signe = 1.0 if vectoriel < 0 else -1.0       # côté gauche du sens de marche -> +
        return float(self.cumul[i] + t[i] * self.longueurs[i]), float(signe * dist[i])

    def zone(self, s):
        """Numéro de zone (1 .. nb_zones) à la distance s."""
        return min(int(max(s, 0) / self.longueur * self.nb_zones), self.nb_zones - 1) + 1

    def point_a(self, s, decalage=0.0):
        """Point du trajet à la distance s, décalé sur le côté de 'decalage' px (+ = gauche)."""
        s = min(max(s, 0), self.longueur)
        i = min(int(np.searchsorted(self.cumul, s, side="right") - 1), len(self.longueurs) - 1)
        a, b = self.points[i], self.points[i + 1]
        d = (b - a) / max(self.longueurs[i], 1e-6)
        n = np.array([d[1], -d[0]])                  # normale vers la gauche du sens de marche
        return a + d * (s - self.cumul[i]) + n * decalage


def trajet_video():
    """Trajet correspondant au convoyeur de la vidéo : ligne droite, puis virage vers le haut."""
    points = [(x, 307) for x in np.linspace(0, 420, 15)]                       # partie droite
    R, cx, cy = 230, 420, 77                                                   # virage (quart de cercle)
    points += [(cx + R * math.sin(a), cy + R * math.cos(a)) for a in np.linspace(0, math.pi / 2, 30)][1:]
    points += [(cx + R, y) for y in np.linspace(cy, 15, 5)][1:]                # montée finale
    noms = ["Entree", "Ligne droite", "Virage", "Sortie"]
    return Trajet(points, 180, noms)


# ------------------------------------------------------------------
# Suivi des produits
# ------------------------------------------------------------------
class Produit:
    def __init__(self, ident, centre, couleur):
        self.id = ident
        self.centre = centre
        self.couleur = couleur
        self.non_vu = 0                 # images consécutives sans détection
        self.etat = "trajet"            # trajet / sorti / arrive
        self.hors = 0                   # images consécutives hors du couloir
        self.a_ete_dedans = False
        self.s = 0.0
        self.historique = [centre]
        self.vitesse = (0.0, 0.0)       # déplacement moyen par image vidéo (px), pour prédire la position

    def position_prevue(self, pas):
        """Où le produit devrait être 'pas' images plus tard, s'il garde la même vitesse."""
        return (self.centre[0] + self.vitesse[0] * pas, self.centre[1] + self.vitesse[1] * pas)


class Suiveur:
    def __init__(self, trajet):
        self.trajet = trajet
        self.reinitialiser()

    def reinitialiser(self):
        """Remise à zéro complète (compteurs + produits suivis)."""
        self.produits = {}
        self.prochain_id = 1
        self.arrives = {c: 0 for c in COULEURS}           # compteur par couleur
        self.sorties = []                               # événements de sortie
        self.pertes = []                                # événements de perte
        self.sorties_par_zone = {z: 0 for z in range(1, self.trajet.nb_zones + 1)}

    def oublier_produits(self):
        """On garde les compteurs mais on oublie les produits suivis (reprise, boucle vidéo)."""
        self.produits = {}

    def mettre_a_jour(self, detections, pas=1):
        """Associe les détections aux produits suivis, met à jour les états.
        pas = nombre d'images vidéo écoulées depuis la dernière image traitée (> 1 si des images ont été sautées).
        Retourne la liste des événements : ("arrive" | "sortie" | "perte", infos)."""
        # 1) Association : on PRÉDIT où chaque produit devrait être (position + vitesse x pas),
        #    puis il prend la détection de même couleur la plus proche de cette prédiction
        previsions = {p.id: p.position_prevue(pas + p.non_vu) for p in self.produits.values()}
        paires = sorted((math.dist(previsions[p.id], det["centre"]), p.id, j)
                        for p in self.produits.values() for j, det in enumerate(detections)
                        if det["couleur"] == p.couleur and math.dist(previsions[p.id], det["centre"]) < DISTANCE_MAX)
        vus, pris = set(), set()
        for _, pid, j in paires:
            if pid in vus or j in pris:
                continue
            p = self.produits[pid]
            nouveau = detections[j]["centre"]
            n = pas + p.non_vu
            vx, vy = (nouveau[0] - p.centre[0]) / n, (nouveau[1] - p.centre[1]) / n
            p.vitesse = (0.5 * p.vitesse[0] + 0.5 * vx, 0.5 * p.vitesse[1] + 0.5 * vy)   # vitesse lissée
            p.centre, p.non_vu = nouveau, 0
            p.historique = (p.historique + [p.centre])[-20:]
            vus.add(pid)
            pris.add(j)

        # 2) Détections restantes -> nouveaux produits
        for j, det in enumerate(detections):
            if j not in pris:
                p = Produit(self.prochain_id, det["centre"], det["couleur"])
                self.produits[p.id] = p
                vus.add(p.id)
                self.prochain_id += 1

        # 3) États
        evenements = []
        for p in list(self.produits.values()):
            if p.id not in vus:
                p.non_vu += 1
                if p.non_vu >= IMAGES_PERTE:
                    # PERTE DE DÉTECTION : produit disparu au milieu du trajet
                    if p.etat == "trajet" and p.a_ete_dedans and p.s < self.trajet.longueur * 0.9:
                        ev = {"id": p.id, "zone": self.trajet.zone(p.s), "point": p.centre, "heure": time.time()}
                        self.pertes.append(ev)
                        evenements.append(("perte", ev))
                    del self.produits[p.id]
                continue

            s, d = self.trajet.projeter(p.centre)
            p.s = s
            if p.etat != "trajet":
                continue
            if abs(d) <= self.trajet.largeur / 2:
                p.a_ete_dedans, p.hors = True, 0
                if s >= self.trajet.longueur - 20:
                    # ARRIVÉE au bout de la ligne -> comptage par couleur
                    p.etat = "arrive"
                    self.arrives[p.couleur] += 1
                    evenements.append(("arrive", {"id": p.id, "couleur": p.couleur}))
            elif p.a_ete_dedans:
                p.hors += 1
                if p.hors >= IMAGES_SORTIE:
                    # SORTIE DE TRAJET : zone + bord = origine du problème
                    p.etat = "sorti"
                    zone = self.trajet.zone(s)
                    bord = "interieur" if d > 0 else "exterieur"
                    ev = {"id": p.id, "zone": zone, "bord": bord, "couleur": p.couleur,
                          "point": p.centre, "s": s, "heure": time.time()}
                    self.sorties.append(ev)
                    self.sorties_par_zone[zone] += 1
                    evenements.append(("sortie", ev))
        return evenements

    def sur_la_ligne(self):
        return sum(1 for p in self.produits.values() if p.etat == "trajet" and p.a_ete_dedans)

    def zone_probleme(self):
        """Zone avec le plus de sorties (None si aucune sortie)."""
        if not self.sorties:
            return None
        return max(self.sorties_par_zone, key=self.sorties_par_zone.get)