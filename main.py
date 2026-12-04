"""
MINI-PROJET RA : Surveillance d'une ligne de production (convoyeur) en réalité augmentée
Domaine : industrie / maintenance

Besoin :
  - compter les produits (7 couleurs, dont des couleurs proches) qui passent sur la ligne,
    même quand la lumière de la scène change,
  - détecter quand un produit SORT du trajet du convoyeur et montrer D'OÙ vient le problème
    (quelle zone, quel bord),
  - commander le moteur du convoyeur par GESTES : le geste est envoyé à l'AUTOMATE (Modbus TCP),
    et c'est l'automate qui décide d'arrêter ou de démarrer le moteur.

Modules :
  acquisition.py -> lecture de la vidéo du convoyeur     detection.py -> produits (couleur + contours)
  suivi.py       -> trajet virtuel, suivi, comptage, sorties, pertes
  rendu.py       -> éléments virtuels                     interaction.py -> gestes (webcam + MediaPipe)
  communication_api.py + modbus_simple.py -> liaison avec l'automate (Modbus TCP)
  automate_simule.py -> l'automate (à lancer dans un autre terminal)
  main.py        -> relie tout

Démarrage :  terminal 1 : python automate_simule.py      terminal 2 : python main.py
(sans automate, main.py fonctionne quand même en « mode local »)

Clavier (secours) : m = marche   a = arrêt   r = remise à zéro
                    c = correction de luminosité on/off   v = voir le masque de détection
                    s = capture   q = quitter
"""
import time

import cv2

from acquisition import SourceConvoyeur
from detection import detecter_produits, luminosite_moyenne
from suivi import Suiveur, trajet_video
from interaction import CommandeGestuelle
from communication_api import LiaisonAutomate
import rendu

NOM_FENETRE = "Surveillance convoyeur - Realite augmentee"
SAUT_MAX = 2        # images sautées au maximum pour rattraper un retard (le suivi reste fiable)


