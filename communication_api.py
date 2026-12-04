"""
Module COMMUNICATION AVEC L'AUTOMATE (côté PC de vision).

  - envoyer(cmd)   : un geste validé -> impulsion de 0,2 s sur le bit de commande de l'automate
  - mettre_a_jour(): à appeler à chaque image :
        * termine les impulsions en cours (remet les bits à 0),
        * inverse le bit Vie_PC toutes les 0,5 s (chien de garde),
        * lit l'état RÉEL du moteur dans l'automate.
  - Si l'automate ne répond pas : on le signale et on réessaie toutes les 2 s (pas de plantage).
Rien ne bloque la vidéo : pas de time.sleep().
"""
import time

from modbus_simple import ClientModbus

CMD_MARCHE, CMD_ARRET, CMD_RAZ, VIE_PC, MOTEUR, GESTES_OK = 10, 11, 12, 13, 20, 21
ADRESSES = {"MARCHE": CMD_MARCHE, "ARRET": CMD_ARRET, "RESET": CMD_RAZ}
DUREE_IMPULSION = 0.2
PERIODE_VIE = 0.5
PERIODE_RECONNEXION = 2.0


class LiaisonAutomate:
    def __init__(self, hote="127.0.0.1", port=5020):
        self.client = ClientModbus(hote, port)
        self.connecte = False
        self.moteur = False             # état réel du moteur lu dans l'automate
        self.gestes_ok = False          # l'automate accepte-t-il les gestes ?
        self.impulsions = {}            # adresse -> heure de fin de l'impulsion
        self.vie = False
        self.derniere_vie = 0.0
        self.dernier_essai = 0.0
        self._essayer_connexion()

    def _essayer_connexion(self):
        self.dernier_essai = time.time()
        try:
            self.client.connecter()
            self.connecte = True
        except OSError:
            self.connecte = False

    def envoyer(self, cmd):
        """Commande (MARCHE / ARRET / RESET) -> bit mis à 1, il sera remis à 0 après 0,2 s."""
        if not self.connecte:
            return False
        try:
            adresse = ADRESSES[cmd]
            self.client.ecrire_bit(adresse, True)
            self.impulsions[adresse] = time.time() + DUREE_IMPULSION
            return True
        except OSError:
            self.connecte = False
            return False

    def mettre_a_jour(self):
        maintenant = time.time()
        if not self.connecte:
            if maintenant - self.dernier_essai > PERIODE_RECONNEXION:
                self._essayer_connexion()
            return
        try:
            # fin des impulsions
            for adresse, fin in list(self.impulsions.items()):
                if maintenant >= fin:
                    self.client.ecrire_bit(adresse, False)
                    del self.impulsions[adresse]
            # signe de vie pour le chien de garde
            if maintenant - self.derniere_vie > PERIODE_VIE:
                self.vie = not self.vie
                self.client.ecrire_bit(VIE_PC, self.vie)
                self.derniere_vie = maintenant
            # état réel du moteur (lu dans l'automate)
            self.moteur, self.gestes_ok = self.client.lire_bits(MOTEUR, 2)
        except OSError:
            self.connecte = False           # automate perdu -> on réessaiera