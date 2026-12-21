"""
test_gestures_offline.py — teste manual, sem webcam nem mediapipe, só pra
garantir que gestures.py não quebra e dispara os eventos óbvios com uma
sequência de mãos "falsas" (pontos fixos, sem ruído de câmera de verdade).

NÃO substitui testar ao vivo -- os limiares (THRESH) só vão ficar
calibrados de verdade depois de testar com a mão de verdade na frente da
webcam (ver --debug-gestos no hand_osc.py). Isso aqui só prova que a
lógica roda sem exceção e que os gestos "óbvios" (mão bem aberta vs. bem
fechada, rápido vs. devagar) disparam pro lado certo.

Rodar: python test_gestures_offline.py
"""

from gestures import GestureDetector


class P:
    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x = x
        self.y = y


def make_hand(cx, cy, finger_pip_r=0.13, finger_tip_r=0.20, thumb_tip_r=0.10, thumb_mcp_r=0.05):
    """21 landmarks 'falsos' em torno de (cx, cy). finger_tip_r > finger_pip_r
    = dedos esticados (mão aberta); finger_tip_r bem menor que finger_pip_r
    = punho fechado."""
    mcp_r = 0.09
    pts = [None] * 21
    pts[0] = P(cx, cy)  # wrist
    pts[1] = P(cx - 0.03, cy - 0.02)
    pts[2] = P(cx - thumb_mcp_r, cy - thumb_mcp_r * 0.4)  # thumb mcp
    pts[3] = P(cx - thumb_tip_r * 0.7, cy - thumb_tip_r * 0.3)
    pts[4] = P(cx - thumb_tip_r, cy - thumb_tip_r * 0.4)  # thumb tip
    # 4 dedos (indicador, médio, anelar, mindinho), cada um "reto pra cima"
    # com um leque horizontal só pra não ficarem sobrepostos
    finger_defs = [(5, 6, 7, 8, -0.03), (9, 10, 11, 12, -0.01), (13, 14, 15, 16, 0.01), (17, 18, 19, 20, 0.03)]
    for mcp_i, pip_i, dip_i, tip_i, dx in finger_defs:
        pts[mcp_i] = P(cx + dx, cy - mcp_r)
        pts[pip_i] = P(cx + dx, cy - finger_pip_r)
        pts[dip_i] = P(cx + dx, cy - (finger_pip_r + finger_tip_r) / 2)
        pts[tip_i] = P(cx + dx, cy - finger_tip_r)
    return pts


OPEN = dict(finger_pip_r=0.13, finger_tip_r=0.20, thumb_tip_r=0.10)
FIST = dict(finger_pip_r=0.11, finger_tip_r=0.05, thumb_tip_r=0.06, thumb_mcp_r=0.05)
CLAW = dict(finger_pip_r=0.13, finger_tip_r=0.11, thumb_tip_r=0.10)


def run(name, frames):
    """frames: lista de (t, hands_lms). Roda e imprime todo evento disparado."""
    print(f"\n=== {name} ===")
    det = GestureDetector()
    fired = []
    for t, hands in frames:
        out = det.update(hands, t)
        for e in out["events"]:
            print(f"  t={t:5.2f}  evento: {e}")
            fired.append(e["type"])
        if out["panic"]:
            print(f"  t={t:5.2f}  (pânico ativo)")
    print(f"  -> disparou: {sorted(set(fired)) or '(nada)'}")
    return fired


# 1) mão parada, fecha o punho -> "grab"
frames = []
for i in range(6):
    frames.append((i * 0.05, [make_hand(0.5, 0.5, **OPEN)]))
for i in range(6, 14):
    frames.append((i * 0.05, [make_hand(0.5, 0.5, **FIST)]))
fired1 = run("agarrar (mão parada fecha o punho)", frames)
assert "grab" in fired1, "esperava 'grab' disparar"

# 2) punho fechado, swipe rápido pra direita, solta no fim -> "throw"
# (nota: o punho precisa ficar "formado" por >= 3 frames antes -- e a mão
# precisa ficar "aberta" por >= 3 frames depois -- pra passar do debounce
# que existe justamente pra ignorar tremor de 1 frame só; um gesto de
# verdade sempre dura mais que isso, então não é um problema real, só
# uma particularidade de como o teste sintético precisa ser montado)
frames = []
for i in range(6):
    frames.append((i * 0.03, [make_hand(0.3, 0.5, **FIST)]))
for i in range(6, 10):
    x = 0.3 + (i - 5) * 0.15  # anda rápido: 0.15 de tela por frame de 30ms
    frames.append((i * 0.03, [make_hand(x, 0.5, **FIST)]))
