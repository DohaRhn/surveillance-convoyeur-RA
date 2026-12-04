"""
Module INTERACTION : commande par GESTES avec la webcam (MediaPipe Hands).

    MAIN OUVERTE (tenue 0,5 s)  -> MARCHE   (le convoyeur avance, les produits sont surveillés)
    POING FERMÉ  (tenu 0,5 s)   -> ARRÊT    (le convoyeur s'arrête)
    PINCEMENT    (tenu 1 s)     -> REMISE À ZÉRO des compteurs

Le geste doit rester stable pendant une durée minimale avant d'être validé (évite les erreurs).
Perte de détection : si la main disparaît, on annule le geste en cours.
Si la webcam ou MediaPipe ne sont pas disponibles : le module se désactive (clavier seulement).

VITESSE : la webcam et MediaPipe sont lents. Ils tournent donc dans un FIL D'EXÉCUTION SÉPARÉ
(thread), en parallèle du programme principal : la vidéo du convoyeur n'attend jamais la webcam.
"""
import math
import os
import threading
import time
import urllib.request

import cv2

MODELE = "hand_landmarker.task"
URL_MODELE = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
              "hand_landmarker/float16/1/hand_landmarker.task")

DUREE_VALIDATION = {"MAIN OUVERTE": 0.5, "POING": 0.5, "PINCEMENT": 1.0}   # secondes de geste stable
COMMANDES = {"MAIN OUVERTE": "MARCHE", "POING": "ARRET", "PINCEMENT": "RESET"}
SEUIL_PINCEMENT = 0.25
LARGEUR_ANALYSE = 320           # l'image de la webcam est réduite avant MediaPipe (plus rapide)

POIGNET, POUCE_BOUT, INDEX_BOUT, MAJEUR_BASE = 0, 4, 8, 9
DOIGTS = [(8, 6), (12, 10), (16, 14), (20, 18)]      # (bout du doigt, articulation du milieu)
CONNEXIONS = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10),
              (10, 11), (11, 12), (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (17, 18),
              (18, 19), (19, 20), (0, 17)]


class CommandeGestuelle:
    def __init__(self, indice_webcam=0):
        self.actif = False
        self.geste = "-"
        self.debut_geste = 0.0          # heure à laquelle le geste actuel a commencé
        self.deja_valide = False
        self.points = None
        self.vignette = None            # petite image de la webcam (affichée dans le tableau)
        self.commande_en_attente = None # commande validée, pas encore lue par le programme principal
        self.verrou = threading.Lock()
        self.en_cours = False
        self.erreur = ""
        try:
            import mediapipe as mp
            self.mp = mp
            self.webcam = cv2.VideoCapture(indice_webcam)
            if not self.webcam.isOpened():
                raise RuntimeError("webcam introuvable")
            if hasattr(mp, "solutions"):
                self.mode = "solutions"
                self.hands = mp.solutions.hands.Hands(max_num_hands=1, min_detection_confidence=0.6,
                                                      min_tracking_confidence=0.5)
            else:
                from mediapipe.tasks import python as mp_python
                from mediapipe.tasks.python import vision
                if not os.path.exists(MODELE):
                    print("Téléchargement du modèle", MODELE, "...")
                    urllib.request.urlretrieve(URL_MODELE, MODELE)
                options = vision.HandLandmarkerOptions(
                    base_options=mp_python.BaseOptions(model_asset_path=MODELE),
                    running_mode=vision.RunningMode.VIDEO, num_hands=1)
                self.mode = "tasks"
                self.landmarker = vision.HandLandmarker.create_from_options(options)
                self.t0 = time.time()
            self.actif = True
            # Lancement du fil d'exécution séparé (webcam + MediaPipe en parallèle)
            self.en_cours = True
            threading.Thread(target=self._boucle, daemon=True).start()
        except Exception as e:
            self.erreur = str(e)
            print("Commande gestuelle désactivée :", e)

    # ---------------- détection de la main ----------------
    def _points_main(self, image):
        h, w = image.shape[:2]
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        if self.mode == "solutions":
            res = self.hands.process(rgb)
            if not res.multi_hand_landmarks:
                return None
            lms = res.multi_hand_landmarks[0].landmark
        else:
            img = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
            res = self.landmarker.detect_for_video(img, int((time.time() - self.t0) * 1000))
            if not res.hand_landmarks:
                return None
            lms = res.hand_landmarks[0]
        return [(p.x * w, p.y * h) for p in lms]

    @staticmethod
    def _reconnaitre(pts):
        taille = max(math.dist(pts[POIGNET], pts[MAJEUR_BASE]), 1.0)
        if math.dist(pts[POUCE_BOUT], pts[INDEX_BOUT]) < SEUIL_PINCEMENT * taille:
            return "PINCEMENT"
        plies = sum(math.dist(pts[b], pts[POIGNET]) < math.dist(pts[m], pts[POIGNET]) for b, m in DOIGTS)
        if plies == 4:
            return "POING"
        if plies == 0:
            return "MAIN OUVERTE"
        return "AUTRE"

    # ---------------- fil d'exécution séparé ----------------
    def _boucle(self):
        """Tourne en parallèle : lit la webcam, reconnaît le geste, valide la commande."""
        while self.en_cours:
            ok, image = self.webcam.read()            # attend la webcam ICI, pas dans la boucle principale
            if not ok:
                time.sleep(0.05)
                continue
            image = cv2.flip(image, 1)
            petite = cv2.resize(image, (LARGEUR_ANALYSE, int(LARGEUR_ANALYSE * image.shape[0] / image.shape[1])))
            points = self._points_main(petite)

            if points is not None:                    # squelette de la main sur la vignette
                p = [(int(x), int(y)) for x, y in points]
                for a, b in CONNEXIONS:
                    cv2.line(petite, p[a], p[b], (0, 255, 0), 2)
            vignette = cv2.resize(petite, (190, int(190 * petite.shape[0] / petite.shape[1])))

            maintenant = time.time()
            with self.verrou:
                self.points, self.vignette = points, vignette
                if points is None:                    # PERTE DE DÉTECTION de la main
                    self.geste, self.deja_valide = "-", False
                    continue
                geste = self._reconnaitre(points)
                if geste != self.geste:               # nouveau geste : on relance le chrono
                    self.geste, self.debut_geste, self.deja_valide = geste, maintenant, False
                duree = DUREE_VALIDATION.get(geste)
                if duree and maintenant - self.debut_geste >= duree and not self.deja_valide:
                    self.deja_valide = True
                    self.commande_en_attente = COMMANDES[geste]

    # ---------------- utilisé par le programme principal ----------------
    def analyser(self):
        """Retourne la dernière commande validée ("MARCHE", "ARRET", "RESET") ou None.
        Ne bloque jamais : la webcam est lue par le fil d'exécution séparé."""
        if not self.actif:
            return None
        with self.verrou:
            cmd, self.commande_en_attente = self.commande_en_attente, None
        return cmd

    def progression(self):
        """Avancement (0..1) de la validation du geste en cours (barre jaune)."""
        with self.verrou:
            duree = DUREE_VALIDATION.get(self.geste)
            if not duree or self.deja_valide:
                return 0.0
            return min((time.time() - self.debut_geste) / duree, 1.0)

    def fermer(self):
        self.en_cours = False
        if self.actif:
            time.sleep(0.1)
            self.webcam.release()