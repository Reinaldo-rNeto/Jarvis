"""
hand_osc.py — rastreamento de mão (MediaPipe Tasks) -> OSC para o TouchDesigner.

Mesma ideia do Retrolens (github.com/syahdanfx/Retrolens): webcam + MediaPipe
lendo os 21 landmarks de cada mão. A diferença é que aqui, em vez de desenhar
um filtro na tela, a gente extrai um punhado de valores contínuos e eventos
discretos e manda tudo via OSC pro TouchDesigner (OSC In CHOP).

NOTA DE VERSÃO: a API antiga (`mp.solutions.hands`) foi removida do pacote
`mediapipe` a partir da 0.10.31 — não tem mais como instalar ela em Python
novo (3.13+). Este script usa a API nova, "MediaPipe Tasks"
(`mp.tasks.vision.HandLandmarker`), que é a suportada hoje em qualquer
mediapipe >= 0.10.30. Ela baixa um arquivo de modelo (.task) sozinha na
primeira execução (~ alguns MB) e guarda em `models/hand_landmarker.task`.

Endereços OSC enviados (todo frame que tiver pelo menos uma mão):
    /hand/present   0 ou 1              -> tem mão visível?
    /hand/x         0.0-1.0             -> posição X da mão principal (espelhada, natural pra quem olha a tela)
    /hand/y         0.0-1.0             -> posição Y da mão principal (0 = topo)
    /hand/scale     ~0.0-1.0            -> proxy de "distância" da câmera (mão maior na tela = mais perto = valor maior)
    /hand/pinch     0.0-1.0             -> 0 = polegar e indicador colados, 1 = bem abertos
    /hand/fist      0 ou 1              -> mão fechada (punho)
    /hands/count    0, 1 ou 2           -> quantas mãos detectadas
    /hands/spread   0.0-1.0             -> distância normalizada entre as duas mãos (só com 2 mãos)
    /hands/rotate_delta_deg  float      -> variação do ângulo entre as duas mãos desde o frame anterior (girar)
    /gesture/claw_charge     0.0-1.0    -> progresso segurando "a garra" parada até o "snap" valer

Gestos discretos (NOVO -- ver gestures.py e docs/plano.html seção 05):
cada um manda /gesture/<nome> com um CONTADOR (1, 2, 3, ...) que incrementa
a cada disparo -- não um pulso 0/1. Do lado do TouchDesigner, o jeito certo
de reagir é detectar MUDANÇA de valor (ex. CHOP Execute on Value Change),
não "== 1". Gestos com direção/velocidade mandam campos extras logo depois:
    /gesture/grab, /gesture/release, /gesture/push, /gesture/pull
    /gesture/throw            (+ /gesture/throw_dx, throw_dy, throw_speed)
    /gesture/crush
    /gesture/up, /gesture/down
    /gesture/clap
    /gesture/claw_snap
    /gesture/thumbsup         -> aciona print de tela (ver pc_actions.py)
    /gesture/doubletap        -> aciona abrir o Chrome (ver pc_actions.py)
    /gesture/core_trigger     -> punho fechado e parado ~1.5s: manda comando pro núcleo (ver pc_actions.py)
    /gesture/core_trigger_charge  0.0-1.0  -> progresso segurando o punho até o gatilho do núcleo valer
    /gesture/panic            -> 0 ou 1 (não é contador -- é estado: liga/desliga ações de PC)

Itens: FASE 2 (padrão, ver world_fs.py) navega pastas/arquivos REAIS do PC
com gesto -- pasta=esfera(0), arquivo=cubo(1), botão "◀ voltar"=torus(2)
quando fora da raiz. Entrar numa pasta = segurar parado (core_trigger) em
cima dela; agarrar o botão de voltar sobe um nível; amassar (crush) é
SEMPRE dry-run (nunca apaga de verdade); segurar parado num arquivo abre
ele de verdade (os.startfile). Use --legacy-shapes pra voltar às 3 formas
genéricas da fase 1 (world.py), sem ligação com arquivo nenhum. Cada item
N (0, 1, 2) manda, todo frame:
    /item/N/shape   0/1/2       -> esfera/cubo/torus (pasta/arquivo/voltar na fase 2)
    /item/N/tx, ty, tz  float   -> posição no mundo (mesma escala do tx/ty do holograma)
    /item/N/held    0 ou 1      -> tá na mão agora?
    /item/N/scale   float       -> 0 = escondido (slot vazio ou "amassado"), senão ~1.0-1.15
    /item/N/name    string      -> nome do arquivo/pasta (fase 2; TD ainda não exibe como texto)
    /item/N/is_folder 0 ou 1    -> fase 2: é pasta?
    /item/N/is_back   0 ou 1    -> fase 2: é o botão de voltar?

Todos os valores contínuos passam por um suavizador (EMA) antes de sair,
pra não chegar tremido no TD.

Câmera compartilhada com o TouchDesigner (NOVO -- ver ndi_out.py e
[[Jarvis-Holograma - Decisoes do Projeto]] Decisão 5): só um processo
consegue abrir a webcam por vez, e é ESTE script que precisa dela de
verdade (MediaPipe). Com --ndi-out, cada frame também é publicado como
uma fonte de vídeo NDI local -- no TouchDesigner, um NDI In TOP lê esse
stream pro fundo do holograma, em vez do videodevin1 tentar abrir a
câmera direto (que ia falhar/ficar preto enquanto este script roda).

Uso:
    pip install -r requirements.txt
    python hand_osc.py                      # webcam 0, manda pra 127.0.0.1:9001, com preview
    python hand_osc.py --no-preview          # sem janela de preview (mais leve)
    python hand_osc.py --camera 1 --port 9001 --host 127.0.0.1
    python hand_osc.py --debug-gestos        # imprime no console cada gesto detectado (pra calibrar os limiares)
    python hand_osc.py --enable-pc-actions   # liga de verdade print de tela / abrir Chrome / núcleo (padrão: só simula)
    python hand_osc.py --enable-pc-actions --nucleo-command "que horas são?"  # texto mandado pro núcleo no gesto core_trigger
    python hand_osc.py --ndi-out             # também publica o vídeo como fonte NDI "JarvisHolograma" (precisa de ndi-python)
    python hand_osc.py --ndi-out --ndi-name OutroNome

Pressione 'q' com a janela de preview em foco pra sair.
"""

