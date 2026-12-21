"""
world.py — "mundo" de itens físicos de teste (esfera, cubo, pirâmide) que
dá pra agarrar, jogar, empurrar, puxar e amassar com a mão, em cima dos
eventos que gestures.py já detecta.

Por que isso existe: os gestos de manipulação física (agarrar, jogar,
empurrar, puxar, amassar) até agora disparavam eventos mas não tinham
"nada pra pegar" — só a esfera do holograma reagindo a pânico/garra. Sem
um alvo de verdade, dá pra testar a *detecção* do gesto, mas não como ele
*se sente* de verdade (pegar, carregar, soltar num lugar). Aqui entram
alguns itens de teste soltos no espaço só pra isso.

Decisão registrada com o usuário (docs/plano_live.html): esses itens são
formas geométricas GENÉRICAS, sem ligação nenhuma com arquivos de verdade
por enquanto — fase 2 (depois de validar os gestos) troca isso por
representações de arquivos/pastas reais do PC, com ações reais só depois
de testar em modo simulado primeiro.

Física de propósito bem simples (sem colisão entre itens, sem gravidade
"de verdade"): posição + velocidade com atrito (decaimento exponencial) e
paredes invisíveis nas bordas do espaço visível. O objetivo é *dar
feedback* (peguei / joguei / bateu na parede / amassei), não simular
física com precisão.

Uso (dentro de hand_osc.py, um World compartilhado, chamado a cada frame):
    world = World()
    ...
    hand_world = ((x - 0.5) * 4.0, (0.5 - y) * 4.0) if count > 0 else None
    events_hand0 = [e for e in gest["events"] if e.get("hand") == 0]
    world.update(dt, t_gest, hand_world, events_hand0)
    for item in world.snapshot():
        osc.send_message(f"/item/{item['idx']}/tx", item["x"])
        ...

Teste offline (sem webcam) em test_world_offline.py.
"""

import math

# --- espaço do mundo -------------------------------------------------------
# mesma escala usada no transform1 do TD pra mão: tx = (hand_x-0.5)*4 etc,
# então um item em x=0 fica no centro da tela, x=+-2 perto das bordas.
BOUNDS_X = (-2.2, 2.2)
BOUNDS_Y = (-1.6, 1.6)
BOUNDS_Z = (-1.5, 1.5)

DRAG = 2.2                  # decaimento de velocidade por segundo (maior = para mais rápido)
PICKUP_RADIUS = 0.9         # distância máx. entre mão e item pra "agarrar"/"amassar sem segurar" alcançar
THROW_SPEED_SCALE = 2.2     # converte a velocidade de tela do gesto (unid. tela/seg) em unid. de mundo/seg
PUSH_KICK_VZ = 2.0          # "empurrar": item solto ganha esse tanto de velocidade se afastando (profundidade)
PULL_STEP_DZ = 0.35         # "puxar": item segurado se aproxima esse tanto por disparo (posição direta, não
                             # velocidade -- enquanto "held" a física zera velocidade toda hora, ver update())
CRUSH_RESPAWN_DELAY = 0.8   # segundos "sumido" antes do item de teste voltar pro lugar de origem

SHAPE_SPHERE, SHAPE_BOX, SHAPE_TORUS = 0, 1, 2
SHAPE_NAMES = {SHAPE_SPHERE: "sphere", SHAPE_BOX: "box", SHAPE_TORUS: "torus"}
# nota: a ideia original era esfera/cubo/pirâmide, mas o TouchDesigner deste
# projeto usa o sistema novo de POPs (não SOP clássico) e não tem um
# primitivo de pirâmide pronto (nem conePOP nem platonicPOP existem) -- só
# deu pra confirmar spherePOP/boxPOP/torusPOP, então o 3º item virou um
# torus em vez de pirâmide. Puramente estético, não muda a física/eventos.

DEFAULT_LAYOUT = [
    (SHAPE_SPHERE, (-1.3, 0.0, 0.0)),
    (SHAPE_BOX, (0.0, 0.0, 0.0)),
    (SHAPE_TORUS, (1.3, 0.0, 0.0)),
]


class Item:
    __slots__ = ("idx", "shape", "home", "x", "y", "z", "vx", "vy", "vz", "held", "hidden_until")

    def __init__(self, idx, shape, pos):
        self.idx = idx
        self.shape = shape
        self.home = pos
        self.x, self.y, self.z = pos
        self.vx = self.vy = self.vz = 0.0
        self.held = False
        self.hidden_until = None  # None = visível; senão, timestamp de quando volta (ver "amassar")

    def respawn(self):
        self.x, self.y, self.z = self.home
        self.vx = self.vy = self.vz = 0.0
        self.held = False
        self.hidden_until = None

    def dist_to(self, wx, wy):
        return math.hypot(self.x - wx, self.y - wy)


