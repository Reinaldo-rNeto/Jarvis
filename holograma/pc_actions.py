"""
pc_actions.py — traduz um evento de gesto discreto (ver gestures.py) numa
ação de verdade no Windows (abrir programa, tirar print, mandar comando
pro núcleo do Jarvis). Fica isolado aqui de propósito, pra ser fácil de
auditar/desligar sem mexer no resto do script.

Gatilho pro núcleo (fase 10 do roteiro): segurar o punho fechado e parado
por ~1.5s (gesto "core_trigger", ver gestures.py) chama `jarvis ask
"<comando>"` numa thread separada e imprime a resposta no console. Por
enquanto o comando é um texto fixo (`nucleo_command`, configurável via
--nucleo-command no hand_osc.py) porque ainda não existe entrada de voz
(fase 6) -- é só pra validar a ligação gesto -> núcleo funcionando de
ponta a ponta; a resposta ainda não tem reação visual no holograma nem
saída de voz (isso é fase 11).

Regra de segurança #1: o gesto de pânico (as duas mãos abertas e paradas
por 1s -- ver gestures.py) trava TODAS as ações daqui até um "agarrar"
claro destravar de novo. Isso é checado dentro de `ActionExecutor.dispatch`,
então nenhuma chamada escapa disso enquanto passar por ele.

Regra de segurança #2: por padrão (`enabled=False`) nada é executado de
verdade -- só imprime no console o que faria. Só liga com o
--enable-pc-actions do hand_osc.py, depois de já ter testado que os
gestos disparam na hora certa.
"""

import datetime
import os
import subprocess
import threading
import webbrowser

SCREENSHOT_DIR = os.path.join(os.path.expanduser("~"), "Pictures", "jarvis_holograma")

CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)


def open_chrome(url="https://www.google.com"):
    """Abre o Chrome numa aba nova; se não achar o .exe (outra instalação,
    outro SO), cai pro navegador padrão via webbrowser -- nunca falha
    silenciosamente."""
    for path in CHROME_PATHS:
        if os.path.exists(path):
            subprocess.Popen([path, url])
            return
    webbrowser.open(url)


def take_screenshot():
    """Print da tela inteira, salvo com timestamp em
    ~/Pictures/jarvis_holograma/. Usa Pillow (ImageGrab) -- já cobre
    Windows sem precisar de outra lib além da que tá no requirements.txt."""
    try:
        from PIL import ImageGrab
    except ImportError:
        print("[pc_actions] Pillow não instalado -- roda 'pip install Pillow' pra print funcionar.")
        return None
    os.makedirs(SCREENSHOT_DIR, exist_ok=True)
    name = f"holograma_{datetime.datetime.now():%Y%m%d_%H%M%S}.png"
    path = os.path.join(SCREENSHOT_DIR, name)
    ImageGrab.grab().save(path)
    print(f"[pc_actions] print salvo em {path}")
    return path


def send_to_nucleo(command):
    """Manda `command` pro núcleo do Jarvis (OpenJarvis) via `jarvis ask
    "<command>"` (CLI, já instalada e validada -- ver docs/plano_live.html
    fase 1) e imprime a resposta assim que chegar. Roda numa thread separada
    porque `jarvis ask` pode demorar alguns segundos (chamada de LLM) e não
    dá pra travar o loop principal de rastreamento de mão/OSC esperando por
    isso -- a câmera e o holograma continuam reagindo normalmente enquanto
    o núcleo responde."""

    def _run():
        print(f'[pc_actions] núcleo <- "{command}"  (aguardando resposta...)')
        try:
            result = subprocess.run(
                ["jarvis", "ask", command],
                capture_output=True,
                text=True,
                timeout=60,
            )
        except FileNotFoundError:
            print("[pc_actions] núcleo -- comando 'jarvis' não encontrado no PATH. "
                  "Confirma que o OpenJarvis tá instalado (ver docs/plano_live.html fase 1).")
            return
        except subprocess.TimeoutExpired:
            print("[pc_actions] núcleo -- sem resposta em 60s, desisti.")
            return
        resposta = (result.stdout or "").strip() or (result.stderr or "").strip()
        print(f"[pc_actions] núcleo -> {resposta}")

    threading.Thread(target=_run, daemon=True).start()


class ActionExecutor:
    """enabled=False (padrão): modo seco, só imprime o que faria.
    launch_app: só usado no rótulo do log por enquanto -- o "doubletap"
    sempre abre Chrome (é o pedido original); trocar isso é uma linha só
    (ver dispatch abaixo) quando quiser mapear pra outro programa."""

    def __init__(self, enabled=False, launch_app="chrome", nucleo_command=None):
        self.enabled = enabled
        self.launch_app = launch_app
        self.nucleo_command = nucleo_command or (
            "Oi! Isso é um teste do gatilho de gesto do holograma -- responde numa frase curta."
        )

    def dispatch(self, event, panic_active):
        etype = event["type"]

        if etype == "panic_on":
            print("[pc_actions] PÂNICO -- ações de PC desligadas até um gesto de 'agarrar' claro.")
            return
        if etype == "panic_off":
            print("[pc_actions] pânico desligado -- ações de PC voltaram a valer.")
            return
        if panic_active:
            return  # pânico ligado: ignora qualquer outra ação

        action = {
            "thumbsup": ("print de tela", take_screenshot),
            "doubletap": (f"abrir {self.launch_app}", open_chrome),
            "core_trigger": (f'chamar núcleo: "{self.nucleo_command}"',
                              lambda: send_to_nucleo(self.nucleo_command)),
        }.get(etype)
        if action is None:
            return

        label, fn = action
        if not self.enabled:
            print(f"[pc_actions] (simulado -- usa --enable-pc-actions pra valer) {label}  <- gesto '{etype}'")
            return
        print(f"[pc_actions] {label}  <- gesto '{etype}'")
        fn()
