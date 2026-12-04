"""
AUTOMATE SIMULÉ (API) : à lancer dans un 2e terminal AVANT main.py.

Il fait comme un vrai automate :
  1) il attend les commandes du PC de vision par Modbus TCP (port 5020),
  2) il exécute son programme en boucle (cycle automate toutes les 10 ms),
  3) il commande le MOTEUR du convoyeur et renvoie son état au PC / au SCADA.

Table des bits (mémoire de l'automate) :
    10 Cmd_Marche_Geste   écrit par le PC (geste main ouverte)
    11 Cmd_Arret_Geste    écrit par le PC (geste poing)
    12 Cmd_RAZ_Geste      écrit par le PC (geste pincement)
    13 Vie_PC             le PC l'inverse toutes les 0,5 s (« je suis vivant »)
    20 Moteur             SORTIE : le moteur du convoyeur tourne
    21 Gestes_Autorises   le chien de garde est OK (PC vivant)

Boutons physiques simulés (cliquer sur la fenêtre de l'automate puis) :
    b = bouton MARCHE    n = bouton ARRÊT    u = ARRÊT D'URGENCE (appuyer / déverrouiller)
    d = défaut moteur (activer / effacer)    q = quitter
"""
import time

import cv2
import numpy as np

from modbus_simple import MemoireBits, demarrer_serveur

PORT = 5020
CMD_MARCHE, CMD_ARRET, CMD_RAZ, VIE_PC, MOTEUR, GESTES_OK = 10, 11, 12, 13, 20, 21
DELAI_CHIEN_DE_GARDE = 2.0          # secondes sans signe de vie du PC -> gestes refusés


class Automate:
    def __init__(self):
        self.memoire = MemoireBits()
        # Entrées physiques (câblées sur l'automate)
        self.bp_marche = False
        self.bp_arret = False
        self.au_ok = True               # arrêt d'urgence NON appuyé
        self.defaut = False
        # Variables internes
        self.moteur = False
        self.derniere_vie = None
        self.vie_precedente = None
        self.journal = []               # historique (comme le SCADA)

    def noter(self, texte):
        self.journal = ([f"{time.strftime('%H:%M:%S')}  {texte}"] + self.journal)[:8]

    def cycle(self):
        """UN cycle automate : lire les entrées -> exécuter le programme -> écrire les sorties."""
        m = self.memoire
        # 1) LIRE les entrées
        cmd_marche, cmd_arret, cmd_raz = m.lire(CMD_MARCHE), m.lire(CMD_ARRET), m.lire(CMD_RAZ)
        vie = m.lire(VIE_PC)

        # 2) CHIEN DE GARDE : le bit Vie_PC doit changer régulièrement
        maintenant = time.time()
        if vie != self.vie_precedente:
            self.vie_precedente, self.derniere_vie = vie, maintenant
        gestes_ok = self.derniere_vie is not None and maintenant - self.derniere_vie < DELAI_CHIEN_DE_GARDE

        # 3) PROGRAMME (auto-maintien) : les gestes agissent comme des boutons en plus,
        #    mais l'arrêt d'urgence et les défauts restent prioritaires
        ancien = self.moteur
        marche = self.bp_marche or (cmd_marche and gestes_ok)
        arret = self.bp_arret or (cmd_arret and gestes_ok)
        self.moteur = (marche or self.moteur) and not arret and self.au_ok and not self.defaut

        # Journal : qui a provoqué le changement ?
        if self.moteur and not ancien:
            self.noter("MARCHE  <- " + ("bouton" if self.bp_marche else "geste operateur"))
        if ancien and not self.moteur:
            if not self.au_ok:
                cause = "ARRET D'URGENCE"
            elif self.defaut:
                cause = "defaut moteur"
            else:
                cause = "bouton" if self.bp_arret else "geste operateur"
            self.noter("ARRET   <- " + cause)
        if cmd_raz and gestes_ok:
            self.noter("RAZ compteurs <- geste operateur")
            m.ecrire(CMD_RAZ, False)                           # commande traitée
        if (cmd_marche or cmd_arret) and not gestes_ok:
            self.noter("Geste REFUSE : PC non vivant (chien de garde)")
            m.ecrire(CMD_MARCHE, False)
            m.ecrire(CMD_ARRET, False)

        # 4) ÉCRIRE les sorties
        m.ecrire(MOTEUR, self.moteur)
        m.ecrire(GESTES_OK, gestes_ok)
        # les boutons poussoirs reviennent seuls (impulsion)
        self.bp_marche = self.bp_arret = False
        return gestes_ok


