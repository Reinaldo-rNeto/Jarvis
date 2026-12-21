"""
gestures.py — detector de gestos discretos ("aconteceu": agarrar, jogar,
puxar, amassar, girar, bater palma, a garra, joia, pânico...) em cima dos
canais contínuos que o hand_osc.py já calcula.

Por que isso não dá pra ler de um frame só: um gesto de movimento (jogar,
amassar, girar, a garra) só existe olhando a *variação* ao longo de uma
fração de segundo -- não uma foto parada. O MediaPipe Gesture Recognizer
pronto só reconhece poses estáticas (ver docs/plano.html seção 05), então
pra esses aqui a gente calcula a própria velocidade suavizada (EMA) frame
a frame, em vez de guardar histórico bruto -- mais simples de acertar e
já é o suficiente pro que precisamos.

AVISO IMPORTANTE: os limiares em THRESH abaixo são um primeiro palpite pra
deixar a lógica plausível -- ainda NÃO foram calibrados numa webcam de
verdade. Roda com --debug-gestos (ver hand_osc.py) pra ver os números reais
de velocidade/curl saindo da sua mão e ajusta as constantes aqui conforme
o que sentir "tarde demais" ou "dispara sem querer".
"""

import math

from hand_geometry import (
    EMA,
    THUMB_TIP,
    INDEX_TIP,
    dist,
    hand_span,
    palm_center,
    is_fist,
    is_claw,
    is_open_palm,
    is_thumbs_up,
)

THRESH = {
    "cooldown": 0.5,             # tempo mínimo entre dois disparos do mesmo gesto (evita metralhar evento)
    "fist_debounce_frames": 3,   # frames seguidos concordando antes de aceitar troca aberto<->fechado (contra tremor)
    "grab_max_speed": 0.6,       # mão quase parada (tela/seg) pra fechar o punho contar como "agarrar"
    "throw_min_speed": 1.8,      # velocidade no instante de abrir a mão pra contar como "jogar"
    "push_min_speed": 0.9,       # velocidade de soltar mais devagar que "jogar" ainda conta como "empurrar"
    "pull_scale_rate": 1.0,      # crescimento de hand/scale por segundo, com punho fechado, pra "puxar pra si"
    "crush_pinch_rate": -2.5,    # velocidade de fechamento da pinça JÁ SUAVIZADA (negativa = fechando) pra "amassar"
    "clap_max_dist": 0.07,       # distância entre as duas mãos pra contar "bateram palma"
    "clap_close_speed": 0.5,     # velocidade de aproximação (tela/seg) exigida -- distingue de "já estavam paradas juntas"
    "claw_hold_seconds": 1.6,    # tempo segurando a garra parada antes do "snap" valer (filmes usam ~2s)
    "claw_still_speed": 0.55,    # velocidade máxima durante o hold pra ainda contar como "parado"
    "updown_min_speed": 0.8,     # velocidade vertical sustentada pra contar subir/descer
    "panic_hold_seconds": 1.0,   # quanto tempo com as duas mãos abertas e paradas pra travar o pânico
    "panic_max_speed": 0.35,
    "doubletap_window": 0.6,     # janela entre dois "agarrar" seguidos pra virar "doubletap" (abrir app)
    "core_trigger_hold_seconds": 1.5,  # punho fechado e parado por esse tempo = gatilho pro núcleo (fase 10)
    "core_trigger_still_speed": 0.45,  # velocidade máxima durante o hold pra ainda contar como "parado"
}

# AVISO 2 (depois do 1o teste ao vivo): a primeira rodada mostrou grab/release
# "piscando" em loop com a mão parada -- o punho fechado/aberto tremia de
# frame a frame por ruído normal de câmera, sem nada segurando esse estado.
# Duas correções entraram por causa disso: (1) fist_debounce_frames exige
# alguns frames seguidos concordando antes de aceitar a troca; (2) o pinch
# usado pro cálculo de velocidade agora é suavizado (EMA) antes de
# diferenciar, não o valor cru -- ruído de landmark vira menos "amassar"
# fantasma. Ainda pode precisar mais ajuste; usa --debug-gestos (agora
# imprime speed/pinch/fist_raw periodicamente) pra ver os números de verdade.