for i in range(10, 14):
    frames.append((i * 0.03, [make_hand(0.9, 0.5, **OPEN)]))  # solta rápido no fim, mão bem aberta, segura alguns frames
fired2 = run("jogar (punho + swipe rápido + solta)", frames)
assert "throw" in fired2, "esperava 'throw' disparar"

# 3) pinça fechando muito rápido -> "crush"
frames = []


def hand_with_pinch(cx, cy, pinch_open):
    """pinch_open=True: polegar e indicador afastados. False: colados."""
    h = make_hand(cx, cy, **OPEN)
    if not pinch_open:
        h[4].x, h[4].y = h[8].x, h[8].y  # gruda a ponta do polegar na ponta do indicador
    return h


for i in range(4):
    frames.append((i * 0.03, [hand_with_pinch(0.5, 0.5, True)]))
for i in range(4, 6):
    frames.append((i * 0.03, [hand_with_pinch(0.5, 0.5, False)]))
fired3 = run("amassar (pinça fechando rápido)", frames)
assert "crush" in fired3, "esperava 'crush' disparar"

# 4) duas mãos abertas e paradas por >1s -> "panic_on"; depois uma agarra -> "panic_off"
frames = []
t = 0.0
for i in range(40):
    t = i * 0.05
    frames.append((t, [make_hand(0.35, 0.5, **OPEN), make_hand(0.65, 0.5, **OPEN)]))
for i in range(6):
    t += 0.05
    frames.append((t, [make_hand(0.35, 0.5, **FIST), make_hand(0.65, 0.5, **OPEN)]))
fired4 = run("pânico liga e desliga", frames)
assert "panic_on" in fired4, "esperava 'panic_on' disparar"
assert "panic_off" in fired4, "esperava 'panic_off' disparar depois do agarrar"

# 5) duas mãos se aproximando rápido até quase encostar -> "clap"
frames = []
for i in range(10):
    t = i * 0.03
    gap = 0.3 - i * 0.03
    frames.append((t, [make_hand(0.5 - gap / 2, 0.5, **OPEN), make_hand(0.5 + gap / 2, 0.5, **OPEN)]))
fired5 = run("bater palma (mãos se aproximando rápido)", frames)
assert "clap" in fired5, "esperava 'clap' disparar"

# 6) dois "agarrar" seguidos rápido -> "doubletap"
frames = []
t = 0.0
for i in range(6):
    t = i * 0.05
    frames.append((t, [make_hand(0.5, 0.5, **OPEN)]))
for i in range(6, 10):
    t = i * 0.05
    frames.append((t, [make_hand(0.5, 0.5, **FIST)]))
for i in range(10, 16):
    t = i * 0.05
    frames.append((t, [make_hand(0.5, 0.5, **OPEN)]))
for i in range(16, 20):
    t = i * 0.05
    frames.append((t, [make_hand(0.5, 0.5, **FIST)]))
fired6 = run("doubletap (dois agarrar seguidos)", frames)
assert "doubletap" in fired6, "esperava 'doubletap' disparar"

# 7) a garra: forma intermediária mantida parada, depois fecha rápido -> "claw_snap"
# (heurística mais sensível a calibrar -- só reporta, não falha o teste se não disparar)
frames = []
t = 0.0
for i in range(50):
    t = i * 0.05
    frames.append((t, [make_hand(0.5, 0.5, **CLAW)]))
for i in range(50, 54):
    t += 0.05
    frames.append((t, [make_hand(0.5, 0.5, **FIST)]))
fired7 = run("a garra + snap (heurística sensível -- calibrar ao vivo)", frames)
print(f"  claw_snap disparou: {'claw_snap' in fired7} (esperado, mas depende de calibração fina -- ver THRESH)")

# 8) punho fechado e parado por > core_trigger_hold_seconds -> "core_trigger"
# (fase 10: gatilho de gesto pro núcleo -- ver pc_actions.py)
frames = []
for i in range(6):
    frames.append((i * 0.05, [make_hand(0.5, 0.5, **OPEN)]))
for i in range(6, 45):  # fecha o punho e segura por ~2s (39 frames * 0.05s)
    frames.append((i * 0.05, [make_hand(0.5, 0.5, **FIST)]))
fired8 = run("gatilho do núcleo (punho fechado e parado ~2s)", frames)
assert "core_trigger" in fired8, "esperava 'core_trigger' disparar"
assert "core_trigger" not in fired1, "punho seguido por pouco tempo (teste 1) não devia disparar o gatilho"

print("\nTODOS OS ASSERTS PASSARAM -- lógica roda sem exceção e os gestos básicos disparam.")
