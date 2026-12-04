"""
Module ACQUISITION : lecture des images du convoyeur.
Source = la vidéo de simulation (ou une webcam si on donne un numéro, ex : 0).
  - quand la vidéo est finie, elle recommence au début (boucle)
  - si une image ne peut pas être lue, on le signale au lieu de planter
  - sauter() permet de passer des images quand le programme est en retard (temps réel)
"""
import cv2


class SourceConvoyeur:
    def __init__(self, source="convoyeur_simulation.mp4"):
        self.source = source
        self.cap = cv2.VideoCapture(source)
        self.est_video = isinstance(source, str)
        self.a_boucle = False           # True quand la vidéo vient de recommencer
        fps = self.cap.get(cv2.CAP_PROP_FPS)
        self.fps = fps if fps and fps > 0 else 25

    def ouverte(self):
        return self.cap.isOpened()

    def lire(self):
        """Retourne (ok, image)."""
        self.a_boucle = False
        ok, image = self.cap.read()
        if not ok and self.est_video:
            # fin de la vidéo -> on revient à la première image
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            self.a_boucle = True
            ok, image = self.cap.read()
        return ok, image

    def sauter(self):
        """Passe une image sans la décoder (rapide) : sert à rattraper un retard."""
        self.a_boucle = False
        if not self.cap.grab() and self.est_video:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            self.a_boucle = True

    def fermer(self):
        self.cap.release()