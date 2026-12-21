"""
hand_geometry.py — funções puras de geometria de mão, compartilhadas entre
hand_osc.py e gestures.py. Nada aqui depende de câmera/OSC/MediaPipe além
dos objetos de landmark que a própria lib devolve (qualquer coisa com
.x/.y funciona, então dá pra testar com objetos falsos sem instalar nada).
"""

import math

WRIST = 0
THUMB_MCP = 2
THUMB_TIP = 4
INDEX_MCP = 5
INDEX_TIP = 8
MIDDLE_MCP = 9
MIDDLE_TIP = 12
RING_MCP = 13
RING_TIP = 16
PINKY_MCP = 17
PINKY_TIP = 20

FINGER_TIPS = (INDEX_TIP, MIDDLE_TIP, RING_TIP, PINKY_TIP)
FINGER_PIPS = (6, 10, 14, 18)  # PIP joint de cada dedo (indicador, médio, anelar, mindinho)
FINGER_MCPS = (INDEX_MCP, MIDDLE_MCP, RING_MCP, PINKY_MCP)


class EMA:
    """Suavizador exponencial simples pra não mandar valor tremido pro TD."""

    def __init__(self, alpha=0.35):
        self.alpha = alpha
        self.value = None

    def update(self, new_value):
        if self.value is None:
            self.value = new_value
        else:
            self.value = self.alpha * new_value + (1 - self.alpha) * self.value
        return self.value


def dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def hand_span(landmarks):
    """Tamanho aproximado da mão na tela (punho -> base do dedo médio),
    usado como proxy de 'distância da câmera'."""
    return dist(landmarks[WRIST], landmarks[MIDDLE_MCP])


def palm_center(landmarks):
    """Ponto central aproximado da palma (média de punho + bases dos dedos)."""
    pts = [landmarks[WRIST], landmarks[INDEX_MCP], landmarks[MIDDLE_MCP]]
    x = sum(p.x for p in pts) / len(pts)
    y = sum(p.y for p in pts) / len(pts)
    return x, y


def finger_curl(landmarks):
    """Quanto cada um dos 4 dedos (fora o polegar) está curvado: perto de 0
    = esticado, perto de 1 = bem fechado. Mesma ideia do is_fist original
    (ponta vs. junta PIP, medidas a partir do punho), só que contínua em
    vez de virar sim/não direto.

    AVISO: limiar de calibração de primeira viagem -- ver docstring do
    módulo gestures.py.
    """
    curls = []
    for tip_idx, pip_idx in zip(FINGER_TIPS, FINGER_PIPS):
        pip_d = dist(landmarks[pip_idx], landmarks[WRIST])
        tip_d = dist(landmarks[tip_idx], landmarks[WRIST])
        curl = (pip_d - tip_d) / max(pip_d, 1e-6) + 0.15
        curls.append(max(0.0, min(1.0, curl)))
    return curls


def is_fist(landmarks):
    """Punho fechado = todas as pontas dos dedos mais perto do pulso do que
    a respectiva junta PIP (heurística simples, mas funciona bem -- já
    validada ao vivo nessa mesma sessão)."""
    closed = 0
    for tip_idx, pip_idx in zip(FINGER_TIPS, FINGER_PIPS):
        if dist(landmarks[tip_idx], landmarks[WRIST]) < dist(landmarks[pip_idx], landmarks[WRIST]):
            closed += 1
    return closed >= 3  # tolera 1 dedo "escapando" da heurística


def is_open_palm(landmarks):
    """Mão bem aberta: os 4 dedos (fora o polegar) esticados."""
    return all(c < 0.3 for c in finger_curl(landmarks))


def is_claw(landmarks):
    """'A garra': dedos claramente curvados (mais que mão aberta), mas sem
    chegar a fechar num punho -- a pose de "segurar uma bola invisível"
    que o Tony faz pra puxar o Tesseract."""
    curls = finger_curl(landmarks)
    avg = sum(curls) / len(curls)
    return 0.35 <= avg <= 0.8 and not is_fist(landmarks)


def is_thumbs_up(landmarks):
    """Polegar esticado/afastado do punho, os outros 4 dedos fechados --
    o clássico gesto de 'joia'."""
    other_curls = finger_curl(landmarks)
    thumb_extended = dist(landmarks[THUMB_TIP], landmarks[WRIST]) > dist(landmarks[THUMB_MCP], landmarks[WRIST]) * 1.35
    return thumb_extended and all(c > 0.55 for c in other_curls)