import argparse
import math
import os
import time
import urllib.request

import cv2
import mediapipe as mp
from pythonosc.udp_client import SimpleUDPClient

from hand_geometry import EMA, WRIST, THUMB_TIP, INDEX_TIP, dist, hand_span, palm_center, is_fist
from gestures import GestureDetector
from pc_actions import ActionExecutor
from world import World
from world_fs import FSWorld
from ndi_out import NdiVideoSender

BaseOptions = mp.tasks.BaseOptions
HandLandmarker = mp.tasks.vision.HandLandmarker
HandLandmarkerOptions = mp.tasks.vision.HandLandmarkerOptions
VisionRunningMode = mp.tasks.vision.RunningMode

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/latest/hand_landmarker.task"
)
MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "hand_landmarker.task")

# conexões do esqueleto da mão (mesmas 21 juntas de sempre), só pra desenhar
# no preview — a API nova não vem mais com drawing_utils embutido.
HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),          # polegar
    (0, 5), (5, 6), (6, 7), (7, 8),          # indicador
    (5, 9), (9, 10), (10, 11), (11, 12),     # médio
    (9, 13), (13, 14), (14, 15), (15, 16),   # anelar
    (13, 17), (17, 18), (18, 19), (19, 20),  # mindinho
    (0, 17),                                 # base da palma
)


def draw_landmarks(frame, landmarks):
    h, w = frame.shape[:2]
    pts = [(int(lm.x * w), int(lm.y * h)) for lm in landmarks]
    for a, b in HAND_CONNECTIONS:
        cv2.line(frame, pts[a], pts[b], (0, 200, 0), 2)
    for x, y in pts:
        cv2.circle(frame, (x, y), 4, (0, 255, 0), -1)