class World:
    """Guarda os itens de teste e reage aos eventos de gesto de UMA mão
    (a mão 0 -- por enquanto só uma mão manipula item por vez, seguindo o
    próprio feedback de que os gestos são mais fáceis de usar com uma mão
    só). Chame update() uma vez por frame."""

    def __init__(self, layout=None):
        layout = layout or DEFAULT_LAYOUT
        self.items = [Item(i, shape, pos) for i, (shape, pos) in enumerate(layout)]
        self.held_idx = None

    def _held(self):
        return self.items[self.held_idx] if self.held_idx is not None else None

    def _find_nearest(self, wx, wy):
        best, best_d = None, PICKUP_RADIUS
        for it in self.items:
            if it.hidden_until is not None:
                continue
            d = it.dist_to(wx, wy)
            if d <= best_d:
                best, best_d = it, d
        return best

    def _release(self, item):
        item.held = False
        if self.held_idx == item.idx:
            self.held_idx = None

    def update(self, dt, t, hand_pos, events):
        """dt: segundos desde o frame anterior. t: relógio do gesture
        detector (mesma base de hands_lms/gestures.py). hand_pos: (wx, wy)
        em coordenadas de mundo, ou None se não tem mão visível nesse
        frame. events: eventos de gesto já filtrados pra mão 0, ex.
        [{"type": "grab"}, {"type": "throw", "dx":.., "dy":.., "speed":..}]."""

        held = self._held()

        # sem mão visível: solta o que tiver na mão em vez de deixar
        # flutuando preso pra sempre esperando um gesto que não vem
        if hand_pos is None and held is not None:
            held.vx = held.vy = held.vz = 0.0
            self._release(held)
            held = None

        for e in events:
            etype = e["type"]

            if etype == "grab" and held is None and hand_pos is not None:
                cand = self._find_nearest(*hand_pos)
                if cand is not None:
                    cand.held = True
                    self.held_idx = cand.idx
                    held = cand

            elif etype == "throw" and held is not None:
                held.vx = e.get("dx", 0.0) * THROW_SPEED_SCALE
                held.vy = e.get("dy", 0.0) * THROW_SPEED_SCALE
                held.vz = 0.0
                self._release(held)
                held = None

            elif etype == "push" and held is not None:
                held.vz = PUSH_KICK_VZ  # empurra pra "dentro da tela" (mais longe)
                held.vx = held.vy = 0.0
                self._release(held)
                held = None

            elif etype == "release" and held is not None:
                held.vx = held.vy = held.vz = 0.0  # só solta ali mesmo, sem embalo
                self._release(held)
                held = None

            elif etype == "pull" and held is not None:
                # posição direta, não velocidade: enquanto "held" o item
                # segue a mão em x/y e zera velocidade todo frame (ver
                # física abaixo), então um impulso de velocidade aqui
                # sumiria antes de fazer efeito
                held.z = max(BOUNDS_Z[0], held.z - PULL_STEP_DZ)

            elif etype == "crush":
                target = held
                if target is None and hand_pos is not None:
                    target = self._find_nearest(*hand_pos)
                if target is not None:
                    self._release(target)
                    target.vx = target.vy = target.vz = 0.0
                    target.hidden_until = t + CRUSH_RESPAWN_DELAY
                    held = None

        # física + estado de cada item
        for it in self.items:
            if it.hidden_until is not None:
                if t >= it.hidden_until:
                    it.respawn()
                continue

            if it.held and hand_pos is not None:
                it.x, it.y = hand_pos
                it.vx = it.vy = it.vz = 0.0
                continue

            decay = math.exp(-DRAG * dt)
            it.vx *= decay
            it.vy *= decay
            it.vz *= decay
            it.x += it.vx * dt
            it.y += it.vy * dt
            it.z += it.vz * dt

            # paredes invisíveis: clampa e zera a velocidade na direção da parede
            if it.x < BOUNDS_X[0] or it.x > BOUNDS_X[1]:
                it.x = max(BOUNDS_X[0], min(BOUNDS_X[1], it.x))
                it.vx = 0.0
            if it.y < BOUNDS_Y[0] or it.y > BOUNDS_Y[1]:
                it.y = max(BOUNDS_Y[0], min(BOUNDS_Y[1], it.y))
                it.vy = 0.0
            if it.z < BOUNDS_Z[0] or it.z > BOUNDS_Z[1]:
                it.z = max(BOUNDS_Z[0], min(BOUNDS_Z[1], it.z))
                it.vz = 0.0

    def snapshot(self):
        """Lista de dicts pronta pra virar mensagens OSC, uma por item."""
        out = []
        for it in self.items:
            visible = it.hidden_until is None
            out.append({
                "idx": it.idx,
                "shape": it.shape,
                "x": it.x, "y": it.y, "z": it.z,
                "held": it.held,
                "visible": visible,
                "scale": (1.15 if it.held else 1.0) if visible else 0.0,
            })
        return out