class Application:
    def __init__(self, source="convoyeur_simulation.mp4", gestes=True):
        self.source = SourceConvoyeur(source)
        self.trajet = trajet_video()
        self.suiveur = Suiveur(self.trajet)
        self.gestes = CommandeGestuelle() if gestes else CommandeGestuelle.__new__(CommandeGestuelle)
        if not gestes:
            self.gestes.actif, self.gestes.geste, self.gestes.vignette = False, "-", None
        self.api = LiaisonAutomate()              # liaison Modbus TCP avec l'automate
        self.en_marche = not self.api.connecte    # avec automate : on attend son ordre de marche
        self.image = None                         # dernière image (gardée pendant l'arrêt)
        self.masque = None
        self.voir_masque = False
        self.correction = True                    # correction de luminosité (touche c)
        self.lumiere = None                       # luminosité de la scène en %
        self.message, self.fin_message = "", 0.0
        # Horloge du temps réel : la vidéo doit avancer à sa vitesse normale (25 images / s)
        self.fps = self.source.fps
        self.t_ref = None                         # heure de référence (début de la marche)
        self.images_lues = 0                      # images lues depuis cette heure
        self.pas = 1                              # images vidéo écoulées depuis la dernière image traitée

    def dire(self, texte, duree=3.0):
        self.message, self.fin_message = texte, time.time() + duree

    def commande(self, cmd, origine="geste"):
        """Commande MARCHE / ARRET / RESET venant d'un geste ou du clavier.
        Avec automate : la commande lui est ENVOYÉE, c'est lui qui pilote le moteur.
        Sans automate : mode local (comme avant)."""
        if cmd == "RESET":
            self.suiveur.reinitialiser()          # les compteurs sont sur le PC
        if self.api.connecte:
            if self.api.envoyer(cmd):
                self.dire(f"{origine} -> commande {cmd} envoyee a l'automate")
            return
        # ---- mode local ----
        if cmd == "MARCHE" and not self.en_marche:
            self.en_marche = True
            self.suiveur.oublier_produits()
            self.dire("Convoyeur en MARCHE (mode local)")
        elif cmd == "ARRET" and self.en_marche:
            self.en_marche = False
            self.dire("Convoyeur a l'ARRET (mode local)")
        elif cmd == "RESET":
            self.dire("Compteurs remis a zero")

    def synchroniser_avec_automate(self):
        """L'état du convoyeur = l'état RÉEL du moteur lu dans l'automate."""
        etait_connecte = self.api.connecte
        self.api.mettre_a_jour()
        if etait_connecte and not self.api.connecte:
            self.dire("Automate perdu : passage en mode local", 4)
        if not self.api.connecte:
            return
        if self.api.moteur and not self.en_marche:
            self.suiveur.oublier_produits()       # reprise propre après un arrêt
            self.dire("Automate : moteur en MARCHE")
        elif not self.api.moteur and self.en_marche:
            self.dire("Automate : moteur ARRETE", 4)
        self.en_marche = self.api.moteur

    def rattraper_retard(self):
        """Compare le temps écoulé au nombre d'images lues. Si on est en retard,
        on saute jusqu'à SAUT_MAX images (sans les traiter) pour que les produits
        avancent à leur vraie vitesse."""
        maintenant = time.time()
        if self.t_ref is None:
            self.t_ref, self.images_lues = maintenant, 0
            return
        retard = int((maintenant - self.t_ref) * self.fps) - self.images_lues
        for _ in range(min(max(retard - 1, 0), SAUT_MAX)):
            self.source.sauter()
            self.images_lues += 1
            self.pas += 1                         # une image de plus entre deux images traitées
            if self.source.a_boucle:
                self.suiveur.oublier_produits()
        if retard > SAUT_MAX + 1:                 # trop en retard : on repart de maintenant
            self.t_ref = maintenant - self.images_lues / self.fps

    def attente_ms(self):
        """Temps à attendre (ms) avant l'image suivante, pour ne pas aller plus vite que la vidéo."""
        if self.t_ref is None:
            return 30
        prochaine = self.t_ref + self.images_lues / self.fps
        return max(1, int((prochaine - time.time()) * 1000))

    def etape(self):
        """Une itération : interaction -> automate -> acquisition -> détection -> suivi -> rendu."""
        # 5) Interaction : geste validé -> commande
        cmd = self.gestes.analyser() if self.gestes.actif else None
        if cmd:
            self.commande(cmd, "Geste")

        # Liaison automate : état réel du moteur
        self.synchroniser_avec_automate()

        # Temps réel : si le programme est en retard sur la vidéo, on saute quelques images
        if self.en_marche:
            self.rattraper_retard()
        else:
            self.t_ref = None                     # pendant l'arrêt, l'horloge est en pause

        # 1) Acquisition : nouvelle image seulement si le moteur tourne (sinon la scène est figée)
        if self.en_marche or self.image is None:
            ok, image = self.source.lire()
            self.images_lues += 1
            if not ok:
                self.dire("Image du convoyeur perdue : nouvelle tentative...")
            else:
                self.image = image
                self.lumiere = luminosite_moyenne(image)
                if self.source.a_boucle:
                    self.suiveur.oublier_produits()
                if self.en_marche:
                    # 2) Détection + 3) Suivi
                    produits, self.masque = detecter_produits(image, self.correction)
                    evenements = self.suiveur.mettre_a_jour(produits, self.pas)
                    self.pas = 1
                    for type_ev, ev in evenements:
                        if type_ev == "sortie":
                            self.dire(f"ALERTE : produit #{ev['id']} ({ev['couleur'].replace('_', ' ')}) sorti en Z{ev['zone']}, "
                                      f"bord {ev['bord']}", 4)
                        elif type_ev == "perte":
                            self.dire(f"Produit #{ev['id']} perdu de vue en Z{ev['zone']}", 3)
        if self.image is None:
            return None

        # 4) Rendu
        if self.voir_masque and self.masque is not None:
            affichage = cv2.cvtColor(self.masque, cv2.COLOR_GRAY2BGR)
        else:
            affichage = self.image.copy()
        rendu.dessiner_trajet(affichage, self.trajet, self.suiveur)
        rendu.dessiner_produits(affichage, self.suiveur)
        rendu.dessiner_alertes(affichage, self.suiveur)
        message = self.message if time.time() < self.fin_message else ""
        rendu.dessiner_tableau(affichage, self.en_marche, self.suiveur, self.gestes, message, self.api,
                               self.lumiere, self.correction)
        return affichage


def main():
    app = Application()
    if not app.source.ouverte():
        print("Vidéo introuvable : mettez convoyeur_simulation.mp4 dans le même dossier que main.py")
        return
    if app.api.connecte:
        print("Automate connecté. Montrez la main ouverte (ou appuyez sur m) pour démarrer le convoyeur.")
    else:
        print("Automate non trouvé : mode local. (Lancez automate_simule.py pour le mode automate.)")
    while True:
        affichage = app.etape()
        if affichage is not None:
            cv2.imshow(NOM_FENETRE, affichage)
        touche = cv2.waitKey(app.attente_ms()) & 0xFF      # attend juste ce qu'il faut (temps réel)
        if touche == ord("q"):
            break
        elif touche == ord("m"):
            app.commande("MARCHE", "Clavier")
        elif touche == ord("a"):
            app.commande("ARRET", "Clavier")
        elif touche == ord("r"):
            app.commande("RESET", "Clavier")
        elif touche == ord("v"):
            app.voir_masque = not app.voir_masque
        elif touche == ord("c"):
            app.correction = not app.correction
            app.dire("Correction de luminosite " + ("activee" if app.correction else "DESACTIVEE"))
        elif touche == ord("s") and affichage is not None:
            nom = f"capture_{int(time.time())}.png"
            cv2.imwrite(nom, affichage)
            app.dire("Capture enregistree : " + nom)

    app.source.fermer()
    app.api.client.fermer()
    if app.gestes.actif:
        app.gestes.fermer()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()