def open_camera(index):
    """No Windows, tanto MSMF quanto DSHOW às vezes "abrem" a câmera
    (isOpened() == True) mas depois nunca conseguem de fato entregar um
    frame — geralmente porque outro programa (Teams, navegador, Discord,
    app da Câmera do Windows...) já está segurando o dispositivo. Por isso
    não basta checar isOpened(): a gente tenta ler um frame de verdade antes
    de aceitar o backend, e só passa pro próximo se isso falhar."""
    for backend in (cv2.CAP_MSMF, cv2.CAP_DSHOW, cv2.CAP_ANY):
        cap = cv2.VideoCapture(index, backend)
        if not cap.isOpened():
            cap.release()
            continue
        ok = False
        for _ in range(5):
            ok, _ = cap.read()
            if ok:
                break
        if ok:
            return cap
        cap.release()
    return None


def ensure_model():
    if os.path.exists(MODEL_PATH):
        return
    os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
    print(f"[hand_osc] baixando modelo do MediaPipe Hand Landmarker (uma vez só)...\n  {MODEL_URL}")
    urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)
    print(f"[hand_osc] modelo salvo em {MODEL_PATH}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--camera", type=int, default=0, help="índice da webcam (default 0)")
    ap.add_argument("--host", default="127.0.0.1", help="host do TouchDesigner (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=9001, help="porta do OSC In CHOP no TD (default 9001)")
    ap.add_argument("--no-preview", action="store_true", help="não abrir janela de preview da webcam")
    ap.add_argument("--max-hands", type=int, default=2, help="máximo de mãos rastreadas (default 2)")
    ap.add_argument("--debug-gestos", action="store_true", help="imprime no console cada gesto discreto detectado (pra calibrar THRESH em gestures.py)")
    ap.add_argument("--enable-pc-actions", action="store_true", help="liga de verdade as ações de PC (print de tela, abrir Chrome). Sem essa flag, só simula e imprime no console.")
    ap.add_argument("--launch-app", default="chrome", help="só usado no rótulo do log do gesto 'doubletap' por enquanto (default: chrome)")
    ap.add_argument("--nucleo-command", default=None,
                     help="texto mandado pro núcleo (jarvis ask ...) quando o gesto 'core_trigger' dispara "
                          "(punho fechado e parado ~1.5s) longe de qualquer item de arquivo/pasta. Sem entrada "
                          "de voz ainda (fase 6), então é um texto fixo -- default: mensagem de teste.")
    ap.add_argument("--fs-root", default=None,
                     help="pasta real do PC onde a Fase 2 (navegação de arquivos) começa -- default: Desktop "
                          "do usuário. Só vale se --legacy-shapes não estiver ligado.")
    ap.add_argument("--legacy-shapes", action="store_true",
                     help="usa as 3 formas genéricas da fase 1 (world.py) em vez da navegação de arquivos reais "
                          "da fase 2 (world_fs.py) -- útil pra testar só os gestos sem tocar em arquivo nenhum.")
    ap.add_argument("--ndi-out", action="store_true",
                     help="publica o vídeo da webcam como fonte NDI local (ver ndi_out.py) pro TouchDesigner "
                          "usar de fundo do holograma via NDI In TOP, em vez de tentar abrir a câmera direto "
                          "(videodevin1) -- resolve o conflito de só um processo poder ler a câmera por vez. "
                          "Precisa de 'pip install ndi-python' (e possivelmente o NDI Tools -- "
                          "https://ndi.video/tools/).")
    ap.add_argument("--ndi-name", default="JarvisHolograma",
                     help="nome da fonte NDI publicada com --ndi-out (default: JarvisHolograma) -- é esse nome "
                          "que aparece no NDI In TOP do TouchDesigner.")
    args = ap.parse_args()

    ensure_model()

    osc = SimpleUDPClient(args.host, args.port)

    options = HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=MODEL_PATH),
        running_mode=VisionRunningMode.VIDEO,
        num_hands=args.max_hands,
        min_hand_detection_confidence=0.6,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )

    cap = open_camera(args.camera)
    if cap is None:
        raise SystemExit(
            f"Não consegui abrir a webcam {args.camera} com nenhum backend (MSMF/DSHOW/padrão). "
            "Tente outro --camera (0, 1, ...), feche outros apps que possam estar usando a câmera "
            "(Teams, navegador, etc.) e confira em Configurações > Privacidade > Câmera se apps de "
            "desktop têm permissão."
        )

    ema_x = EMA()
    ema_y = EMA()
    ema_scale = EMA()
    ema_pinch = EMA()
    ema_spread = EMA()

    detector = GestureDetector()
    actions = ActionExecutor(enabled=args.enable_pc_actions, launch_app=args.launch_app, nucleo_command=args.nucleo_command)
    if args.legacy_shapes:
        world = World()  # fase 1: 3 formas genéricas (esfera/cubo/pirâmide), sem ligação com arquivo nenhum
        using_fs_nav = False
    else:
        world = FSWorld(root_dir=args.fs_root, on_action=lambda msg: print(f"[fase2] {msg}"))  # fase 2: navegação real
        using_fs_nav = True
    gesture_counters = {}

    print(f"[hand_osc] mandando OSC pra {args.host}:{args.port} — Ctrl+C ou 'q' na janela pra sair")
    if not args.enable_pc_actions:
        print("[hand_osc] ações de PC em modo SIMULADO (só imprime no console) — usa --enable-pc-actions pra valer")
    if using_fs_nav:
        print(f"[hand_osc] Fase 2 -- navegando a partir de: {world.root_dir} "
              f"(amassar sempre em dry-run; use --legacy-shapes pras formas genéricas da fase 1)")

    ndi_sender = NdiVideoSender(args.ndi_name) if args.ndi_out else None

    start_t = time.time()
    prev_t = start_t
    prev_t_gest = 0.0
    try:
        with HandLandmarker.create_from_options(options) as landmarker:
            while True:
                ok, frame = cap.read()
                if not ok:
                    continue

                frame = cv2.flip(frame, 1)  # espelha: mão pra direita na tela = mão direita do usuário

                if ndi_sender is not None:
                    ndi_sender.send(frame)  # mesmo frame espelhado -- vira o fundo ao vivo do holograma no TD

                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                timestamp_ms = int((time.time() - start_t) * 1000)
                result = landmarker.detect_for_video(mp_image, timestamp_ms)

                hands_lms = result.hand_landmarks or []
                count = len(hands_lms)
                osc.send_message("/hands/count", count)
                osc.send_message("/hand/present", 1 if count > 0 else 0)

                hand_world = None  # posição da mão 0 em coordenadas de mundo (ver world.py), pra agarrar item

                if count > 0:
                    primary = hands_lms[0]

                    px, py = palm_center(primary)
                    x = ema_x.update(px)
                    y = ema_y.update(py)
                    osc.send_message("/hand/x", float(x))
                    osc.send_message("/hand/y", float(y))
                    # mesma conta que o transform1 do TD faz pra tx/ty a partir de hand/x, hand/y --
                    # mantém o item "debaixo da mão" alinhado com onde o holograma aparece na tela
                    hand_world = ((x - 0.5) * 4.0, (0.5 - y) * 4.0)

                    # span "normal" de uma mão confortável na tela ~0.12-0.35; normaliza pra 0-1
                    span = hand_span(primary)
                    scale_raw = max(0.0, min(1.0, (span - 0.10) / (0.35 - 0.10)))
                    scale = ema_scale.update(scale_raw)
                    osc.send_message("/hand/scale", float(scale))

                    pinch_raw = dist(primary[THUMB_TIP], primary[INDEX_TIP]) / max(span, 1e-4)
                    pinch = ema_pinch.update(max(0.0, min(1.0, pinch_raw)))
                    osc.send_message("/hand/pinch", float(pinch))

                    osc.send_message("/hand/fist", 1 if is_fist(primary) else 0)

                    if count == 2:
                        other = hands_lms[1]
                        ox, oy = palm_center(other)
                        spread_raw = math.hypot(px - ox, py - oy)
                        spread = ema_spread.update(max(0.0, min(1.0, spread_raw)))
                        osc.send_message("/hands/spread", float(spread))

                # --- gestos discretos (agarrar, jogar, amassar, girar, garra, pânico...) ---
                t_gest = time.time() - start_t
                gest = detector.update(hands_lms, t_gest)

                if "rotate_delta_deg" in gest["continuous"]:
                    osc.send_message("/hands/rotate_delta_deg", float(gest["continuous"]["rotate_delta_deg"]))
                osc.send_message("/gesture/claw_charge", float(gest["continuous"].get("claw_charge_0", 0.0)))
                osc.send_message("/gesture/core_trigger_charge", float(gest["continuous"].get("core_trigger_charge_0", 0.0)))
                osc.send_message("/gesture/panic", 1 if gest["panic"] else 0)

                if args.debug_gestos and gest["debug"] and int(t_gest * 2) != int(prev_t_gest * 2):
                    # imprime os números crus ~2x/seg -- é o que dá pra calibrar
                    # THRESH em gestures.py com dado de verdade, em vez de chute
                    print(f"[debug] {gest['debug']}")

                # --- mundo de itens de teste (agarrar/jogar/empurrar/puxar/amassar) ---
                # só a mão 0 mexe em item por enquanto (ver world.py)
                dt_world = max(t_gest - prev_t_gest, 1e-3)
                events_hand0 = [e for e in gest["events"] if e.get("hand") == 0]
                world.update(dt_world, t_gest, hand_world, events_hand0)
                for item in world.snapshot():
                    i = item["idx"]
                    osc.send_message(f"/item/{i}/shape", item["shape"])
                    osc.send_message(f"/item/{i}/tx", float(item["x"]))
                    osc.send_message(f"/item/{i}/ty", float(item["y"]))
                    osc.send_message(f"/item/{i}/tz", float(item["z"]))
                    osc.send_message(f"/item/{i}/held", 1 if item["held"] else 0)
                    osc.send_message(f"/item/{i}/scale", float(item["scale"]))
                    if using_fs_nav:
                        osc.send_message(f"/item/{i}/name", item.get("name", ""))
                        osc.send_message(f"/item/{i}/is_folder", 1 if item.get("is_folder") else 0)
                        osc.send_message(f"/item/{i}/is_back", 1 if item.get("is_back") else 0)

                prev_t_gest = t_gest

                for event in gest["events"]:
                    etype = event["type"]
                    if args.debug_gestos:
                        print(f"[gestos] {etype}  {event}")
                    if etype in ("panic_on", "panic_off"):
                        actions.dispatch(event, gest["panic"])
                        continue
                    gesture_counters[etype] = gesture_counters.get(etype, 0) + 1
                    osc.send_message(f"/gesture/{etype}", gesture_counters[etype])
                    if etype == "throw":
                        osc.send_message("/gesture/throw_dx", float(event.get("dx", 0.0)))
                        osc.send_message("/gesture/throw_dy", float(event.get("dy", 0.0)))
                        osc.send_message("/gesture/throw_speed", float(event.get("speed", 0.0)))
                    if etype == "core_trigger" and using_fs_nav and world.try_claim_core_trigger(hand_world):
                        # Fase 2: tinha pasta/arquivo perto da mão -- virou "entrar"/"abrir" em vez de
                        # chamar o núcleo nesse disparo (ver world_fs.py, try_claim_core_trigger)
                        if args.debug_gestos:
                            print(f"[fase2] core_trigger reclamado pela navegação -- núcleo NÃO foi chamado dessa vez")
                        continue
                    actions.dispatch(event, gest["panic"])

                if not args.no_preview:
                    for lm in hands_lms:
                        draw_landmarks(frame, lm)

                    now = time.time()
                    fps = 1.0 / max(now - prev_t, 1e-6)
                    prev_t = now
                    cv2.putText(frame, f"FPS {fps:4.1f}  maos {count}", (10, 24),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
                    cv2.imshow("hand_osc - Jarvis Holograma", frame)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break

    except KeyboardInterrupt:
        pass
    finally:
        cap.release()
        cv2.destroyAllWindows()
        if ndi_sender is not None:
            ndi_sender.close()


if __name__ == "__main__":
    main()