def dessiner(automate, gestes_ok):
    """Écran de l'automate : schéma à contacts (ladder) simplifié + état + journal."""
    img = np.full((470, 720, 3), 32, np.uint8)
    vert, gris, rouge, blanc, jaune = (0, 200, 0), (110, 110, 110), (0, 0, 230), (255, 255, 255), (0, 210, 255)
    m = automate.memoire

    def ecrire(t, x, y, c=blanc, e=0.5, g=1):
        cv2.putText(img, t, (x, y), cv2.FONT_HERSHEY_SIMPLEX, e, c, g, cv2.LINE_AA)

    ecrire("AUTOMATE SIMULE - Modbus TCP port 5020", 15, 30, jaune, 0.65, 2)

    # Contacts du réseau ladder : vert = passant, gris = ouvert
    contacts = [("Marche (BP ou geste)", automate.moteur or m.lire(CMD_MARCHE)),
                ("NON Arret (BP ou geste)", not m.lire(CMD_ARRET)),
                ("Arret urgence OK", automate.au_ok),
                ("NON Defaut", not automate.defaut)]
    y = 90
    cv2.line(img, (20, y - 30), (20, y + 30), blanc, 2)
    x = 30
    for nom, passant in contacts:
        c = vert if passant else gris
        cv2.line(img, (x, y), (x + 25, y), c, 2)
        cv2.line(img, (x + 25, y - 15), (x + 25, y + 15), c, 3)
        cv2.line(img, (x + 40, y - 15), (x + 40, y + 15), c, 3)
        cv2.line(img, (x + 40, y), (x + 140, y), c, 2)
        ecrire(nom, x, y + 35, c, 0.4)
        x += 145
    c = vert if automate.moteur else gris
    cv2.circle(img, (x + 25, y), 18, c, 3)
    ecrire("MOTEUR", x + 2, y + 35, c, 0.45, 2)

    # Voyants
    def voyant(nom, actif, yy, couleur=vert):
        cv2.circle(img, (35, yy), 10, couleur if actif else gris, -1)
        ecrire(nom, 55, yy + 5)
    voyant("Moteur convoyeur", automate.moteur, 170)
    voyant("PC vivant / gestes autorises", gestes_ok, 200)
    voyant("Arret d'urgence APPUYE", not automate.au_ok, 230, rouge)
    voyant("Defaut moteur", automate.defaut, 260, rouge)

    ecrire("JOURNAL (historique, comme dans le SCADA)", 15, 300, jaune, 0.5)
    for i, ligne in enumerate(automate.journal):
        ecrire(ligne, 15, 325 + 18 * i, blanc, 0.45)
    ecrire("b=Marche  n=Arret  u=Arret d'urgence  d=Defaut  q=Quitter", 15, 460, gris, 0.45)
    return img


def main():
    automate = Automate()
    demarrer_serveur(automate.memoire, port=PORT)
    automate.noter("Automate demarre, en attente du PC de vision")
    print(f"Automate simulé démarré (Modbus TCP, port {PORT}). Lancez maintenant main.py.")

    dernier_affichage = 0
    while True:
        gestes_ok = automate.cycle()                     # cycle automate
        if time.time() - dernier_affichage > 0.05:       # écran rafraîchi 20 fois / s
            cv2.imshow("Automate simule (API)", dessiner(automate, gestes_ok))
            dernier_affichage = time.time()
        touche = cv2.waitKey(10) & 0xFF                  # ~10 ms par cycle
        if touche == ord("q"):
            break
        elif touche == ord("b"):
            automate.bp_marche = True
        elif touche == ord("n"):
            automate.bp_arret = True
        elif touche == ord("u"):
            automate.au_ok = not automate.au_ok
            automate.noter("Arret d'urgence " + ("deverrouille" if automate.au_ok else "APPUYE"))
        elif touche == ord("d"):
            automate.defaut = not automate.defaut
            automate.noter("Defaut moteur " + ("ACTIF" if automate.defaut else "efface"))
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()