class _HandTrack:
    """Histórico curto (só o necessário: último frame + velocidade
    suavizada) de UMA mão."""

    def __init__(self):
        self.t = None
        self.x = self.y = self.span = self.pinch = None
        self.vx = EMA(0.35)
        self.vy = EMA(0.35)
        self.vscale = EMA(0.35)
        self.vpinch = EMA(0.35)
        self.pinch_smooth = EMA(0.4)  # suaviza o VALOR do pinch antes de diferenciar (menos ruído amplificado)
        self.fist_prev = False
        self.claw_t0 = None
        self.fist_hold_t0 = None
        self._cooldowns = {}
        self._peak_speed = 0.0  # maior velocidade vista enquanto o punho tá fechado (ver uso no release)
        # debounce do punho: exige N frames seguidos concordando antes de
        # aceitar a troca (ver AVISO 2 no topo do arquivo)
        self._fist_stable = False
        self._fist_candidate = False
        self._fist_streak = 0
        self.last_debug = {}

    def ready(self, name, t, cooldown=None):
        cooldown = THRESH["cooldown"] if cooldown is None else cooldown
        if t - self._cooldowns.get(name, -999) >= cooldown:
            self._cooldowns[name] = t
            return True
        return False

    def speed(self):
        vx = self.vx.value or 0.0
        vy = self.vy.value or 0.0
        return math.hypot(vx, vy)

    def _debounced_fist(self, raw_fist):
        if raw_fist == self._fist_candidate:
            self._fist_streak += 1
        else:
            self._fist_candidate = raw_fist
            self._fist_streak = 1
        if self._fist_streak >= THRESH["fist_debounce_frames"]:
            self._fist_stable = raw_fist
        return self._fist_stable

    def update(self, landmarks, t):
        x, y = palm_center(landmarks)
        span = hand_span(landmarks)
        pinch_raw = dist(landmarks[THUMB_TIP], landmarks[INDEX_TIP]) / max(span, 1e-4)
        pinch = self.pinch_smooth.update(pinch_raw)  # já suavizado -- ver AVISO 2
        fist_raw = is_fist(landmarks)
        fist = self._debounced_fist(fist_raw)
        claw = is_claw(landmarks)
        open_palm = is_open_palm(landmarks)
        thumbs_up = is_thumbs_up(landmarks)

        events = {"pos": (x, y), "open_palm": open_palm, "claw_charge": 0.0}
        speed = 0.0
        vpinch = 0.0

        if self.t is not None:
            dt = max(t - self.t, 1e-3)
            vx = self.vx.update((x - self.x) / dt)
            vy = self.vy.update((y - self.y) / dt)
            vscale = self.vscale.update((span - self.span) / dt)
            vpinch = self.vpinch.update((pinch - self.pinch) / dt)
            speed = math.hypot(vx, vy)

            # --- agarrar: fecha o punho quase parado ---
            if fist and not self.fist_prev and speed < THRESH["grab_max_speed"]:
                if self.ready("grab", t):
                    events["grab"] = True

            # --- jogar / empurrar / soltar: mesma transição (punho -> mão
            # aberta), o que diferencia é a velocidade no instante do
            # release. Usa o PICO de velocidade visto enquanto o punho
            # esteve fechado (self._peak_speed), não só a velocidade deste
            # frame -- o debounce (fist_debounce_frames) atrasa em uns
            # frames o momento em que "abriu a mão" é confirmado, e nesse
            # meio tempo a mão pode já ter desacelerado; sem isso, um
            # arremesso rápido de verdade acabava classificado como
            # "empurrar" só por causa do atraso do debounce. ---
            release_speed = max(speed, self._peak_speed)
            if self.fist_prev and not fist:
                if release_speed >= THRESH["throw_min_speed"]:
                    if self.ready("throw", t):
                        events["throw"] = {"dx": vx, "dy": vy, "speed": release_speed}
                elif release_speed >= THRESH["push_min_speed"]:
                    if self.ready("push", t):
                        events["push"] = True
                else:
                    if self.ready("release", t):
                        events["release"] = True

            # atualiza o pico DEPOIS de usar (senão zeraria antes de classificar)
            self._peak_speed = max(self._peak_speed, speed) if fist else 0.0

            # --- puxar pra si: punho fechado + "distância da câmera" (scale) crescendo rápido ---
            if fist and vscale >= THRESH["pull_scale_rate"]:
                if self.ready("pull", t):
                    events["pull"] = True

            # --- amassar: pinça fechando muito rápido (não gradual) --
            # exclui o punho fechando: formar um punho também aproxima
            # polegar e indicador, e isso não é "amassar". Usa fist_raw
            # (não o debounced) aqui de propósito: durante os poucos frames
            # em que o debounce ainda não confirmou o punho, a forma crua
            # já é suficiente pra saber que não é uma pinça de verdade ---
            if vpinch <= THRESH["crush_pinch_rate"] and not fist_raw:
                if self.ready("crush", t):
                    events["crush"] = True

            # --- subir / descer sustentado ---
            if abs(vy) >= THRESH["updown_min_speed"] and abs(vy) > abs(vx):
                name = "up" if vy < 0 else "down"
                if self.ready(name, t, cooldown=0.8):
                    events[name] = True

            # --- a garra: forma sustentada e parada por X segundos vira
            # "carregada"; fechar rápido pra punho nesse estado = "snap" ---
            if claw and speed < THRESH["claw_still_speed"]:
                if self.claw_t0 is None:
                    self.claw_t0 = t
                held = t - self.claw_t0
            else:
                held = 0.0
                if not (fist and not self.fist_prev):
                    self.claw_t0 = None

            events["claw_charge"] = min(1.0, held / THRESH["claw_hold_seconds"])
            if held >= THRESH["claw_hold_seconds"] and fist and not self.fist_prev:
                if self.ready("claw_snap", t, cooldown=1.0):
                    events["claw_snap"] = True
                self.claw_t0 = None

            # --- joia parada = tira print ---
            if thumbs_up and speed < 0.5:
                if self.ready("thumbsup", t, cooldown=1.2):
                    events["thumbsup"] = True

            # --- gatilho pro núcleo (fase 10): punho fechado e parado por
            # THRESH["core_trigger_hold_seconds"] -- intencionalmente distinto
            # do "agarrar" (que é só a transição abrir->fechar, usado pra
            # manipular os itens de teste em world.py) e do "a garra" (que
            # exige a mão em forma de garra, não punho fechado). Segurar o
            # punho parado é um gesto "quieto" que não se parece com nenhum
            # outro já mapeado, bom pra não disparar o núcleo sem querer. ---
            if fist and speed < THRESH["core_trigger_still_speed"]:
                if self.fist_hold_t0 is None:
                    self.fist_hold_t0 = t
                held_core = t - self.fist_hold_t0
            else:
                held_core = 0.0
                self.fist_hold_t0 = None
            events["core_trigger_charge"] = min(1.0, held_core / THRESH["core_trigger_hold_seconds"])
            if held_core >= THRESH["core_trigger_hold_seconds"]:
                if self.ready("core_trigger", t, cooldown=2.5):
                    events["core_trigger"] = True

        self.last_debug = {
            "speed": round(speed, 3),
            "pinch": round(pinch, 3),
            "vpinch": round(vpinch, 3),
            "fist_raw": fist_raw,
            "fist": fist,
            "claw_charge": round(events["claw_charge"], 2),
        }

        self.fist_prev = fist
        self.t, self.x, self.y, self.span, self.pinch = t, x, y, span, pinch
        return events


