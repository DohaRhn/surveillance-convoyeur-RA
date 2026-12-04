"""
Modbus TCP minimal (sans bibliothèque) : le protocole utilisé en usine entre un PC et un automate.

Une trame Modbus TCP = en-tête MBAP (7 octets) + PDU (code fonction + données)
    En-tête : n° de transaction (2) | protocole = 0 (2) | longueur (2) | n° d'esclave (1)

On utilise 2 fonctions standard :
    0x01 = lire des bits (coils)        ex : lire l'état du moteur
    0x05 = écrire un bit (coil)         ex : mettre Cmd_Arret_Geste à 1
Ce sont les mêmes trames qu'avec un vrai automate (Schneider, Siemens, OpenPLC...).
"""
import socket
import socketserver
import struct
import threading

LIRE_BITS = 0x01
ECRIRE_BIT = 0x05


def _recevoir(sock, n):
    """Reçoit exactement n octets (TCP peut découper les messages)."""
    donnees = b""
    while len(donnees) < n:
        morceau = sock.recv(n - len(donnees))
        if not morceau:
            raise ConnectionError("connexion fermée")
        donnees += morceau
    return donnees


# ------------------------------------------------------------------
# CLIENT : le PC de vision (il envoie des commandes à l'automate)
# ------------------------------------------------------------------
class ClientModbus:
    def __init__(self, hote="127.0.0.1", port=5020, delai=0.3):
        self.hote, self.port, self.delai = hote, port, delai
        self.sock = None
        self.transaction = 0

    def connecter(self):
        self.fermer()
        self.sock = socket.create_connection((self.hote, self.port), timeout=self.delai)
        self.sock.settimeout(self.delai)

    def fermer(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    def _requete(self, pdu):
        self.transaction = (self.transaction + 1) % 65536
        entete = struct.pack(">HHHB", self.transaction, 0, len(pdu) + 1, 1)
        self.sock.sendall(entete + pdu)
        _, _, longueur, _ = struct.unpack(">HHHB", _recevoir(self.sock, 7))
        reponse = _recevoir(self.sock, longueur - 1)
        if reponse[0] & 0x80:                                   # code d'erreur Modbus
            raise IOError(f"erreur Modbus, code {reponse[1]}")
        return reponse

    def ecrire_bit(self, adresse, valeur):
        """Fonction 0x05 : valeur 0xFF00 = 1, 0x0000 = 0."""
        self._requete(struct.pack(">BHH", ECRIRE_BIT, adresse, 0xFF00 if valeur else 0x0000))

    def lire_bits(self, adresse, nombre):
        """Fonction 0x01 : retourne une liste de booléens."""
        reponse = self._requete(struct.pack(">BHH", LIRE_BITS, adresse, nombre))
        octets = reponse[2:2 + reponse[1]]
        return [bool(octets[i // 8] >> (i % 8) & 1) for i in range(nombre)]


# ------------------------------------------------------------------
# SERVEUR : l'automate (il répond aux requêtes et garde sa mémoire de bits)
# ------------------------------------------------------------------
class MemoireBits:
    def __init__(self, taille=64):
        self.bits = [False] * taille
        self.verrou = threading.Lock()

    def lire(self, adresse):
        with self.verrou:
            return self.bits[adresse]

    def ecrire(self, adresse, valeur):
        with self.verrou:
            self.bits[adresse] = bool(valeur)


def demarrer_serveur(memoire, hote="127.0.0.1", port=5020):
    """Démarre le serveur Modbus dans un fil d'exécution (thread) séparé."""

    class Gestionnaire(socketserver.BaseRequestHandler):
        def handle(self):
            while True:
                try:
                    trans, proto, longueur, esclave = struct.unpack(">HHHB", _recevoir(self.request, 7))
                    pdu = _recevoir(self.request, longueur - 1)
                except (ConnectionError, OSError):
                    return
                fonction = pdu[0]
                if fonction == ECRIRE_BIT:
                    adresse, valeur = struct.unpack(">HH", pdu[1:5])
                    memoire.ecrire(adresse, valeur == 0xFF00)
                    reponse = pdu[:5]                               # l'automate renvoie la même trame
                elif fonction == LIRE_BITS:
                    adresse, nombre = struct.unpack(">HH", pdu[1:5])
                    octets = bytearray((nombre + 7) // 8)
                    for i in range(nombre):
                        if memoire.lire(adresse + i):
                            octets[i // 8] |= 1 << (i % 8)
                    reponse = bytes([fonction, len(octets)]) + bytes(octets)
                else:
                    reponse = bytes([fonction | 0x80, 0x01])        # fonction non gérée
                self.request.sendall(struct.pack(">HHHB", trans, 0, len(reponse) + 1, esclave) + reponse)

    socketserver.ThreadingTCPServer.allow_reuse_address = True
    serveur = socketserver.ThreadingTCPServer((hote, port), Gestionnaire)
    serveur.daemon_threads = True
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    return serveur