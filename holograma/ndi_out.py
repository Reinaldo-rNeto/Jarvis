"""
ndi_out.py — manda o frame da webcam pro TouchDesigner via NDI (streaming
de vídeo local), pra resolver o conflito de câmera compartilhada entre o
hand_osc.py e o compositing de fundo do holograma (videodevin1 no TD).

Por que isso existe: só um processo consegue abrir a webcam por vez no
Windows -- confirmado ao vivo várias vezes neste projeto (ver
[[Jarvis-Holograma - Camera de Fundo (compositing)]]). Como o hand_osc.py
PRECISA da câmera de verdade pra detectar gesto (MediaPipe), a decisão
(ver [[Jarvis-Holograma - Decisoes do Projeto]], Decisão 5) foi: ele
continua sendo o ÚNICO processo a abrir a câmera -- mas passa também a
publicar cada frame como uma fonte de vídeo NDI local, e o TouchDesigner
passa a ler ESSE stream (NDI In TOP) pro fundo do holograma, em vez de
tentar abrir a câmera direto. Zero reescrita da detecção de gesto.

Depende de DUAS coisas, as duas fora do controle desse script:
1) NDI Tools (runtime, grátis) instalado no Windows -- https://ndi.video/tools/
   (o pacote Python sozinho não basta -- ele só embrulha a API, quem faz
   o transporte de vídeo de verdade é o runtime da NDI).
2) `pip install ndi-python` (wrapper Python do NDI SDK, módulo `NDIlib`) --
   já confirmado disponível pra Windows/Python 3.10-3.14 via PyPI.

Se qualquer um dos dois estiver faltando, essa classe vira um no-op que
só avisa uma vez no console -- nunca derruba o hand_osc.py por causa
disso (mesmo espírito de "nunca falha silenciosamente" do pc_actions.py).

API confirmada direto na biblioteca instalada (não documentação de
terceiros, que estava incompleta/desatualizada sobre nomes exatos):
    settings = NDIlib.SendCreate(); settings.ndi_name = "..."
    sender = NDIlib.send_create(settings)
    frame = NDIlib.VideoFrameV2(); frame.data = <array HxWx4 BGRA uint8>
    frame.FourCC = NDIlib.FOURCC_VIDEO_TYPE_BGRA
    NDIlib.send_send_video_v2(sender, frame)   # atribuir .data já ajusta
                                                # xres/yres/stride sozinho
"""

import cv2

try:
    import NDIlib as ndi
    _NDI_IMPORT_ERROR = None
except ImportError as e:
    ndi = None
    _NDI_IMPORT_ERROR = e


class NdiVideoSender:
    """Publica frames BGR (o que o cv2.VideoCapture devolve) como uma
    fonte NDI chamada `name`, pro TouchDesigner ler com um NDI In TOP.

    Uso (dentro do loop principal do hand_osc.py):
        sender = NdiVideoSender("JarvisHolograma")
        ...
        sender.send(frame_bgr)   # a cada frame, com o mesmo frame já
                                  # espelhado que vai pro MediaPipe/preview
        ...
        sender.close()           # no finally, junto com cap.release()
    """

    def __init__(self, name="JarvisHolograma"):
        self.name = name
        self._sender = None
        self._warned_send_error = False

        if ndi is None:
            print(f"[ndi_out] pacote 'ndi-python' não instalado ({_NDI_IMPORT_ERROR}) -- "
                  f"fundo ao vivo via NDI desligado. Roda 'pip install ndi-python' e instala "
                  f"o NDI Tools (https://ndi.video/tools/) pra ligar.")
            return

        if not ndi.initialize():
            print("[ndi_out] NDIlib.initialize() falhou -- confirma que o NDI Tools/Runtime "
                  "está instalado (https://ndi.video/tools/). Fundo ao vivo via NDI desligado.")
            return

        settings = ndi.SendCreate()
        settings.ndi_name = name
        self._sender = ndi.send_create(settings)
        if self._sender is None:
            print("[ndi_out] não consegui criar o emissor NDI -- fundo ao vivo via NDI desligado.")
            return

        print(f"[ndi_out] publicando vídeo como fonte NDI '{name}' -- no TouchDesigner, aponta "
              f"um NDI In TOP pra essa fonte (some no Sources > Local Network) e desativa o "
              f"videodevin1 pra ele não tentar abrir a câmera direto também.")

    @property
    def active(self):
        return self._sender is not None

    def send(self, frame_bgr):
        """frame_bgr: array HxWx3 (BGR, uint8), o mesmo formato que o
        cv2.VideoCapture.read() devolve. Não faz nada se o NDI não
        estiver disponível/inicializado -- seguro chamar sempre, mesmo
        com --ndi-out desligado (nesse caso self._sender é None)."""
        if self._sender is None:
            return
        try:
            frame_bgra = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2BGRA)
            video_frame = ndi.VideoFrameV2()
            video_frame.data = frame_bgra  # já ajusta xres/yres/stride sozinho
            video_frame.FourCC = ndi.FOURCC_VIDEO_TYPE_BGRA
            ndi.send_send_video_v2(self._sender, video_frame)
        except Exception as e:  # nunca derruba o loop principal de rastreamento por causa do NDI
            if not self._warned_send_error:
                print(f"[ndi_out] erro mandando frame pro NDI (só avisa essa vez, segue rodando): {e}")
                self._warned_send_error = True

    def close(self):
        if self._sender is not None:
            ndi.send_destroy(self._sender)
            self._sender = None
        if ndi is not None:
            ndi.destroy()