class GestureDetector:
    """Junta as duas mãos: eventos individuais (agarrar, jogar, ...) +
    gestos que só existem com as duas mãos (girar, afastar/bater palma,
    pânico) + o "doubletap" genérico (dois agarrar seguidos = abrir algo).

    Uso: chama update(hands_lms, t) uma vez por frame, com `t` em segundos
    (mesma base de tempo o tempo todo, ex. time.time() - start_t) e
    `hands_lms` = a lista de mãos que o MediaPipe devolveu nesse frame
    (0, 1 ou 2 mãos, cada uma é a lista de 21 landmarks). Devolve um dict:
        {"events": [ {"type": "throw", "hand": 0, "dx":.., ...}, ... ],
         "continuous": {"claw_charge_0": 0.4, "rotate_delta_deg": 1.2},
         "debug": {"hand0": {"speed":.., "pinch":.., "fist_raw":.., "fist":.., ...}},
         "panic": True/False}
    """

    def __init__(self):
        self.hands = [_HandTrack(), _HandTrack()]
        self._prev_angle = None
        self._prev_two_hand_dist = None
        self._prev_two_hand_t = None
        self._panic = False
        self._panic_still_t0 = None
        self._last_grab_t = -999.0

    def update(self, hands_lms, t):
        out = {"events": [], "continuous": {}, "debug": {}}
        per_hand = []

        for i, lms in enumerate(hands_lms[:2]):
            ev = self.hands[i].update(lms, t)
            per_hand.append(ev)
            for name in ("grab", "throw", "push", "release", "pull", "crush",
                         "up", "down", "claw_snap", "thumbsup", "core_trigger"):
                if ev.get(name):
                    payload = ev[name] if isinstance(ev[name], dict) else {}
                    out["events"].append({"type": name, "hand": i, **payload})
            out["continuous"][f"claw_charge_{i}"] = ev.get("claw_charge", 0.0)
            out["continuous"][f"core_trigger_charge_{i}"] = ev.get("core_trigger_charge", 0.0)
            out["debug"][f"hand{i}"] = self.hands[i].last_debug

        if len(hands_lms) == 2:
            x0, y0 = per_hand[0]["pos"]
            x1, y1 = per_hand[1]["pos"]
            hd = math.hypot(x1 - x0, y1 - y0)
            angle = math.atan2(y1 - y0, x1 - x0)

            if self._prev_angle is not None:
                delta = angle - self._prev_angle
                delta = (delta + math.pi) % (2 * math.pi) - math.pi  # evita salto na virada +-180
                out["continuous"]["rotate_delta_deg"] = math.degrees(delta)
            self._prev_angle = angle

            if self._prev_two_hand_dist is not None and self._prev_two_hand_t is not None:
                dt2 = max(t - self._prev_two_hand_t, 1e-3)
                closing_speed = (self._prev_two_hand_dist - hd) / dt2
                if (hd <= THRESH["clap_max_dist"]
                        and closing_speed >= THRESH["clap_close_speed"]
                        and self.hands[0].ready("clap", t, cooldown=0.8)):
                    out["events"].append({"type": "clap"})
            self._prev_two_hand_dist = hd
            self._prev_two_hand_t = t

            both_open = per_hand[0]["open_palm"] and per_hand[1]["open_palm"]
            both_still = self.hands[0].speed() < THRESH["panic_max_speed"] and self.hands[1].speed() < THRESH["panic_max_speed"]
            if both_open and both_still:
                if self._panic_still_t0 is None:
                    self._panic_still_t0 = t
                elif not self._panic and t - self._panic_still_t0 >= THRESH["panic_hold_seconds"]:
                    self._panic = True
                    out["events"].append({"type": "panic_on"})
            else:
                self._panic_still_t0 = None
        else:
            self._prev_angle = None
            self._prev_two_hand_dist = None
            self._prev_two_hand_t = None

        # doubletap: dois "agarrar" (em qualquer mão) dentro de uma janela curta
        for e in list(out["events"]):
            if e["type"] == "grab":
                if t - self._last_grab_t <= THRESH["doubletap_window"]:
                    out["events"].append({"type": "doubletap"})
                self._last_grab_t = t

        # sair do pânico exige um "agarrar" claro depois de já estar em pânico
        # (ação intencional pra destravar, não sem querer)
        if self._panic and any(e["type"] == "grab" for e in out["events"]):
            self._panic = False
            out["events"].append({"type": "panic_off"})

        out["panic"] = self._panic
        return out
